"""The commands run by hand, from the panel.

**What goes here and what does not.** Only one-off commands: the ones run when
needed, that finish and do not come back. The audit (`auditar`, `ciclo`) has NO
button: the continuous loop already does it on its own. Finding businesses with
Google has its own section, «Barrido» (see `web/barrido.py`), which reuses
`Corridas`.

**Why in the background.** The `rediagnosticar` commands take minutes: holding
the request open that long leaves the browser spinning, ties up a worker and
gets cut off by any proxy in between. The action runs in a separate thread and
the page polls how it is going.

**Why ONE at a time.** Two simultaneous `rediagnosticar` runs write the same
diagnosis of the same lead from two transactions; two `comparar` runs spend
twice the Google requests without anyone asking for it. The lock is real
(compare-and-swap under a lock), not a disabled button on the screen: the
screen can be open in two tabs.

**Why `ACTIVIDAD` is not reused.** The loop's activity record
(`leadhunter/actividad.py`) has exactly the shape needed, and **the class** is
reused. What cannot be shared is the instance: a manual action does not stop
the loop, so both would be writing "what I am doing" in the same place and
each would overwrite the other. Inicio would show "Purging the database" while
the agent is actually auditing.
"""

import asyncio
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..actividad import Actividad
from ..config import get_config
from ..i18n import mensaje
from ..logging_setup import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------------
# What an action receives and what it returns
# --------------------------------------------------------------------------


@dataclass
class Resultado:
    """What is shown when the action finishes.

    `titulo` alone would only be enough to say "done", which is exactly what is
    useless: the question you ask after running something is *what happened*.
    That is why the whole summary travels, and the actions that return a list
    (`censo`, `salud`) bring their table.
    """

    titulo: str
    detalle: list[str] = field(default_factory=list)
    columnas: tuple[str, ...] = ()
    filas: list[list[str]] = field(default_factory=list)
    nota: str = ""

    def como_dict(self) -> dict:
        return {
            "titulo": self.titulo,
            "detalle": self.detalle,
            "columnas": list(self.columnas),
            "filas": self.filas,
            "nota": self.nota,
        }


@dataclass
class Contexto:
    """What the action needs to know: its parameters and whether it is a dry run."""

    parametros: dict
    simulacro: bool
    progreso: Callable[[str], None]

    def texto(self, clave: str, por_defecto: str = "") -> str:
        return str(self.parametros.get(clave) or por_defecto).strip()

    def numero(self, clave: str, por_defecto: int) -> int:
        try:
            return int(self.parametros.get(clave))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return por_defecto


@dataclass(frozen=True)
class Campo:
    """A parameter the action asks for before running."""

    clave: str
    etiqueta: str
    tipo: str = "texto"  # texto | numero
    por_defecto: str = ""
    ayuda: str = ""
    # Where the screen gets the dropdown from. `app.py` resolves it, since it is
    # the one with the objetivos and the rubro catalog at hand.
    fuente: str = ""


@dataclass(frozen=True)
class Accion:
    """A command with a human name and its consequences spelled out.

    `nombre` and `que_hace` are not decoration: the request was to know what can
    be done just by looking at the screen, and "rediagnosticar-web-vieja" means
    nothing to anyone. `escribe` is what separates looking from touching, the
    only distinction that matters before pressing the button.
    """

    clave: str
    nombre: str
    que_hace: str
    consecuencia: str
    correr: Callable[[Contexto], Awaitable[Resultado]]
    escribe: bool = False
    simulacro: bool = False
    necesita_base: bool = True
    campos: tuple[Campo, ...] = ()
    # Why it cannot run right now (e.g. the API key is missing). Returns None if
    # everything is in place. It is checked against the config, without
    # touching the database: that is what lets the button show up disabled WITH
    # the reason instead of failing when pressed.
    requisito: Callable[[], str | None] | None = None
    # What it spends, with the number. Gets the open session when there is a database.
    costo: Callable[[Session | None], str] | None = None
    # How long it takes, in plain words. It decides whether you run it now or later.
    tarda: str = mensaje("acciones.tarda.segundos")


# --------------------------------------------------------------------------
# The run in progress
# --------------------------------------------------------------------------


class Corridas:
    """The one-at-a-time lock and the state of the run in progress.

    `_actividad` is the same class the loop uses: what is being done, since
    when, and what the last thing was. What is added around it is what the loop
    does not need: whether it was a dry run, the full result and the error.
    """

    def __init__(self) -> None:
        self._candado = threading.Lock()
        self._actividad = Actividad()
        self._clave: str | None = None
        self._simulacro = True
        self._resultado: Resultado | None = None
        self._error: str | None = None
        self._parametros: dict = {}

    @property
    def ocupado(self) -> bool:
        return self._actividad.ocupado

    def largar(self, accion: Accion, ctx: Contexto) -> bool:
        """Starts the action in a thread. False if another one is already running.

        The check and the mark go under the same lock on purpose: checking first
        and marking afterwards leaves a window in which two almost simultaneous
        requests both get through, which is exactly the case this prevents.
        """
        with self._candado:
            if self._actividad.ocupado:
                return False
            self._clave = accion.clave
            self._simulacro = ctx.simulacro
            self._resultado = None
            self._error = None
            self._parametros = dict(ctx.parametros)
            self._actividad.empezar(
                accion.nombre,
                mensaje("corrida.simulacro" if ctx.simulacro else "corrida.en_serio"),
            )

        hilo = threading.Thread(
            target=self._correr,
            args=(accion, ctx),
            name=f"accion-{accion.clave}",
            daemon=True,
        )
        hilo.start()
        return True

    def _correr(self, accion: Accion, ctx: Contexto) -> None:
        """The thread. With its own event loop: nothing is asked of the panel's.

        `asyncio.run`, not `run_coroutine_threadsafe` against the service's loop:
        the audit loop and this very panel live in that loop, and an action that
        spends two minutes downloading HTML would freeze them both.
        """
        try:
            resultado = asyncio.run(accion.correr(ctx))
        except Exception as e:  # noqa: BLE001 - the error is the result to show
            log.exception("Falló la acción %s", accion.clave)
            self._error = f"{type(e).__name__}: {e}"[:400]
            self._actividad.terminar(self._error)
            return
        self._resultado = resultado
        self._actividad.terminar(resultado.titulo)

    def parametro(self, clave: str):
        """A parameter of the last run launched, e.g. the city of a sweep."""
        return self._parametros.get(clave)

    def progreso(self, texto: str) -> None:
        """What the action reports while it works. Without it, a `rediagnosticar`
        is minutes of a progress bar that says nothing."""
        if self._actividad.ocupado:
            self._actividad.detalle = texto

    def como_dict(self) -> dict:
        a = self._actividad.como_dict()
        return {
            "corriendo": a["ocupado"],
            "clave": self._clave,
            "nombre": a["tarea"] or a["ultima_tarea"],
            "detalle": a["detalle"],
            "simulacro": self._simulacro,
            "segundos": a["segundos"],
            "termino_en": a["ultima_vez"],
            "resultado": self._resultado.como_dict() if self._resultado else None,
            "error": self._error,
        }


CORRIDAS = Corridas()


# --------------------------------------------------------------------------
# The actions
# --------------------------------------------------------------------------


async def _rediagnosticar(ctx: Contexto) -> Resultado:
    from ..reparar import rediagnosticar_solo_redes

    ctx.progreso(mensaje("acciones.progreso_solo_redes"))
    resumen = rediagnosticar_solo_redes(dry_run=ctx.simulacro)
    return Resultado(
        str(resumen),
        nota=mensaje("acciones.nota_simulacro") if ctx.simulacro else "",
    )


async def _rediagnosticar_web_vieja(ctx: Contexto) -> Resultado:
    from ..reparar import rediagnosticar_web_vieja

    limite = ctx.numero("limite", 200)
    ctx.progreso(
        mensaje("acciones.progreso_web_vieja", limite=limite)
        if limite
        else mensaje("acciones.progreso_web_vieja_todos")
    )
    resumen = await rediagnosticar_web_vieja(
        dry_run=ctx.simulacro, limite=limite or None, concurrencia=6
    )
    return Resultado(
        str(resumen),
        nota=mensaje("acciones.nota_simulacro")
        if ctx.simulacro
        else mensaje("acciones.nota_web_vieja"),
    )


async def _comparar(ctx: Contexto) -> Resultado:
    from ..comparador import comparar

    rubro, ciudad = ctx.texto("rubro"), ctx.texto("ciudad")
    if not rubro or not ciudad:
        raise ValueError("Faltan el rubro y la ciudad")
    presupuesto = ctx.numero("presupuesto", 12)

    ctx.progreso(f"preguntándole a cada proveedor por {rubro} en {ciudad}")
    from ..pais import pais_de_busqueda

    coberturas = await comparar(rubro, ciudad, pais_de_busqueda(), presupuesto)

    filas = []
    for c in coberturas:
        if c.error:
            filas.append([c.proveedor, c.error, "", "", "", ""])
            continue
        filas.append(
            [
                c.proveedor,
                str(c.total),
                str(c.con_telefono),
                f"{c.con_movil} ({c.porcentaje_movil:.0f}%)",
                f"{c.contactables} ({c.porcentaje_contactable:.0f}%)",
                str(c.requests or "—"),
            ]
        )

    validos = sorted((c for c in coberturas if not c.error), key=lambda c: -c.contactables)
    titulo = (
        f"{validos[0].proveedor} es el que más contactables trae: {validos[0].contactables}."
        if validos
        else "Ningún proveedor devolvió datos comparables."
    )
    return Resultado(
        titulo,
        columnas=("Proveedor", "Negocios", "Con tel.", "Celulares", "Contactables", "Requests"),
        filas=filas,
        nota="No se guardó nada en la base: esto es una medición.",
    )


async def _censo(ctx: Contexto) -> Resultado:
    from sqlalchemy import select

    from ..db import sesion
    from ..models import Lead

    ciudad, calle = ctx.texto("ciudad"), ctx.texto("calle")
    if not ciudad:
        raise ValueError("Falta la ciudad")

    with sesion() as s:
        q = select(Lead).where(Lead.ciudad == ciudad)
        if calle:
            q = q.where(Lead.direccion.ilike(f"%{calle}%"))
        leads = list(s.scalars(q.order_by(Lead.direccion, Lead.nombre)))

    if not leads:
        return Resultado(f"No hay nada en la base para {ciudad!r}.")

    # The table is capped: a big city is thousands of rows and the browser draws
    # them all. To go out walking you use one avenue at a time, not the whole
    # city; the street filter is what makes this usable.
    TOPE = 300
    filas = [
        [l.nombre or "—", l.direccion or "—", l.rubro, str(l.diagnostico or "sin auditar")]
        for l in leads[:TOPE]
    ]
    sobran = len(leads) - len(filas)
    return Resultado(
        f"{len(leads)} negocios en {ciudad}" + (f", calle {calle!r}" if calle else "") + ".",
        columnas=("Nombre", "Dirección", "Rubro", "Diagnóstico"),
        filas=filas,
        nota=(
            f"Se muestran los primeros {TOPE}; filtrá por calle para ver el resto. "
            if sobran
            else ""
        )
        + "Los que veas caminando y no estén acá son el agujero de cobertura.",
    )


async def _salud(ctx: Contexto) -> Resultado:
    from sqlalchemy import func, select, text

    from ..db import sesion
    from ..models import Lead, Visto

    LIMITE_MB = 500  # Supabase free plan

    with sesion() as s:
        n_leads = s.scalar(select(func.count(Lead.id))) or 0
        n_vistos = s.scalar(select(func.count(Visto.id))) or 0
        try:
            tablas = s.execute(
                text(
                    """SELECT relname, pg_size_pretty(pg_total_relation_size(c.oid)) AS lindo
                       FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = 'public' AND relkind = 'r'
                       ORDER BY pg_total_relation_size(c.oid) DESC"""
                )
            ).all()
            total_mb = float(
                s.execute(text("SELECT pg_database_size(current_database())/1048576.0")).scalar()
                or 0
            )
        except Exception:  # noqa: BLE001 - engine without those functions (SQLite in tests)
            tablas, total_mb = [], 0.0

    procesados = n_leads + n_vistos
    if total_mb <= 0:
        return Resultado(
            f"{procesados} negocios procesados ({n_leads} leads y {n_vistos} descartados).",
            nota="Este motor no sabe decir cuánto pesa la base; el detalle por tabla es de Postgres.",
        )

    conteos = {"leads": n_leads, "vistos": n_vistos}
    pct = total_mb / LIMITE_MB * 100
    # The ~10MB floor of an empty Postgres is subtracted: without it, the
    # projection comes out absurd when there is little data.
    por_negocio = max(total_mb - 10, 0.1) / procesados if procesados else 0
    capacidad = int((LIMITE_MB - 10) / por_negocio) if por_negocio else 0

    return Resultado(
        f"{total_mb:.0f} MB de {LIMITE_MB} ({pct:.0f}% del plan free de Supabase).",
        detalle=[
            f"{procesados} negocios procesados. A este ritmo entran ~{capacidad:,} "
            "antes de llegar al límite.".replace(",", ".")
        ]
        if capacidad
        else [],
        columnas=("Tabla", "Tamaño", "Filas"),
        filas=[[nombre, lindo, str(conteos.get(nombre, ""))] for nombre, lindo in tablas],
    )


# --------------------------------------------------------------------------
# The catalog
# --------------------------------------------------------------------------


def _falta_google() -> str | None:
    if get_config().google_habilitado:
        return None
    return mensaje("acciones.falta_google")


def _costo_comparar(s: Session | None) -> str:
    return mensaje("acciones.costo_comparar")


ACCIONES: dict[str, Accion] = {
    a.clave: a
    for a in [
        Accion(
            clave="rediagnosticar",
            nombre=mensaje("acciones.rediagnosticar.nombre"),
            que_hace=mensaje("acciones.rediagnosticar.que_hace"),
            consecuencia=mensaje("acciones.rediagnosticar.consecuencia"),
            correr=_rediagnosticar,
            escribe=True,
            simulacro=True,
            tarda=mensaje("acciones.tarda.par_de_minutos"),
        ),
        Accion(
            clave="rediagnosticar-web-vieja",
            nombre=mensaje("acciones.web_vieja.nombre"),
            que_hace=mensaje("acciones.web_vieja.que_hace"),
            consecuencia=mensaje("acciones.web_vieja.consecuencia"),
            correr=_rediagnosticar_web_vieja,
            escribe=True,
            simulacro=True,
            tarda=mensaje("acciones.tarda.minutos_con_red"),
            campos=(
                Campo(
                    "limite",
                    mensaje("acciones.web_vieja.limite"),
                    "numero",
                    "200",
                    mensaje("acciones.web_vieja.limite_ayuda"),
                ),
            ),
        ),
        Accion(
            clave="comparar",
            nombre=mensaje("acciones.comparar.nombre"),
            que_hace=mensaje("acciones.comparar.que_hace"),
            consecuencia=mensaje("acciones.comparar.consecuencia"),
            correr=_comparar,
            escribe=False,
            requisito=_falta_google,
            costo=_costo_comparar,
            tarda=mensaje("acciones.tarda.menos_de_un_minuto"),
            campos=(
                Campo(
                    "rubro",
                    mensaje("acciones.campo.rubro"),
                    "texto",
                    "",
                    mensaje("acciones.campo.rubro_ayuda"),
                    fuente="rubros",
                ),
                Campo(
                    "ciudad",
                    mensaje("acciones.campo.ciudad"),
                    "texto",
                    "",
                    mensaje("acciones.campo.ciudad_ayuda"),
                    fuente="ciudades",
                ),
                Campo(
                    "presupuesto",
                    mensaje("acciones.comparar.presupuesto"),
                    "numero",
                    "12",
                    mensaje("acciones.comparar.presupuesto_ayuda"),
                ),
            ),
        ),
        Accion(
            clave="censo",
            nombre=mensaje("acciones.censo.nombre"),
            que_hace=mensaje("acciones.censo.que_hace"),
            consecuencia=mensaje("acciones.censo.consecuencia"),
            correr=_censo,
            escribe=False,
            tarda=mensaje("acciones.tarda.segundos"),
            campos=(
                Campo(
                    "ciudad",
                    mensaje("acciones.campo.ciudad"),
                    "texto",
                    "",
                    mensaje("acciones.campo.ciudad_ayuda"),
                    fuente="ciudades",
                ),
                Campo(
                    "calle",
                    mensaje("acciones.censo.calle"),
                    "texto",
                    "",
                    mensaje("acciones.censo.calle_ayuda"),
                ),
            ),
        ),
        Accion(
            clave="salud",
            nombre=mensaje("acciones.salud.nombre"),
            que_hace=mensaje("acciones.salud.que_hace"),
            consecuencia=mensaje("acciones.salud.consecuencia"),
            correr=_salud,
            escribe=False,
            tarda=mensaje("acciones.tarda.segundos"),
        ),
    ]
}


# --------------------------------------------------------------------------
# What has NO button, and why
# --------------------------------------------------------------------------

# Having the screen say so is half the point: without it, the owner is left
# wondering whether someone forgot the button or there is a reason.

LO_HACE_EL_BUCLE = [
    {
        "comando": "leadhunter auditar",
        "nombre": mensaje("acciones.bucle.auditar.nombre"),
        "por_que": mensaje("acciones.bucle.auditar.por_que"),
    },
    {
        "comando": "leadhunter ciclo",
        "nombre": mensaje("acciones.bucle.ciclo.nombre"),
        "por_que": mensaje("acciones.bucle.ciclo.por_que"),
    },
]

SOLO_TERMINAL = [
    {
        "comando": "leadhunter servicio",
        "nombre": mensaje("acciones.terminal.servicio.nombre"),
        "por_que": mensaje("acciones.terminal.servicio.por_que"),
    },
    {
        "comando": "leadhunter panel",
        "nombre": mensaje("acciones.terminal.panel.nombre"),
        "por_que": mensaje("acciones.terminal.panel.por_que"),
    },
]


def _en_otra_pagina(comando: str, donde: str) -> dict:
    return {
        "comando": f"leadhunter {comando}",
        "nombre": mensaje(f"acciones.pagina.{comando}"),
        "donde": donde,
    }


EN_OTRA_PAGINA = [
    _en_otra_pagina("informe", "informe"),
    _en_otra_pagina("exportar", "leads"),
    _en_otra_pagina("leads", "leads"),
    _en_otra_pagina("ver", "leads"),
    _en_otra_pagina("rendimiento", "rendimiento"),
    _en_otra_pagina("estado", "inicio"),
    _en_otra_pagina("prospectar", "barrido"),
    _en_otra_pagina("objetivos", "barrido"),
    _en_otra_pagina("config", "configuracion"),
    _en_otra_pagina("rubros", "configuracion"),
]
