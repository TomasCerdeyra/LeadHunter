"""Overture Maps provider. Free, no API key, no credit card, and with phone numbers.

Overture is an open data foundation (Meta, Microsoft, Amazon, TomTom) that
publishes a dataset of 64 million places, aggregating Foursquare, Meta,
Microsoft, AllThePlaces and others. It is queried as Parquet files on S3: there
is no API, no key, no quota and no data retention limit.

Against OpenStreetMap, measured on the same La Plata gyms:

    OSM       :  51 businesses,   3 with a phone  (6%)
    Overture  : 258 businesses, 218 with a phone (84%)

The difference is that OSM depends on a volunteer entering the phone by hand,
while Overture aggregates sources where the business itself entered the data.

DuckDB downloads only the Parquet blocks it needs, using the `bbox` statistics,
so a query for a whole city takes seconds and transfers a few megabytes, not the
64 million rows.
"""

import asyncio
import functools
import re
from datetime import UTC, datetime

import duckdb
import httpx

from ..logging_setup import get_logger
from .base import NegocioCrudo, Proveedor, Zona
from .clasificador import clausula_sql_excluir
from .rubros import Rubro
from .urls import clasificar_url

log = get_logger(__name__)

BUCKET = "overturemaps-us-west-2"
LISTADO_S3 = f"https://{BUCKET}.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"

# Overture scores every place. Measured on release 2026-08-19.0, La Plata bbox,
# 14,266 places: with 0.2, 93.6% passed (so it filtered nothing) and with 0.6,
# 50.6% pass. The `confidence` distribution has no bimodal cut (median 0.604),
# so there is no "correct" value: the threshold is a decision about how much
# volume to give up. With 334 days of accumulated queue, giving up volume is not
# a cost, it is the goal.
CONFIANZA_MINIMA = 0.6


@functools.lru_cache(maxsize=1)
def ultimo_release() -> str:
    """Finds the newest release. They come out monthly."""
    try:
        r = httpx.get(LISTADO_S3, timeout=30)
        r.raise_for_status()
        versiones = sorted(set(re.findall(r"release/(\d{4}-\d{2}-\d{2}\.\d+)", r.text)))
        if versiones:
            log.info("Overture release: %s", versiones[-1])
            return versiones[-1]
    except Exception as e:  # noqa: BLE001 - falls back to a known release
        log.warning("No se pudo listar releases de Overture (%s), uso una fija", e)
    return "2026-07-22.0"


class ProveedorOverture(Proveedor):
    nombre = "overture"
    necesita_grilla = False  # one query covers the whole city

    def __init__(self, release: str | None = None) -> None:
        self._release = release or ultimo_release()
        self._con: duckdb.DuckDBPyConnection | None = None

    def _conexion(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self._con = duckdb.connect()
            self._con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
            # DuckDB's progress bar writes thousands of lines of ANSI escapes
            # and makes the log of the background service unreadable.
            self._con.execute("SET enable_progress_bar=false;")
        return self._con

    async def cerrar(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    @property
    def _ruta(self) -> str:
        return f"s3://{BUCKET}/release/{self._release}/theme=places/type=place/*"

    def _consulta(self, rubro: Rubro | None, zona: Zona) -> str:
        """The Overture query. Without `rubro` it sweeps the whole zone.

        Sweeping is the normal mode: downloading the piece of map costs the same
        with or without a filter (measured: 223 gyms in 9s the first time, La
        Plata's 12,744 places in 0.9s afterwards), so filtering by rubro meant
        downloading the same city once per rubro.
        """
        if rubro is not None:
            # LIKE and not equality: the taxonomy has variants ('coffee_shop',
            # 'cafe', 'cafeteria') and it is worth catching all three.
            filtro = " OR ".join(
                f"lower(categories.primary) LIKE '%{c}%'" for c in rubro.cats_overture
            )
            filtro_cat = f"({filtro})"
        else:
            # Blacklist instead of whitelist: what is never a client (schools,
            # hospitals, government) is dropped right in the query, so it is
            # neither downloaded nor stored. That is ~8,000 of La Plata's 12,744.
            filtro_cat = clausula_sql_excluir()

        return f"""
        SELECT
            id,
            names.primary                       AS nombre,
            addresses[1].freeform               AS direccion,
            (bbox.xmin + bbox.xmax) / 2         AS lon,
            (bbox.ymin + bbox.ymax) / 2         AS lat,
            phones,
            emails,
            websites,
            socials,
            categories.primary                  AS categoria,
            confidence,
            -- La fecha de la fuente REAL más reciente.
            --
            -- `sources` es una lista de structs y siempre trae dos entradas,
            -- pero la segunda es un artefacto sintético de Overture
            -- (dataset='Overture', resource='confidence_calculation') que
            -- documenta cómo se calculó `confidence`: no es una fuente y hay que
            -- sacarla. Sin el filtro, la "fecha de actualización" de todos los
            -- lugares sería la de la release y la señal de fuente vieja no
            -- encontraría a nadie.
            --
            -- Medido: el 100% de los lugares tiene exactamente UNA fuente real
            -- (97,5% Meta), así que el list_max es sobre un elemento casi
            -- siempre. Se deja igual porque el esquema permite más de una.
            list_max(
                list_transform(
                    list_filter(sources, s -> s.dataset != 'Overture'),
                    s -> s.update_time
                )
            )                                   AS fuente_actualizada
        FROM read_parquet('{self._ruta}')
        WHERE bbox.xmin BETWEEN {zona.lon_min} AND {zona.lon_max}
          AND bbox.ymin BETWEEN {zona.lat_min} AND {zona.lat_max}
          AND {filtro_cat}
          AND names.primary IS NOT NULL
          AND confidence >= {CONFIANZA_MINIMA}
        -- Acá había un filtro por `operating_status != 'closed'`. La columna
        -- existe en el esquema de Overture, pero en Argentina viene NULL: 14.266
        -- de 14.266 filas, sin una sola excepción. Era un no-op que daba falsa
        -- sensación de protección contra comercios cerrados. Overture no sabe si
        -- el negocio sigue abierto; eso se valida afuera. No lo vuelvas a agregar.
        """

    async def buscar(self, rubro: Rubro | None, zona: Zona) -> list[NegocioCrudo]:
        consulta = self._consulta(rubro, zona)
        # DuckDB is synchronous and the query takes seconds: it goes to a thread
        # so it doesn't block the event loop (the same one that serves the panel).
        filas = await asyncio.to_thread(lambda: self._conexion().execute(consulta).fetchall())

        negocios = [n for n in (self._parsear(f) for f in filas) if n is not None]
        que = rubro.etiqueta.lower() if rubro else "lugares (barrido completo)"
        log.info("Overture: %d %s en %s", len(negocios), que, zona.nombre)
        return negocios

    async def barrer(self, zona: Zona) -> list[NegocioCrudo]:
        """Every sellable business in the zone, not filtered by rubro."""
        return await self.buscar(None, zona)

    def _parsear(self, fila: tuple) -> NegocioCrudo | None:
        (
            place_id,
            nombre,
            direccion,
            lon,
            lat,
            telefonos,
            correos,
            webs,
            redes_crudas,
            categoria,
            confianza,
            fuente_actualizada,
        ) = fila
        if not nombre:
            return None

        # Phones come in E.164 but sometimes loosely formatted; the real
        # normalization is done by Phase 3 with libphonenumber.
        telefono = telefonos[0] if telefonos else None
        email = correos[0] if correos else None

        sitio_web = None
        redes: dict[str, str] = {}

        for url in list(webs or []) + list(redes_crudas or []):
            tipo, limpia = clasificar_url(url)
            if tipo == "web" and sitio_web is None:
                sitio_web = limpia
            elif tipo and tipo != "web":
                redes.setdefault(tipo, limpia)

        return NegocioCrudo(
            place_id=place_id,
            nombre=nombre,
            lat=lat,
            lon=lon,
            direccion=direccion,
            telefono=telefono,
            email=email,
            sitio_web=sitio_web,
            redes=redes,
            categoria=categoria,
            confianza=confianza,
            fuente_actualizada_en=_a_fecha(fuente_actualizada),
        )


def _a_fecha(valor) -> datetime | None:
    """Overture's `update_time`, as a timezone-aware datetime.

    DuckDB returns it as a TIMESTAMP or as the raw ISO-8601 text depending on
    how the column is typed in the release; the `list_max` above works in both
    cases because ISO-8601 sorts the same lexicographically as chronologically.
    Here both forms are normalized to UTC, which is how the model stores it.
    """
    if valor is None:
        return None
    if isinstance(valor, datetime):
        fecha = valor
    else:
        try:
            fecha = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        except ValueError:
            log.debug("Fecha de fuente ilegible en Overture: %r", valor)
            return None
    return fecha if fecha.tzinfo else fecha.replace(tzinfo=UTC)
