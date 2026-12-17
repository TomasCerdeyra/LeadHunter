"""Runs the audit over the pending leads and persists the result."""

import asyncio
from dataclasses import dataclass

from sqlalchemy import or_, select

from .. import objetivos as objetivos_mod
from ..cadenas import detectar_cadenas
from ..db import archivar_lead, obtener_o_crear_contacto, obtener_o_crear_email, sesion
from ..i18n import mensaje
from ..logging_setup import get_logger
from ..models import (
    DIAGNOSTICOS_VENDIBLES,
    ESCALA_VITALIDAD,
    Diagnostico,
    EstadoLead,
    Lead,
    MotivoDescarte,
    Vitalidad,
)
from ..pais import pais_de_busqueda
from ..puntaje import puntaje_de_lead
from .auditor import Auditor

log = get_logger(__name__)


@dataclass
class ResumenAuditoria:
    procesados: int = 0
    vendibles: int = 0
    solo_email: int = 0  # sellable leads that can only be reached by email
    # Sellable leads with no phone or email, a verifiable profile as the only way in.
    solo_perfil: int = 0
    sin_contacto: int = 0
    web_ok_conservados: int = 0  # sound website: not sold today, but not thrown away
    # A sound website, but from a decade ago. Counted apart from WEB_OK because it
    # is the market size for the second product.
    web_viejas: int = 0
    # Chains flagged in this run. They still count as sellable: they stay in the
    # database with `es_cadena=True` so they can be filtered.
    cadenas: int = 0
    errores: int = 0
    por_diagnostico: dict[str, int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.por_diagnostico is None:
            self.por_diagnostico = {}

    def __str__(self) -> str:
        desglose = ", ".join(f"{k}={v}" for k, v in sorted(self.por_diagnostico.items()))
        return mensaje(
            "auditoria.resumen",
            procesados=self.procesados,
            vendibles=self.vendibles,
            solo_email=self.solo_email,
            solo_perfil=self.solo_perfil,
            sin_contacto=self.sin_contacto,
            web_ok=self.web_ok_conservados,
            web_viejas=self.web_viejas,
            cadenas=self.cadenas,
            errores=self.errores,
            desglose=f" | {desglose}" if desglose else "",
        )


async def auditar_pendientes(limite: int = 50, concurrencia: int = 8) -> ResumenAuditoria:
    resumen = ResumenAuditoria()

    with sesion() as s:
        pendientes = list(
            s.scalars(
                select(Lead)
                .where(
                    or_(
                        Lead.estado == EstadoLead.NUEVO,
                        Lead.estado == EstadoLead.ERROR_AUDITORIA,
                    ),
                    Lead.intentos_auditoria < 3,
                )
                # Leads with Instagram are audited first.
                #
                # Measured on 13,359 places in La Plata: of the 960 with
                # Instagram, 96.8% have no website of their own; of the 12,123
                # that only have a numeric Facebook, 62.7%. So Instagram strongly
                # predicts that the business will qualify.
                #
                # And it goes here, in the AUDIT queue, which is the non-obvious
                # part: after auditing we know for sure whether it has a website,
                # so downstream the signal is redundant (the diagnosis already
                # says what Instagram suggested). Where it does pay off is in
                # deciding whom to look at first, because it moves ahead the ones
                # most likely to qualify, and with 334 days of accumulated queue
                # the audit order is what decides what gets seen.
                #
                # Note what is NOT done here: numeric Facebook is neither filtered
                # out nor penalized. There is no evidence it is a worse lead (same
                # confidence, 0.623 vs 0.619, and MORE phones, 88.0% vs 86.7%)
                # and it is 91% of the database.
                .order_by(Lead.tiene_instagram.desc(), Lead.creado_en)
                .limit(limite)
            )
        )
        # Each business is read with its city's country (see `Auditor.auditar`).
        paises = objetivos_mod.paises()
        # Take what is needed before releasing the session: the audit is slow
        # and it is better not to hold a pooler connection meanwhile.
        trabajos = [
            (
                l.id,
                l.sitio_web,
                l.telefono_original,
                (l.detalle_diagnostico or {}).get("redes", {}),
                paises.get(l.ciudad.strip().lower()),
            )
            for l in pendientes
        ]

    if not trabajos:
        log.info("No hay leads pendientes de auditoría")
        return resumen

    log.info("Auditando %d leads (concurrencia %d)", len(trabajos), concurrencia)
    auditor = Auditor(concurrencia=concurrencia, pais=pais_de_busqueda())
    try:
        resultados = await asyncio.gather(
            *(auditor.auditar(web, tel, redes, pais) for _, web, tel, redes, pais in trabajos),
            return_exceptions=True,
        )
    finally:
        await auditor.cerrar()

    with sesion() as s:
        for (lead_id, *_), resultado in zip(trabajos, resultados, strict=True):
            lead = s.get(Lead, lead_id)
            if lead is None:
                continue
            lead.intentos_auditoria += 1
            resumen.procesados += 1

            if isinstance(resultado, BaseException):
                lead.estado = EstadoLead.ERROR_AUDITORIA
                lead.ultimo_error = f"{type(resultado).__name__}: {resultado}"[:500]
                resumen.errores += 1
                continue

            lead.diagnostico = resultado.diagnostico
            # MERGE, not replace. Prospecting leaves the provider's email here,
            # and the audit doesn't know it: overwriting the whole dict erased
            # the email of EVERY lead before it got saved, three lines further
            # down. Result: 0 emails in the database while 63% of the
            # businesses had one.
            lead.detalle_diagnostico = {
                **(lead.detalle_diagnostico or {}),
                **resultado.detalle,
                "redes": resultado.redes,
                # The ones that prove the business built something (see
                # `urls.perfil_verificable`). Kept apart from `redes` because
                # `redes` is still useful to debug where the diagnosis came from.
                "redes_verificadas": resultado.redes_verificadas,
            }
            lead.prioridad = resultado.prioridad
            # Proof that the business exists, in its own column. See
            # `ResultadoAuditoria.vitalidad`.
            # The better of what Google said and what the website shows, on
            # `ESCALA_VITALIDAD`. A business Google reports closed stays closed:
            # a website that answers does not reopen the shop.
            if lead.vitalidad is not Vitalidad.GOOGLE_CERRADO and ESCALA_VITALIDAD.index(
                resultado.vitalidad
            ) > ESCALA_VITALIDAD.index(lead.vitalidad or Vitalidad.DESCONOCIDA):
                lead.vitalidad = resultado.vitalidad
            lead.ultimo_error = resultado.error
            resumen.por_diagnostico[resultado.diagnostico.value] = (
                resumen.por_diagnostico.get(resultado.diagnostico.value, 0) + 1
            )

            if resultado.diagnostico not in DIAGNOSTICOS_VENDIBLES:
                # It has a website that works fine: nothing to sell them TODAY.
                #
                # It used to be archived in `vistos`, which keeps six fields
                # (fuente, place_id, motivo, rubro, ciudad, fecha) and drops
                # name, phone, address, website and the diagnosis detail. That
                # destroyed two things: the market for the old-website remodeling
                # product, and the only funnel segment with positive proof that
                # the business exists (the server answered, someone pays the
                # hosting).
                #
                # Now it stays in `leads` with all its data and in a terminal
                # state, so no stage touches it. No `Contacto` or `ContactoEmail`
                # is created for it: the phone is still kept in
                # `telefono_original` and in the diagnosis detail.
                #
                # WEB_VIEJA falls into the same branch: it is the market for
                # another product (remodeling) and all the data stays stored,
                # including the signals that triggered the diagnosis.
                lead.estado = EstadoLead.NO_VENDIBLE
                if resultado.diagnostico is Diagnostico.WEB_VIEJA:
                    resumen.web_viejas += 1
                else:
                    resumen.web_ok_conservados += 1
                continue

            # The email is saved BEFORE any discard. It used to come after the
            # "no phone" cut, so a business that could only be reached by email
            # was archived in `vistos` (which doesn't store emails) and the
            # address was lost for good.
            # The provider's address wins; otherwise the one the website
            # publishes (`Auditor` stores it as `email_web`).
            detalle_lead = lead.detalle_diagnostico or {}
            if correo := detalle_lead.get("email"):
                lead.contacto_email = obtener_o_crear_email(s, correo, "proveedor")
            elif correo := detalle_lead.get("email_web"):
                lead.contacto_email = obtener_o_crear_email(s, correo, "web")

            if resultado.telefono_e164 is None:
                if lead.contacto_email is None and not resultado.redes_verificadas:
                    # No phone, no email, no verifiable profile: there is no way
                    # at all to reach the business.
                    archivar_lead(s, lead, MotivoDescarte.SIN_CONTACTO)
                    resumen.sin_contacto += 1
                    continue
                # No phone but an email or a verifiable profile: still a lead,
                # reachable that way.
                lead.estado = EstadoLead.AUDITADO
                resumen.vendibles += 1
                if lead.contacto_email is not None:
                    resumen.solo_email += 1
                else:
                    resumen.solo_perfil += 1
                continue

            # A number shared by several locations doesn't discard any of them:
            # all the leads stay and point to the same `Contacto`.
            lead.contacto = obtener_o_crear_contacto(
                s,
                resultado.telefono_e164,
                resultado.telefono_es_movil,
                resultado.origen_telefono,
            )
            lead.estado = EstadoLead.AUDITADO
            resumen.vendibles += 1

        # The score depends on what the audit just found (diagnosis, phone,
        # vitality), so it is recomputed for every lead still in the base.
        s.flush()
        for lead_id, *_ in trabajos:
            if (lead := s.get(Lead, lead_id)) is not None:
                lead.puntaje_ficha = puntaje_de_lead(lead)

        # After auditing, with the new names already in the database, chains are
        # recomputed: the third branch of something may have only just arrived.
        # It is only a flag (`es_cadena`): the lead stays in the database.
        resumen.cadenas = detectar_cadenas(s)

    log.info(str(resumen))
    return resumen
