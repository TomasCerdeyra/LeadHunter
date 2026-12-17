"""Exporter for datasets and digital-gap reports.

This is the data product: the surveyed database leaves from here and not from
an ad hoc query. The whole design of the module is decided by one thing, the
license of the sources (user-facing summary in `docs/aviso-legal.md`):

| Source         | License                                   | Exported?        |
|----------------|-------------------------------------------|------------------|
| Overture       | CDLA-Permissive 2.0 / Apache 2.0 / CC0    | Yes, with attribution |
| Overpass (OSM) | ODbL, **share-alike**                     | No               |
| Google Places  | ToS: forbids "a listings or directory service" | Never       |

Overpass is not merely "better avoided": a repackaged database containing OSM
rows is a *Derivative Database* under the ODbL, which forces you to publish the
whole combined database under the same license — that is, to give the product
away. Google is even worse: its ToS explicitly forbid building a directory from
its content, and do not even allow storing it for more than 30 days.

That is why the source filter **is not a parameter**. `FUENTES_EXPORTABLES` is a
module constant applied twice —in the query's WHERE and again when building each
row—, so an Overpass lead does not get out even if handed directly to the
serialization function. Changing that means editing this line on purpose, which
is exactly the point.

Columns are also picked by hand, one by one. No dumping the model: the day
someone adds a new column to `Lead`, it must not leak into the product on its
own.
"""

import csv
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from .db import get_ajuste, sesion, set_ajuste
from .i18n import mensaje, unir
from .logging_setup import get_logger
from .models import Diagnostico, Fuente, Lead

log = get_logger(__name__)


# --------------------------------------------------------------------------
# The license rule, in code
# --------------------------------------------------------------------------

# **Do not add sources here without rereading the licenses in the table above.**
# Overpass is ODbL share-alike and Google forbids it in its ToS; both facts are
# verified and neither depends on how the file is used afterwards. Making it a
# frozenset and not a parameter is deliberate: a parameter gets passed wrong once
# and the mistake goes out by email to the buyer.
FUENTES_EXPORTABLES = frozenset({Fuente.OVERTURE})


# --------------------------------------------------------------------------
# Which columns go out and which do not
# --------------------------------------------------------------------------

# What gets exported, in the order it is written.
#
# The criterion is "what does someone who buys this need to pick up the phone and
# sell", plus the diagnosis, which is the only original data of ours and the
# reason this database is worth more than a file of 570,000 companies for €39.
COLUMNAS = (
    "fuente",  # the license is inherited per row: whoever gets this must know where it came from
    "nombre",
    "direccion",
    "ciudad",
    "rubro",
    "telefono",
    "sitio_web",  # for a SOLO_REDES it is the Instagram: it is the evidence for the diagnosis
    "diagnostico",
    "tiene_instagram",
    "puntaje_ficha",
    "lat",
    "lon",
)

# What is left OUT on purpose, and why. It lives here and not in a document
# because the next person who adds a column to the model will read this file, not
# the document.
#
# For licensing (can never go out):
#   any row with fuente=google
#       Google content. Its ToS forbid redistributing it and even storing it for
#       more than 30 days.
#   vitalidad
#       Looks like our own data and partly is, but three of its values
#       —GOOGLE_ABIERTO, GOOGLE_ACTIVO and GOOGLE_CERRADO— come from Google's
#       `businessStatus` and reviews. A mixed column where half cannot go out is
#       not "cleaned": it is dropped whole. Internally it is still useful for
#       prioritizing.
#
# Because it is internal data (not a legal problem; it just is not given away):
#   estado, contacto_id, contacto_email_id
#       The pipeline state and internal keys are of no use to anyone else.
#
# Because of opt-out risk (the least obvious reason and the most important one):
#   the email from `contactos_email`
#       A CSV cannot carry a later opt-out: the day someone asks to be removed,
#       the buyer who already has the file keeps writing to them, and art. 27 of
#       Law 25.326 requires exactly that mechanism.
#
# For noise, not by rule:
#   detalle_diagnostico
#       It is the auditor's internal trail and its keys change every time a
#       signal is added. Nobody reads a nested JSON inside a CSV cell.
#   confianza
#       Overture's raw `confidence`. `puntaje_ficha` already factors it in, and
#       publishing both invites mistaking the provider's number for ours.


ARCHIVO_ATRIBUCION = "ATRIBUCION.txt"

# What Overture's three licenses require, together. CDLA-Permissive 2.0 asks to
# keep the notice and pass it downstream; Apache 2.0 asks for attribution and the
# license notice; CC0 asks for nothing. Meeting the strictest meets all three,
# and since each row inherits the license of ITS source and the file can mix
# them, all three are named.
ATRIBUCION = """\
Atribución de fuentes
=====================

Los datos de negocios de este archivo provienen de Overture Maps Foundation
(https://overturemaps.org), tema `places`.

Cada registro de Overture hereda la licencia de la fuente que lo aportó:

  - Meta y Microsoft ......... CDLA-Permissive 2.0
  - Foursquare ............... Apache License 2.0
  - AllThePlaces ............. CC0 1.0

Las tres son permisivas y ninguna es copyleft. Quien reciba este archivo tiene
que conservar este aviso y trasladarlo si redistribuye los datos.

El campo `diagnostico` NO es de Overture: es una medición propia de LeadHunter
hecha sobre el sitio web declarado por el negocio, y se entrega bajo los
términos que se hayan acordado con quien recibe el archivo.

Este archivo no contiene datos de OpenStreetMap ni de Google Places.


Obligaciones de quien use esta base (Argentina, Ley 25.326)
-----------------------------------------------------------

  - El art. 2 define "dato personal" incluyendo a las personas jurídicas: la
    ley alcanza también a los datos de empresas.
  - El art. 21 exige inscribir la base ante el Registro Nacional de Bases de
    Datos de la AAIP.
  - El art. 27 permite bases con fines publicitarios armadas desde fuentes
    públicas, pero exige un mecanismo de baja (opt-out) en cada comunicación.
"""


# --------------------------------------------------------------------------
# Legal notice for the database owner: shown once
# --------------------------------------------------------------------------

AJUSTE_AVISO_LEGAL = "aviso_legal_export_visto"

# Shown once and never again. The alternative —repeating it on every run— ends
# with nobody reading it, which is worse than not showing it. It does not stop the
# export: it is information needed before SELLING the database, not before
# generating a file.
AVISO_LEGAL = """\
Antes de vender esta base: la Ley 25.326 no se reformó (el proyecto de abril de
2026 sigue en comisión) y su art. 2 define dato personal incluyendo a las
personas jurídicas, así que "es B2B" no la esquiva. Para uso propio esto es
manejable. Para vender, el art. 21 exige inscribir la base ante el Registro
Nacional de Bases de Datos de la AAIP y el art. 27 exige un mecanismo de baja en
cada comunicación que salga de ella. Este aviso no se repite; para volver a
verlo, `leadhunter exportar --aviso-legal`.\
"""


def aviso_legal_pendiente() -> bool:
    """True if it has never been shown yet. Stored in `ajustes`, not in a file."""
    return get_ajuste(AJUSTE_AVISO_LEGAL, "") != "visto"


def marcar_aviso_legal_visto() -> None:
    set_ajuste(AJUSTE_AVISO_LEGAL, "visto")


# --------------------------------------------------------------------------
# Building rows
# --------------------------------------------------------------------------


def fila_exportable(lead: Lead) -> dict | None:
    """A lead as a dict ready to export, or None if its source cannot go out.

    The source check is repeated here even though the query already filters: it
    is the second lock. Any new path that wants to serialize leads —a panel
    endpoint, a one-off script— goes through this function, and the license rule
    travels with it instead of staying in the WHERE of a query that got copied
    and edited.
    """
    if lead.fuente not in FUENTES_EXPORTABLES:
        log.warning(
            "Lead %s descartado del export: fuente %s no es exportable", lead.id, lead.fuente
        )
        return None

    # The normalized E.164 before the provider's raw one: it is our own work (see
    # `auditoria/telefono.py`) and the format that can be dialed as is. The
    # original stays as a fallback for leads that never reached the contact
    # stage.
    telefono = lead.contacto.telefono_e164 if lead.contacto else (lead.telefono_original or "")

    return {
        "fuente": str(lead.fuente),
        "nombre": lead.nombre or "",
        "direccion": lead.direccion or "",
        "ciudad": lead.ciudad,
        "rubro": lead.rubro,
        "telefono": telefono,
        "sitio_web": lead.sitio_web or "",
        "diagnostico": str(lead.diagnostico) if lead.diagnostico else "",
        "tiene_instagram": bool(lead.tiene_instagram),
        "puntaje_ficha": lead.puntaje_ficha,
        "lat": lead.lat,
        "lon": lead.lon,
    }


def filas_exportables(leads) -> list[dict]:
    """Filters and serializes. What cannot go out, does not — without warning twice."""
    return [fila for fila in (fila_exportable(l) for l in leads) if fila is not None]


def _consulta(rubro=None, ciudad=None, diagnostico=None, puntaje_minimo=0):
    """The export SELECT. Never without the source filter."""
    q = select(Lead).where(Lead.fuente.in_(tuple(FUENTES_EXPORTABLES)))
    if rubro:
        q = q.where(Lead.rubro == rubro)
    if ciudad:
        # Prefix, not equality: cities are stored as "Baradero, Buenos Aires"
        # (that is how they come from the targets) and nobody types them in full.
        q = q.where(Lead.ciudad.ilike(f"{ciudad}%"))
    if diagnostico:
        q = q.where(Lead.diagnostico == diagnostico)
    if puntaje_minimo:
        q = q.where(Lead.puntaje_ficha >= puntaje_minimo)
    return q.order_by(Lead.ciudad, Lead.rubro, Lead.puntaje_ficha.desc(), Lead.nombre)


def obtener_filas(
    rubro: str | None = None,
    ciudad: str | None = None,
    diagnostico: Diagnostico | str | None = None,
    puntaje_minimo: int = 0,
) -> list[dict]:
    """The exportable rows that pass the filters. Writes nothing."""
    with sesion() as s:
        leads = list(s.scalars(_consulta(rubro, ciudad, diagnostico, puntaje_minimo)))
        # Serialized inside the session: `lead.contacto` is lazy and outside it
        # raises DetachedInstanceError.
        return filas_exportables(leads)


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def _valor_csv(v) -> str:
    """Booleans as yes/no: this is opened in a spreadsheet, not parsed by a program."""
    if isinstance(v, bool):
        return "si" if v else "no"
    return "" if v is None else str(v)


@dataclass
class Exportacion:
    archivo: Path
    archivo_atribucion: Path | None
    cantidad: int


def exportar(
    destino: str | Path,
    formato: str = "csv",
    rubro: str | None = None,
    ciudad: str | None = None,
    diagnostico: Diagnostico | str | None = None,
    puntaje_minimo: int = 0,
) -> Exportacion:
    """Writes the filtered dataset. Returns which files were written and how many rows.

    Attribution travels differently by format because both must stand on their
    own: a CSV cannot take a text header without breaking parsing, so it goes in
    an `ATRIBUCION.txt` next to it; JSON can, so it goes inside and cannot be
    separated from the file.
    """
    filas = obtener_filas(rubro, ciudad, diagnostico, puntaje_minimo)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)

    if formato == "json":
        cuerpo = {
            "atribucion": ATRIBUCION,
            "generado_en": datetime.now(UTC).isoformat(),
            "cantidad": len(filas),
            "leads": filas,
        }
        destino.write_text(json.dumps(cuerpo, ensure_ascii=False, indent=2), encoding="utf-8")
        atribucion = None
    elif formato == "csv":
        with destino.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS)
            w.writeheader()
            for fila in filas:
                w.writerow({k: _valor_csv(fila[k]) for k in COLUMNAS})
        atribucion = destino.parent / ARCHIVO_ATRIBUCION
        atribucion.write_text(ATRIBUCION, encoding="utf-8")
    else:
        raise ValueError(f"Formato desconocido: {formato!r}. Son csv o json.")

    log.info("Exportadas %d filas a %s", len(filas), destino)
    return Exportacion(archivo=destino, archivo_atribucion=atribucion, cantidad=len(filas))


# --------------------------------------------------------------------------
# Digital-gap report by city
# --------------------------------------------------------------------------
#
# This is the most valuable use, and it does not have the export's license
# problem: these are counts and percentages, not a redistribution of the rows.
# Under the ODbL an aggregate is a "Produced Work" and not a "Derivative
# Database", which is the only thing that triggers share-alike (the table above
# only covers the repackaged database, which is the export's case). A Produced
# Work still requires a source notice, so `nota_de_fuentes` builds it from the
# sources that actually contributed rows and not from a fixed list.
#
# That is why the report counts EVERYTHING there is for the city, wherever it
# came from. Filtering it to Overture would do the opposite of what the report
# promises: the number shown to the bakery owner is "how many businesses in your
# city", not "how many of the ones a particular provider found".


@dataclass
class BrechaRubro:
    """The digital gap of one category in one city."""

    rubro: str
    negocios: int = 0
    sin_web: int = 0
    solo_redes: int = 0
    web_caida: int = 0
    web_deficiente: int = 0
    web_vieja: int = 0
    web_ok: int = 0
    sin_auditar: int = 0

    @property
    def auditados(self) -> int:
        """The honest denominator.

        A business not audited yet is neither "a business with a website" nor
        "without one": it is unknown. Putting it in the denominator dilutes the
        percentage downwards and makes the project's strongest number —"84 % of
        the grocery stores in your city have no website"— the very one that is
        hardest to defend when someone asks how it was computed.
        """
        return self.negocios - self.sin_auditar

    @property
    def sin_web_propia(self) -> int:
        """SIN_WEB + SOLO_REDES: both cases mean "has no website of its own"."""
        return self.sin_web + self.solo_redes

    def _pct(self, n: int) -> float | None:
        # None rather than 0.0 when nothing was audited: they are different
        # things, and showing 0 % invites drawing conclusions from an empty sample.
        return (n / self.auditados * 100) if self.auditados else None

    @property
    def pct_sin_web_propia(self) -> float | None:
        return self._pct(self.sin_web_propia)

    @property
    def pct_solo_redes(self) -> float | None:
        return self._pct(self.solo_redes)

    @property
    def pct_web_vieja(self) -> float | None:
        return self._pct(self.web_vieja)


# Which diagnosis each counter adds up. A dict rather than chained ifs so that
# adding a new diagnosis is one line and does not get forgotten in two places.
_CAMPO_POR_DIAGNOSTICO = {
    Diagnostico.SIN_WEB: "sin_web",
    Diagnostico.SOLO_REDES: "solo_redes",
    Diagnostico.WEB_CAIDA: "web_caida",
    Diagnostico.WEB_DEFICIENTE: "web_deficiente",
    Diagnostico.WEB_VIEJA: "web_vieja",
    Diagnostico.WEB_OK: "web_ok",
}


@dataclass
class Informe:
    ciudad: str
    filas: list[BrechaRubro] = field(default_factory=list)
    total: BrechaRubro = field(default_factory=lambda: BrechaRubro(rubro="TODOS"))
    fuentes: dict[str, int] = field(default_factory=dict)

    @property
    def nota_de_fuentes(self) -> str:
        return nota_de_fuentes(self.fuentes)


def nota_de_fuentes(fuentes: dict[str, int]) -> str:
    """The source notice that has to accompany the report.

    It is built from the sources that actually contributed rows. If OpenStreetMap
    is among them, the ODbL requires the notice even for a Produced Work — which
    is what an aggregate is. Google does not require attribution for a count (none
    of its content is redistributed) but it is named anyway, because the report is
    shown to a third party and where the numbers came from is part of the number.
    """
    nombres = {
        Fuente.OVERTURE: "Overture Maps Foundation (overturemaps.org)",
        Fuente.OVERPASS: mensaje("informe.fuente_osm"),
        Fuente.GOOGLE: "Google Places",
        Fuente.MANUAL: mensaje("informe.fuente_manual"),
    }
    presentes = [nombres.get(f, f) for f, n in sorted(fuentes.items()) if n]
    if not presentes:
        return ""
    return mensaje("informe.fuentes", fuentes=unir("; ", presentes))


def informe_ciudad(ciudad: str, minimo: int = 1) -> Informe:
    """How many businesses there are per category and what percentage has no web presence.

    `minimo` leaves out categories with fewer businesses than that: with 2 bakeries
    surveyed, any percentage is noise, and telling someone "100 % of the bakeries"
    makes you look bad at the first follow-up question. The grand total is still
    computed over ALL categories, including those below the minimum.
    """
    with sesion() as s:
        crudo = s.execute(
            select(Lead.rubro, Lead.diagnostico, Lead.fuente).where(Lead.ciudad.ilike(f"{ciudad}%"))
        ).all()

    por_rubro: dict[str, BrechaRubro] = {}
    total = BrechaRubro(rubro="TODOS")
    fuentes: dict[str, int] = {}

    for rubro, diagnostico, fuente in crudo:
        fila = por_rubro.setdefault(rubro, BrechaRubro(rubro=rubro))
        fuentes[fuente] = fuentes.get(fuente, 0) + 1
        for destino in (fila, total):
            destino.negocios += 1
            if diagnostico is None:
                destino.sin_auditar += 1
            else:
                campo = _CAMPO_POR_DIAGNOSTICO[diagnostico]
                setattr(destino, campo, getattr(destino, campo) + 1)

    filas = sorted(
        (f for f in por_rubro.values() if f.negocios >= minimo),
        # By the number of businesses without their own website, not by
        # percentage: the category most worth working is where there are more
        # doors to knock on, not where the percentage is highest over four shops.
        key=lambda f: -f.sin_web_propia,
    )
    return Informe(ciudad=ciudad, filas=filas, total=total, fuentes=fuentes)


def exportar_informe(informe: Informe, destino: str | Path, formato: str = "csv") -> Path:
    """The same report to a file, to paste into a proposal."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    columnas = (
        "rubro",
        "negocios",
        "auditados",
        "sin_web_propia",
        "pct_sin_web_propia",
        "solo_redes",
        "sin_web",
        "web_vieja",
        "web_caida",
        "web_deficiente",
        "web_ok",
        "sin_auditar",
    )

    def a_dict(f: BrechaRubro) -> dict:
        d = {c: getattr(f, c) for c in columnas}
        pct = f.pct_sin_web_propia
        d["pct_sin_web_propia"] = None if pct is None else round(pct, 1)
        return d

    cuerpo = [a_dict(f) for f in [*informe.filas, informe.total]]

    if formato == "json":
        destino.write_text(
            json.dumps(
                {
                    "ciudad": informe.ciudad,
                    "fuentes": informe.nota_de_fuentes,
                    "generado_en": datetime.now(UTC).isoformat(),
                    "rubros": cuerpo,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    elif formato == "csv":
        with destino.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=columnas)
            w.writeheader()
            for fila in cuerpo:
                w.writerow({k: _valor_csv(v) for k, v in fila.items()})
    else:
        raise ValueError(f"Formato desconocido: {formato!r}. Son csv o json.")
    return destino
