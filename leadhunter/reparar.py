"""Recompute diagnoses of leads already saved when a criterion changes.

New leads get the current criteria from the audit; these functions bring the
older ones up to date without a new sweep.
"""

import asyncio
from dataclasses import dataclass, field

from sqlalchemy import select

from .db import sesion
from .i18n import mensaje
from .logging_setup import get_logger
from .models import Lead

log = get_logger(__name__)

# Small batches limit what is lost if the agent touches the base at the same time.
TANDA = 50

# --------------------------------------------------------------------------
# Rediagnosis by verified social profiles
# --------------------------------------------------------------------------


@dataclass
class ResumenRediagnostico:
    revisados: int = 0
    pasaron_a_sin_web: int = 0
    siguen_solo_redes: int = 0

    def __str__(self) -> str:
        return mensaje(
            "acciones.resultado_solo_redes",
            revisados=self.revisados,
            pasaron=self.pasaron_a_sin_web,
            siguen=self.siguen_solo_redes,
        )


def rediagnosticar_solo_redes(dry_run: bool = False) -> ResumenRediagnostico:
    """Recomputes the diagnosis of SOLO_REDES leads with the new criterion.

    Until now it was enough for the provider to bring ANY social profile to mark
    SOLO_REDES. Overture carries a `facebook.com/<numeric id>` over from Meta's
    feed for almost every listed shop, so 82% of the funnel ended up in the
    top-priority diagnosis.

    Nothing needs re-auditing: the profiles are already stored in
    `detalle_diagnostico`; they just have to be looked at again with the new
    criterion.
    """
    from .auditoria.auditor import redes_verificadas_de
    from .models import PRIORIDAD_DIAGNOSTICO, Diagnostico

    resumen = ResumenRediagnostico()

    with sesion() as s:
        leads = list(s.scalars(select(Lead).where(Lead.diagnostico == Diagnostico.SOLO_REDES)))
        for lead in leads:
            resumen.revisados += 1
            detalle = dict(lead.detalle_diagnostico or {})
            verificadas = redes_verificadas_de(detalle)

            if verificadas:
                resumen.siguen_solo_redes += 1
                if not dry_run:
                    detalle["redes_verificadas"] = verificadas
                    lead.detalle_diagnostico = detalle
                continue

            resumen.pasaron_a_sin_web += 1
            if dry_run:
                continue

            detalle["redes_verificadas"] = {}
            lead.detalle_diagnostico = detalle
            lead.diagnostico = Diagnostico.SIN_WEB
            # The priority is recomputed keeping the phone adjustment it already
            # had: the difference between the two diagnoses is fixed.
            lead.prioridad += (
                PRIORIDAD_DIAGNOSTICO[Diagnostico.SIN_WEB]
                - PRIORIDAD_DIAGNOSTICO[Diagnostico.SOLO_REDES]
            ) * 10

    log.info(str(resumen))
    return resumen


# --------------------------------------------------------------------------
# Rediagnosis by site age (Phase 5a)
# --------------------------------------------------------------------------


@dataclass
class ResumenWebVieja:
    revisados: int = 0
    marcados_web_vieja: int = 0
    siguen_web_ok: int = 0
    cambiaron_a_otra_cosa: int = 0
    errores: int = 0
    interrumpido: bool = False

    def __str__(self) -> str:
        resultado = mensaje(
            "acciones.resultado_web_vieja",
            revisados=self.revisados,
            vieja=self.marcados_web_vieja,
            ok=self.siguen_web_ok,
            otra=self.cambiaron_a_otra_cosa,
            errores=self.errores,
        )
        if self.interrumpido:
            return mensaje("acciones.resultado_web_vieja_interrumpido", resultado=resultado)
        return resultado


async def rediagnosticar_web_vieja(
    dry_run: bool = True,
    limite: int | None = None,
    concurrencia: int = 6,
) -> ResumenWebVieja:
    """Looks for WEB_VIEJA among the WEB_OK leads already saved.

    Unlike `rediagnosticar_solo_redes`, **this does download each site's HTML
    again**. The age signals (the footer year, the meta generator, jQuery, layout
    tables) were never stored: until this phase the auditor did not even look at
    them, so there is nothing in the database to reread with another criterion.
    It is the difference between a one-second recompute and a network pass over
    thousands of domains, which is why there is concurrency, batching and the
    option to stop halfway here.

    It can be interrupted with Ctrl-C without breaking anything: each batch is
    saved in its own transaction and the ones that already changed stop being
    WEB_OK, so the next run starts where this one left off instead of repeating
    the work.

    The agent is not paused, unlike `recuperar_emails`. These leads are in
    NO_VENDIBLE, a terminal state: no stage of the work loop touches them, so
    there is no possible race over the same row.
    """
    from .auditoria.auditor import Auditor
    from .models import PRIORIDAD_DIAGNOSTICO, Diagnostico, EstadoLead

    resumen = ResumenWebVieja()

    with sesion() as s:
        consulta = (
            select(Lead.id)
            .where(
                Lead.estado == EstadoLead.NO_VENDIBLE,
                Lead.diagnostico == Diagnostico.WEB_OK,
                Lead.sitio_web.is_not(None),
            )
            # By id and not by priority: all that matters about the order is that
            # it is stable across runs, so an interrupted run and the next one
            # neither overlap nor skip anyone.
            .order_by(Lead.id)
        )
        if limite:
            consulta = consulta.limit(limite)
        ids = list(s.scalars(consulta))

    if not ids:
        log.info("No hay leads WEB_OK con sitio para revisar")
        return resumen

    log.info(
        "Revisando la antigüedad de %d sitios (concurrencia %d, %s)",
        len(ids),
        concurrencia,
        "simulación" if dry_run else "aplicando",
    )
    from .pais import pais_de_busqueda

    auditor = Auditor(concurrencia=concurrencia, pais=pais_de_busqueda())
    delta_prioridad = (
        PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_VIEJA] - PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_OK]
    ) * 10

    try:
        for i in range(0, len(ids), TANDA):
            tanda = ids[i : i + TANDA]
            with sesion() as s:
                trabajos = [
                    (
                        l.id,
                        l.sitio_web,
                        l.telefono_original,
                        (l.detalle_diagnostico or {}).get("redes", {}),
                    )
                    for l in (s.get(Lead, lead_id) for lead_id in tanda)
                    if l is not None and l.sitio_web
                ]

            try:
                resultados = await asyncio.gather(
                    *(auditor.auditar(web, tel, redes) for _, web, tel, redes in trabajos),
                    return_exceptions=True,
                )
            except asyncio.CancelledError:
                resumen.interrumpido = True
                break

            with sesion() as s:
                for (lead_id, _, _, _), resultado in zip(trabajos, resultados, strict=True):
                    resumen.revisados += 1
                    if isinstance(resultado, BaseException):
                        resumen.errores += 1
                        log.debug("Lead %d no se pudo revisar: %s", lead_id, resultado)
                        continue

                    if resultado.diagnostico is Diagnostico.WEB_OK:
                        resumen.siguen_web_ok += 1
                        continue

                    if resultado.diagnostico is not Diagnostico.WEB_VIEJA:
                        # The site changed since the original audit: it went
                        # down, its certificate expired, it was moved to a
                        # parking page. It is counted and reported, but NOT
                        # touched: moving it to a sellable diagnosis means
                        # putting it back into the pipeline with contact and
                        # phone dedupe, and that is a full re-audit, not a
                        # rediagnosis. This command does one thing only.
                        resumen.cambiaron_a_otra_cosa += 1
                        log.info(
                            "Lead %d hoy daría %s, no WEB_OK; se deja como está",
                            lead_id,
                            resultado.diagnostico.value,
                        )
                        continue

                    resumen.marcados_web_vieja += 1
                    if dry_run:
                        continue

                    lead = s.get(Lead, lead_id)
                    if lead is None:  # deleted in the meantime
                        continue
                    lead.diagnostico = Diagnostico.WEB_VIEJA
                    lead.detalle_diagnostico = {
                        **(lead.detalle_diagnostico or {}),
                        **resultado.detalle,
                        "redes": resultado.redes,
                        "redes_verificadas": resultado.redes_verificadas,
                    }
                    # Keep the phone adjustment the row already had: the
                    # difference between the two diagnoses is fixed.
                    lead.prioridad += delta_prioridad
                    # The site just answered, so the proof of life is refreshed
                    # with today's measurement and not one from months ago.
                    lead.vitalidad = resultado.vitalidad
                    # The state is NOT touched. It stays NO_VENDIBLE until there
                    # is a prompt that talks about a redesign; see the comment on
                    # `DIAGNOSTICOS_VENDIBLES` in `models.py`.

            log.info("%d/%d revisados", min(i + TANDA, len(ids)), len(ids))
    except (KeyboardInterrupt, asyncio.CancelledError):
        resumen.interrumpido = True
    finally:
        await auditor.cerrar()

    log.info(str(resumen))
    return resumen


# --------------------------------------------------------------------------
# Re-audit of saved websites
# --------------------------------------------------------------------------


@dataclass
class ResumenReauditoria:
    a_revisar: int = 0
    # "WEB_DEFICIENTE -> SIN_WEB": how many. Only the leads that changed.
    cambios: dict[str, int] = field(default_factory=dict)

    def __str__(self) -> str:
        if not self.cambios:
            return f"Leads con web a revisar: {self.a_revisar}. Ninguno cambió de diagnóstico."
        lineas = "\n".join(
            f"  {n:>4}  {cambio}" for cambio, n in sorted(self.cambios.items(), key=lambda c: -c[1])
        )
        return f"Leads con web revisados: {self.a_revisar}. Cambiaron:\n{lineas}"


async def reauditar_webs(dry_run: bool = True, concurrencia: int = 8) -> ResumenReauditoria:
    """Audit again every saved lead that has a website, with today's criteria.

    Unlike `rediagnosticar_web_vieja`, the lead goes through the whole audit
    again: it is put back in the audit queue and `auditar_pendientes` takes it
    like a new one. That is the only correct path when a lead may move between
    sellable and not sellable, because becoming a lead means getting its
    `Contacto` and its email, and leaving means not keeping them.

    Before going back to the queue, the lead keeps only what the provider
    gave: its email and the networks that did not come from the website. The
    rest was the old audit's reading of the page, and part of it is wrong by
    definition: the networks scraped from a directory listing are the
    directory's, not the business's.

    Stop the agent first: it audits the same queue.
    """
    from .auditoria.proceso import auditar_pendientes
    from .models import EstadoLead

    resumen = ResumenReauditoria()
    with sesion() as s:
        candidatos = s.scalars(
            select(Lead)
            .where(
                Lead.sitio_web.is_not(None),
                Lead.estado.in_(
                    [EstadoLead.AUDITADO, EstadoLead.NO_VENDIBLE, EstadoLead.ERROR_AUDITORIA]
                ),
            )
            .order_by(Lead.id)
        )
        # Filtered here and not in SQL: JSON queries differ between SQLite and
        # Postgres.
        elegidos = [l for l in candidatos if (l.detalle_diagnostico or {}).get("tiene_web")]
        resumen.a_revisar = len(elegidos)
        antes = {l.id: l.diagnostico.value if l.diagnostico else "-" for l in elegidos}
        if dry_run:
            return resumen

        for lead in elegidos:
            detalle = lead.detalle_diagnostico or {}
            de_la_web = set(detalle.get("redes_en_web") or [])
            limpio: dict = {
                "redes": {
                    red: url
                    for red, url in (detalle.get("redes") or {}).items()
                    if red not in de_la_web
                }
            }
            if detalle.get("email"):
                limpio["email"] = detalle["email"]
            lead.detalle_diagnostico = limpio
            lead.estado = EstadoLead.NUEVO
            lead.intentos_auditoria = 0
            lead.ultimo_error = None
            lead.contacto = None
            lead.contacto_email = None

    log.info("Volviendo a auditar %d leads con web", len(antes))
    while (await auditar_pendientes(limite=TANDA, concurrencia=concurrencia)).procesados:
        pass

    with sesion() as s:
        for lead_id, previo in antes.items():
            lead = s.get(Lead, lead_id)
            # A lead with no way to reach it is archived by the audit.
            despues = lead.diagnostico.value if lead and lead.diagnostico else "archivado"
            if despues != previo:
                cambio = f"{previo} -> {despues}"
                resumen.cambios[cambio] = resumen.cambios.get(cambio, 0) + 1
    return resumen
