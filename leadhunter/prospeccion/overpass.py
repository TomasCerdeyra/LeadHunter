"""Overpass / OpenStreetMap provider. Free, no credit card, no 60-result limit.

Advantages over Google: it costs nothing, needs no billing and the data is ODbL,
so it can be stored indefinitely (Google requires purging after 30 days).

Real drawback: in Argentina, coverage of businesses with a phone number is quite
a bit poorer than Google's. It is good for getting started and for well-mapped
rubros, not for squeezing a whole city.
"""

import asyncio

import httpx

from ..logging_setup import get_logger
from .base import NegocioCrudo, Proveedor, Zona
from .rubros import Rubro
from .urls import clasificar_url

log = get_logger(__name__)

ESPEJOS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

# OSM tags each piece of data can come from. The first one present is taken.
CLAVES_TELEFONO = ("contact:phone", "phone", "contact:mobile", "contact:whatsapp")
CLAVES_WEB = ("contact:website", "website", "url", "contact:url")
CLAVES_REDES = {
    "instagram": ("contact:instagram", "instagram"),
    "facebook": ("contact:facebook", "facebook"),
}


class ProveedorOverpass(Proveedor):
    nombre = "overpass"
    necesita_grilla = False  # a single query covers the whole city

    def __init__(self, timeout: float = 120.0) -> None:
        self._timeout = timeout

    def _construir_query(self, rubro: Rubro, zona: Zona) -> str:
        bbox = zona.bbox_overpass
        filtros = "\n  ".join(
            f'nwr["{llave}"="{valor}"]({bbox});' for llave, valor in rubro.tags_osm
        )
        # 'out center tags' returns the centroid of ways/relations, not just nodes.
        return f"[out:json][timeout:90];\n(\n  {filtros}\n);\nout center tags;"

    async def buscar(self, rubro: Rubro, zona: Zona) -> list[NegocioCrudo]:
        query = self._construir_query(rubro, zona)
        datos = await self._consultar(query)
        negocios = [
            n for n in (self._parsear(e) for e in datos.get("elements", [])) if n is not None
        ]
        log.info("Overpass: %d %s en %s", len(negocios), rubro.etiqueta.lower(), zona.nombre)
        return negocios

    async def _consultar(self, query: str) -> dict:
        """Walks the mirrors until one answers. Overpass gets overloaded often."""
        ultimo_error: Exception | None = None
        # Without an identifiable User-Agent, overpass-api.de answers 406.
        cabeceras = {"User-Agent": "LeadHunter/0.1 (prospeccion local)"}
        async with httpx.AsyncClient(timeout=self._timeout, headers=cabeceras) as cliente:
            for espejo in ESPEJOS:
                for intento in range(2):
                    try:
                        r = await cliente.post(espejo, data={"data": query})
                        if r.status_code in (429, 504):
                            espera = 5 * (intento + 1)
                            log.warning(
                                "Overpass %s saturado (%s), esperando %ds",
                                espejo.split("/")[2],
                                r.status_code,
                                espera,
                            )
                            await asyncio.sleep(espera)
                            continue
                        r.raise_for_status()
                        return r.json()
                    except Exception as e:  # noqa: BLE001 - try the next mirror
                        ultimo_error = e
                        log.warning("Overpass %s falló: %s", espejo.split("/")[2], e)
                        break
        raise RuntimeError(f"Todos los espejos de Overpass fallaron: {ultimo_error}")

    def _parsear(self, elemento: dict) -> NegocioCrudo | None:
        tags = elemento.get("tags", {})
        nombre = tags.get("name")
        if not nombre:
            return None  # a place without a name cannot be prospected

        centro = elemento.get("center", {})
        lat = elemento.get("lat", centro.get("lat"))
        lon = elemento.get("lon", centro.get("lon"))

        telefono = next((tags[k] for k in CLAVES_TELEFONO if tags.get(k)), None)
        web_cruda = next((tags[k] for k in CLAVES_WEB if tags.get(k)), None)

        redes: dict[str, str] = {}
        for red, claves in CLAVES_REDES.items():
            valor = next((tags[k] for k in claves if tags.get(k)), None)
            if valor:
                redes[red] = valor

        # If what OSM calls "website" is actually an Instagram, it goes to networks.
        # That business is commercially SIN_WEB, and one of the best leads there is.
        sitio_web = None
        if web_cruda:
            tipo, url = clasificar_url(web_cruda)
            if tipo == "web":
                sitio_web = url
            elif tipo:
                redes.setdefault(tipo, url)

        return NegocioCrudo(
            place_id=f"{elemento['type']}/{elemento['id']}",
            nombre=nombre,
            lat=lat,
            lon=lon,
            direccion=self._armar_direccion(tags),
            telefono=telefono,
            sitio_web=sitio_web,
            redes=redes,
        )

    @staticmethod
    def _armar_direccion(tags: dict) -> str | None:
        partes = [
            " ".join(p for p in (tags.get("addr:street"), tags.get("addr:housenumber")) if p),
            tags.get("addr:city"),
        ]
        direccion = ", ".join(p for p in partes if p)
        return direccion or None
