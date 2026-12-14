"""Deletes Google's data from leads older than 30 days, when the user asks.

Google Maps Platform terms (https://cloud.google.com/maps-platform/terms,
section 3.2.3(b)) forbid caching Google Maps Content except where the Service
Specific Terms allow it. For the Places API they allow latitude/longitude for up
to 30 consecutive calendar days (Service Specific Terms 15.3), and the place_id
is exempt. Keeping the data in time is each user's responsibility, so nothing
runs on its own: `leadhunter purgar-google` empties everything that came from
Google once it is past those 30 days.

What stays is ours: the place_id, the city and category we searched, the
diagnosis and every signal the audit found on the business's own website. A
re-sweep of the same place brings Google's data back (`motor._refrescar`).

This is the minimum, not full compliance: a strict reading of the terms does not
allow storing the content even for 30 days. See `docs/aviso-legal.md`.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, or_, select

from .db import sesion
from .logging_setup import get_logger
from .models import COLUMNAS_FICHA_GOOGLE, Contacto, Fuente, Lead, ahora
from .puntaje import puntaje_de_lead

log = get_logger(__name__)

# Fixed by Google's terms, not a setting: nobody should be able to raise it.
DIAS_RETENCION_GOOGLE = 30

# Small batches keep each transaction short while the audit uses the same base.
TANDA = 200

# The `Contacto.origen` the audit gives a phone taken from the provider's card.
ORIGEN_PROVEEDOR = "proveedor"

# Google's columns besides the place card itself.
_COLUMNAS_BASICAS = ("nombre", "direccion", "telefono_original", "sitio_web", "lat", "lon")


@dataclass
class ResumenPurga:
    leads_purgados: int = 0
    contactos_borrados: int = 0
    simulado: bool = False

    def __str__(self) -> str:
        verbo = "Se purgarían" if self.simulado else "Se purgaron"
        return (
            f"{verbo} los datos de Google de {self.leads_purgados} leads "
            f"con más de {DIAS_RETENCION_GOOGLE} días; "
            f"{self.contactos_borrados} teléfonos de Google quedaron sin uso y "
            f"{'se borrarían' if self.simulado else 'se borraron'}."
        )


def condicion_vencido():
    """A Google lead that still holds Google's data and is past its 30 days.

    A lead with no date has unknown age and counts as expired. `nombre IS NOT
    NULL` makes the purge idempotent: an emptied lead is not counted again.
    """
    limite = ahora() - timedelta(days=DIAS_RETENCION_GOOGLE)
    return (
        (Lead.fuente == Fuente.GOOGLE)
        & Lead.nombre.is_not(None)
        & or_(Lead.datos_refrescados_en.is_(None), Lead.datos_refrescados_en < limite)
    )


def condicion_purgado():
    """A Google lead whose Google data was deleted and not swept again.

    Both marks are needed: a row saved before `datos_refrescados_en` existed has
    no date either, but it still holds its data until the purge empties it.
    """
    return (
        (Lead.fuente == Fuente.GOOGLE) & Lead.datos_refrescados_en.is_(None) & Lead.nombre.is_(None)
    )


def esta_purgado(lead: Lead) -> bool:
    """`condicion_purgado` for a lead already loaded."""
    return (
        lead.fuente == Fuente.GOOGLE and lead.datos_refrescados_en is None and lead.nombre is None
    )


def _redes_de_la_web(detalle: dict | None) -> dict | None:
    """Keeps the audit's findings and drops the networks the provider gave.

    `redes` and `redes_verificadas` mix both origins; `redes_en_web` names the
    ones found on the business's own website. `redes_verificadas` is a dict, or
    a list of names in leads audited by older versions.
    """
    if not detalle:
        return detalle
    de_la_web = set(detalle.get("redes_en_web") or [])
    limpio = dict(detalle)
    for clave in ("redes", "redes_verificadas"):
        valor = detalle.get(clave)
        if isinstance(valor, dict):
            quedan = {red: url for red, url in valor.items() if red in de_la_web}
        elif isinstance(valor, list):
            quedan = [red for red in valor if red in de_la_web]
        else:
            continue
        if quedan:
            limpio[clave] = quedan
        else:
            limpio.pop(clave, None)
    return limpio


def _vaciar(lead: Lead) -> None:
    for columna in (*_COLUMNAS_BASICAS, *COLUMNAS_FICHA_GOOGLE):
        setattr(lead, columna, None)
    # delete-orphan removes the reviews.
    lead.resenas = []
    lead.detalle_diagnostico = _redes_de_la_web(lead.detalle_diagnostico)
    if lead.contacto is not None and lead.contacto.origen == ORIGEN_PROVEEDOR:
        lead.contacto = None
    lead.datos_refrescados_en = None
    lead.puntaje_ficha = puntaje_de_lead(lead)


def _contactos_huerfanos(s, candidatos: set[int]) -> list[Contacto]:
    """Provider phones from the purged leads that no lead uses anymore."""
    if not candidatos:
        return []
    usados = set(s.scalars(select(Lead.contacto_id).where(Lead.contacto_id.in_(candidatos))))
    return [
        c
        for c in s.scalars(select(Contacto).where(Contacto.id.in_(candidatos - usados)))
        if c.origen == ORIGEN_PROVEEDOR
    ]


def purgar_google_vencidos(simular: bool = False) -> ResumenPurga:
    """Empties Google's data from every expired lead. Safe to run repeatedly."""
    resumen = ResumenPurga(simulado=simular)
    if simular:
        # Counted in SQL with subqueries: no id lists, whatever the base's size.
        # It is the same rule as `_vaciar` + `_contactos_huerfanos` below: a
        # change to one must go to the other (`test_simular_cuenta_sin_tocar_nada`
        # compares both counts).
        with sesion() as s:
            resumen.leads_purgados = s.scalar(
                select(func.count()).select_from(Lead).where(condicion_vencido())
            )
            de_vencidos = select(Lead.contacto_id).where(condicion_vencido())
            # Phones still used by a lead that is not expiring.
            de_vigentes = select(Lead.contacto_id).where(
                Lead.contacto_id.is_not(None), ~condicion_vencido()
            )
            resumen.contactos_borrados = s.scalar(
                select(func.count())
                .select_from(Contacto)
                .where(
                    Contacto.origen == ORIGEN_PROVEEDOR,
                    Contacto.id.in_(de_vencidos),
                    Contacto.id.not_in(de_vigentes),
                )
            )
        log.info("[simulación] %s", resumen)
        return resumen

    while True:
        with sesion() as s:
            # Locked while it is emptied: a sweep refreshing one of these rows in
            # the meantime waits, instead of having its fresh data overwritten.
            # (Postgres honours FOR UPDATE; SQLite serializes writers anyway.)
            tanda = s.scalars(
                select(Lead).where(condicion_vencido()).limit(TANDA).with_for_update()
            ).all()
            if not tanda:
                break
            candidatos = {lead.contacto_id for lead in tanda if lead.contacto_id is not None}
            for lead in tanda:
                _vaciar(lead)
            s.flush()
            for contacto in _contactos_huerfanos(s, candidatos):
                s.delete(contacto)
                resumen.contactos_borrados += 1
            resumen.leads_purgados += len(tanda)

    if resumen.leads_purgados:
        log.info("%s", resumen)
    return resumen
