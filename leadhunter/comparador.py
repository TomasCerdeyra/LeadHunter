"""Compares contact-data coverage between providers.

It exists to answer, with data, a question that costs money: is it worth putting
a card on Google Cloud, or is OpenStreetMap enough?

It runs the same category and city through both sides and compares the only
thing that matters: **how many of the businesses found can actually be contacted**.
A provider that returns 500 businesses with no phone is worth less than one that
returns 80 with WhatsApp.

It spends few requests on purpose (`presupuesto`), so the answer comes almost
free out of the free tier.
"""

from dataclasses import dataclass

from .logging_setup import get_logger
from .prospeccion.base import NegocioCrudo, Zona
from .prospeccion.geo import geocodificar
from .prospeccion.rubros import buscar_rubro

log = get_logger(__name__)


@dataclass
class Cobertura:
    proveedor: str
    total: int = 0
    con_telefono: int = 0
    con_movil: int = 0
    con_web: int = 0
    con_redes: int = 0
    contactables: int = 0
    requests: int = 0
    error: str | None = None

    @property
    def porcentaje_contactable(self) -> float:
        return (self.contactables / self.total * 100) if self.total else 0.0

    @property
    def porcentaje_movil(self) -> float:
        return (self.con_movil / self.total * 100) if self.total else 0.0


def _medir(proveedor: str, negocios: list[NegocioCrudo], pais: str) -> Cobertura:
    from .auditoria.telefono import normalizar_telefono

    c = Cobertura(proveedor=proveedor, total=len(negocios))
    for n in negocios:
        if n.telefono:
            c.con_telefono += 1
            if (norm := normalizar_telefono(n.telefono, pais)) and norm[1]:
                c.con_movil += 1
        if n.sitio_web:
            c.con_web += 1
        if n.redes:
            c.con_redes += 1
        if n.tiene_algo_de_contacto:
            c.contactables += 1
    return c


async def comparar(
    rubro_clave: str,
    ciudad: str,
    pais: str = "AR",
    presupuesto_google: int = 12,
) -> list[Cobertura]:
    """Returns the coverage of each available provider for that category and city."""
    from .config import get_config
    from .prospeccion.overpass import ProveedorOverpass

    rubro = buscar_rubro(rubro_clave)
    zona: Zona = await geocodificar(ciudad, pais)
    resultados: list[Cobertura] = []

    # --- Free providers ---
    from .prospeccion.overture import ProveedorOverture

    for constructor in (ProveedorOverpass, ProveedorOverture):
        prov = constructor()
        try:
            negocios = await prov.buscar(rubro, zona)
            resultados.append(_medir(prov.nombre, negocios, pais))
        except Exception as e:  # noqa: BLE001
            resultados.append(Cobertura(proveedor=constructor.nombre, error=str(e)[:150]))
        finally:
            await prov.cerrar()

    # --- Google ---
    if not get_config().google_habilitado:
        resultados.append(
            Cobertura(
                proveedor="google",
                error="sin GOOGLE_MAPS_API_KEY en el .env — no se puede comparar",
            )
        )
        return resultados

    from .prospeccion.google_places import ProveedorGooglePlaces

    google = ProveedorGooglePlaces(limite_requests=presupuesto_google)
    try:
        negocios = await google.buscar(rubro, zona)
        cobertura = _medir("google", negocios, pais)
        cobertura.requests = google._requests_hechas
        resultados.append(cobertura)
    except Exception as e:  # noqa: BLE001
        resultados.append(Cobertura(proveedor="google", error=str(e)[:150]))
    finally:
        await google.cerrar()

    return resultados
