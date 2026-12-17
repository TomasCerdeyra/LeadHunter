"""The process that stays on: it audits the prospect database nonstop.

Everything lives in a single process and a single event loop: the work loop and
the web panel. Two separate processes would mean two connections to the Supabase
pooler for no gain.

**The loop only audits.** It checks the website of every lead that came in,
nonstop, while there is a queue, and sleeps when nothing is left. Going out to
find new businesses costs Google requests (about 900 a month) and the owner
decides where to spend them: that is started by hand from the panel's «Barrido»
section (see `prospeccion/barrido.py`). The loop neither picks cities nor expands
on its own.

There are no scheduled tasks.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select

from .actividad import ACTIVIDAD
from .auditoria.proceso import auditar_pendientes
from .config import get_config
from .i18n import mensaje
from .logging_setup import get_logger
from .models import EstadoLead, Lead

log = get_logger(__name__)


@dataclass
class ResultadoCiclo:
    objetivo: str = "—"
    encontrados: int = 0
    nuevos: int = 0
    auditados: int = 0
    vendibles: int = 0
    error: str | None = None

    def __str__(self) -> str:
        if self.error:
            return mensaje("ciclo.error", objetivo=self.objetivo, error=self.error)
        return mensaje(
            "ciclo.resultado",
            objetivo=self.objetivo,
            nuevos=self.nuevos,
            encontrados=self.encontrados,
            auditados=self.auditados,
            vendibles=self.vendibles,
        )


async def ciclo_completo(limite_auditoria: int = 250) -> ResultadoCiclo:
    """One full round: audit what is in the queue.

    It no longer prospects: finding businesses is started by hand from the panel.
    """
    resultado = ResultadoCiclo(objetivo=mensaje("ciclo.auditoria"))

    from .db import agente_encendido

    if not agente_encendido():
        log.info("Agente apagado desde el panel; se saltea el ciclo")
        resultado.objetivo = mensaje("ciclo.agente_apagado")
        return resultado

    try:
        ACTIVIDAD.empezar(mensaje("actividad.revisando_webs"), mensaje("actividad.ciclo_a_mano"))
        auditoria = await auditar_pendientes(limite=limite_auditoria)
        resultado.auditados = getattr(auditoria, "procesados", 0)
        resultado.vendibles = getattr(auditoria, "vendibles", 0)
    except Exception as e:  # noqa: BLE001
        log.error("Falló la auditoría: %s", e)
        resultado.error = f"auditoría: {e}"[:200]

    ACTIVIDAD.terminar(str(resultado))
    log.info(str(resultado))
    return resultado


# --------------------------------------------------------------------------
# The continuous loop
# --------------------------------------------------------------------------


# How many consecutive failures of the same stage it takes to warn (log and panel).
# Three at a 15-minute pause is ~45 minutes stalled: enough to rule out a network
# blip, and short enough to find out the same day.
FALLOS_PARA_AVISAR = 3


@dataclass
class Paso:
    """What one turn of the loop did (or did not do).

    `fallas` is what was tried and went wrong in THIS turn, per stage. It exists
    because, since a broken stage no longer stops the following ones (see
    `un_paso`), a turn may have failed auditing and prospected fine: with a single
    `que` field that counted as a plain success.
    """

    que: str  # auditoria | apagado | pausa | sin_trabajo | error
    detalle: str = ""
    hubo_trabajo: bool = False
    fallas: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        base = f"{self.que}: {self.detalle}" if self.detalle else self.que
        # When `que` == "error" the detail ALREADY is the list of failures: no repeat.
        if self.que == "error" or not self.fallas:
            return base
        rotas = "; ".join(f"{etapa}: {motivo}" for etapa, motivo in self.fallas.items())
        return f"{base} (antes falló {rotas})"


def cola_pendiente() -> int:
    """How many leads are waiting to be audited.

    It is the same count the loop decides with and the panel shows.
    """
    from .db import sesion

    with sesion() as s:
        return (
            s.scalar(
                select(func.count(Lead.id)).where(
                    or_(
                        Lead.estado == EstadoLead.NUEVO,
                        Lead.estado == EstadoLead.ERROR_AUDITORIA,
                    ),
                    Lead.intentos_auditoria < 3,
                )
            )
            or 0
        )


async def _intentar(
    etapa: str,
    titulo: str,
    contexto: str,
    hacer: Callable[[], Awaitable[object]],
    fallas: dict[str, str],
) -> Paso | None:
    """Runs a stage. Returns the `Paso` if it worked; if it failed, records it and moves on.

    Recording instead of propagating is the whole fix: before, an exception in a
    stage went up to `bucle_de_trabajo`, which slept 15 minutes and retried THE
    SAME stage from the start, and the following ones were never reached.
    """
    ACTIVIDAD.empezar(titulo, contexto)
    try:
        salida = str(await hacer())
    except Exception as e:  # noqa: BLE001 - a broken stage does not cancel the others
        log.exception("Falló la etapa de %s", etapa)
        fallas[etapa] = str(e)[:200]
        ACTIVIDAD.terminar(f"error en {etapa}: {e}"[:200])
        return None
    ACTIVIDAD.terminar(salida)
    # `fallas` is copied: if this stage worked but an earlier one did not, the
    # loop still has to know so it can count the streak.
    return Paso(etapa, salida, hubo_trabajo=True, fallas=dict(fallas))


async def un_paso() -> Paso:
    """Does ONE thing and returns. The loop decides how long to wait based on what it did.

    It is a small unit on purpose: between steps it checks again whether the
    agent is still on, so switching it off from the panel stops it within seconds.

    The only stage is the audit: prospecting is started by hand from the panel.
    If it fails, it is recorded in `Paso.fallas` so the streak counts it.

    A stage paused from the panel is skipped entirely, as if it had no queue.
    """
    from .db import interruptores

    # SQLAlchemy is synchronous and every query to Supabase from Argentina takes
    # ~300ms. This used to happen every 6 hours and did not matter; now it happens
    # on every turn of the loop, and the event loop is the SAME one serving the
    # panel. Without `to_thread`, every check freezes the interface.
    encendido, pausadas = await asyncio.to_thread(interruptores)
    if not encendido:
        return Paso("apagado", "el interruptor del panel está en off")

    por_auditar = await asyncio.to_thread(cola_pendiente)
    c = get_config()
    fallas: dict[str, str] = {}
    # The stages this turn did not even try because they were paused by hand.
    en_pausa: list[str] = []

    # 1. Audit what was already found.
    if "auditoria" in pausadas:
        en_pausa.append("auditoría")
    elif por_auditar:
        paso = await _intentar(
            "auditoria",
            mensaje("actividad.revisando_webs"),
            mensaje("actividad.en_cola", n=por_auditar),
            lambda: auditar_pendientes(limite=c.lote_auditoria),
            fallas,
        )
        if paso is not None:
            return paso

    if fallas:
        # The only stage failed. The detail is what was tried.
        return Paso(
            "error",
            " | ".join(f"{etapa}: {motivo}" for etapa, motivo in fallas.items()),
            fallas=fallas,
        )
    if en_pausa:
        return Paso("pausa", f"en pausa desde el panel: {', '.join(en_pausa)}")
    # Nothing to audit. Prospecting is not the loop's job anymore (S12).
    return Paso(
        "sin_trabajo",
        "no hay leads por revisar; para buscar negocios nuevos, largá un barrido "
        "desde el panel (sección Barrido)",
    )


class RachaDeFallos:
    """Counts consecutive failures per stage and warns only ONCE per streak.

    The loop catches every exception and moves on, which is fine for a bad day at
    Overture and bad for a lasting outage: if Nominatim dies or Supabase drops
    out, the loop used to retry every 15 minutes forever and silently, and the
    only symptom ended up in a log nobody reads.

    One warning per streak, not one per failure: at a 15-minute pause that would
    be 96 lines a day in the log, which is the fastest way to stop reading them.
    """

    def __init__(self, tope: int = FALLOS_PARA_AVISAR) -> None:
        self._tope = tope
        self._cuenta: dict[str, int] = {}
        self._motivos: dict[str, str] = {}
        self._avisadas: set[str] = set()

    def fallo(self, etapa: str, motivo: str) -> str | None:
        n = self._cuenta.get(etapa, 0) + 1
        self._cuenta[etapa] = n
        self._motivos[etapa] = motivo
        if n < self._tope or etapa in self._avisadas:
            return None
        self._avisadas.add(etapa)
        return (
            f"{etapa}: {n} fallos seguidos ({motivo}). "
            "El agente sigue con las otras etapas, pero ésta no avanza."
        )

    def anduvo(self, etapa: str) -> str | None:
        """Resets the streak. Returns the recovery notice if a warning had been issued."""
        self._cuenta.pop(etapa, None)
        self._motivos.pop(etapa, None)
        if etapa not in self._avisadas:
            return None
        self._avisadas.discard(etapa)
        return f"{etapa} volvió a andar"

    def estancadas(self) -> list[dict]:
        """The stages that already triggered the warning and have not recovered yet.

        If the loop has been failing for a while, the panel has to be able to say
        so: nobody looks at the log alone.
        """
        return [
            {"etapa": e, "fallos": self._cuenta.get(e, 0), "motivo": self._motivos.get(e, "")}
            for e in sorted(self._avisadas)
        ]


def _avisar_si_toca(texto: str | None) -> None:
    """Writes the stall warning to the log, if there is one. The panel sees it
    through `RachaDeFallos.estancadas`."""
    if texto:
        log.warning("Aviso de estancamiento: %s", texto)


async def bucle_de_trabajo(
    vueltas: int | None = None,
    racha: RachaDeFallos | None = None,
) -> list[Paso]:
    """Works nonstop while there is a queue. `vueltas` exists for the tests.

    A failing step must not kill the loop: the provider can have a bad day and
    Supabase can drop a connection. It is recorded and the loop moves on.

    `racha` comes from outside: the service creates it, passes it here and lets
    the panel look at it, so a stall shows on screen and not only in the log.
    """
    c = get_config()
    pausas = {
        "apagado": c.pausa_apagado_seg,
        "sin_trabajo": c.pausa_esperando_seg,
        "error": c.pausa_esperando_seg,
    }
    hechos: list[Paso] = []
    racha = racha or RachaDeFallos()
    vuelta = 0

    while vueltas is None or vuelta < vueltas:
        vuelta += 1
        try:
            paso = await un_paso()
        except Exception as e:  # noqa: BLE001 - one step does not bring down the loop
            log.exception("Falló un paso del bucle")
            ACTIVIDAD.terminar(f"error: {e}")
            # Recorded as "bucle" and not as a stage: what blew up happened
            # before a stage was chosen (the switch, the queue query), so the
            # suspect is Supabase. It is the case that fails most quietly.
            paso = Paso("error", str(e)[:200], fallas={"bucle": str(e)[:200]})

        hechos.append(paso)

        for etapa, motivo in paso.fallas.items():
            _avisar_si_toca(racha.fallo(etapa, motivo))
        if paso.hubo_trabajo:
            _avisar_si_toca(racha.anduvo(paso.que))

        espera = (
            c.pausa_trabajando_seg
            if paso.hubo_trabajo
            else pausas.get(paso.que, c.pausa_esperando_seg)
        )
        if vueltas is not None and vuelta >= vueltas:
            break
        await asyncio.sleep(espera)

    return hechos


class Servicio:
    """Work loop + panel in a single process."""

    def __init__(self) -> None:
        self._c = get_config()
        self._servidor_web = None
        self._trabajo = None
        self._racha = RachaDeFallos()

    async def _al_arrancar(self) -> None:
        # The work is NOT a scheduled task: it is a loop that runs all the time
        # while there is a queue (see the module docstring).
        self._trabajo = asyncio.create_task(bucle_de_trabajo(racha=self._racha))
        await self._levantar_panel()

        from .web import app as modulo_web

        # With this the panel sees stalled stages without relying on the log.
        modulo_web.RACHA = self._racha
        log.info(
            "LeadHunter arrancó: trabaja de corrido mientras haya cola · panel en http://%s:%s",
            self._c.panel_host,
            self._c.panel_puerto,
        )

    async def _al_parar(self) -> None:
        if self._trabajo is not None:
            self._trabajo.cancel()
        if self._servidor_web is not None:
            self._servidor_web.should_exit = True
        log.info("Servicio detenido")

    async def _levantar_panel(self) -> None:
        """The panel runs in the same loop, so switching the agent off takes effect at once."""
        import uvicorn

        from .web import crear_app

        config = uvicorn.Config(
            crear_app(),
            host=self._c.panel_host,
            port=self._c.panel_puerto,
            log_level="warning",
            access_log=False,
        )
        self._servidor_web = uvicorn.Server(config)
        asyncio.create_task(self._servidor_web.serve())
        log.info("Panel en http://%s:%s", self._c.panel_host, self._c.panel_puerto)

    def correr(self) -> None:
        log.info("Servicio LeadHunter arrancando")
        asyncio.run(self._correr())

    async def _correr(self) -> None:
        """Keeps the loop alive while the work loop and the panel run."""
        await self._al_arrancar()
        try:
            await asyncio.Event().wait()  # until Ctrl-C or until the system stops it
        finally:
            await self._al_parar()
