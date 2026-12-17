"""The swept cities and how far the sweep of each one got.

Since prospecting became manual (S12) the agent neither picks cities nor expands
on its own: the owner starts a Google sweep from the panel with a city, a request
cap and, optionally, some categories. This file is the record of those cities and
their progress:

- `rubros_completos`: the categories already swept in full in the city.
- `en_curso`: for each category left halfway, the next cell to search.

With that, a new sweep of the same city does not pay twice for a (category, cell)
pair already done, and there is no obligation to finish a city.

It lives in an editable JSON and not in the database because it is read while
the database is down and because it is small. Old files (with cooldown, forced
turn, the `avance` pair or the per-category target) are migrated automatically
on load.
"""

import json
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from .config import RAIZ
from .i18n import ErrorConClave, mensaje
from .logging_setup import get_logger

log = get_logger(__name__)

ARCHIVO = RAIZ / "objetivos.json"

# Cities appear here when the owner sweeps them for the first time.
OBJETIVOS_INICIALES: list[dict] = []


@dataclass
class Objetivo:
    ciudad: str
    ultima_corrida: str | None = None
    leads_totales: int = 0
    # Kept for old files and the `/api/objetivos` toggle; no loop reads it now.
    activo: bool = True
    origen: str = "manual"
    historial: list[str] = field(default_factory=list)
    # Rubros fully swept in this city (catalog keys).
    rubros_completos: list[str] = field(default_factory=list)
    # Rubro interrupted mid-way -> next cell to search.
    en_curso: dict[str, int] = field(default_factory=dict)
    # How many grid cells one rubro takes in this city (None until swept once).
    celdas: int | None = None
    # The rubros of the last sweep; empty means the whole catalog. "Retomar"
    # relaunches with these.
    ultimos_rubros: list[str] = field(default_factory=list)
    # How the last sweep searched: "rubros" or "zona". «Retomar» repeats it.
    ultimo_modo: str = "rubros"
    # Zone sweep: cells not searched yet, as [lat_min, lon_min, lat_max,
    # lon_max]. None = never swept by zone; [] = the whole zone is done.
    zona_pendiente: list[list[float]] | None = None
    # The place itself, fixed when it is first looked up: its country code and
    # its box as [south, west, north, east]. None on cities saved before that.
    pais: str | None = None
    caja: list[float] | None = None

    @property
    def fecha_ultima(self) -> datetime | None:
        if not self.ultima_corrida:
            return None
        try:
            return datetime.fromisoformat(self.ultima_corrida)
        except ValueError:
            return None

    def dias_desde_ultima(self) -> int | None:
        fecha = self.fecha_ultima
        return (datetime.now() - fecha).days if fecha else None


_CAMPOS = {f.name for f in fields(Objetivo)}


def _copia() -> Path:
    """The backup `guardar` keeps next to the file. git never tracks it."""
    return ARCHIVO.with_name(ARCHIVO.name + ".bak")


def cargar() -> list[Objetivo]:
    if not ARCHIVO.exists():
        # objetivos.json is ignored by git, and git treats ignored files as
        # disposable: checking out an old branch that still tracked it, and
        # coming back, deleted it (2026-12-13). The copy brings back every
        # city with its zone instead of starting over empty.
        if _copia().exists():
            log.warning("No estaba objetivos.json: se recupera de %s", _copia().name)
            ARCHIVO.write_text(_copia().read_text(encoding="utf-8"), encoding="utf-8")
        else:
            log.info("No había objetivos.json, creando uno vacío")
            guardar([Objetivo(**o) for o in OBJETIVOS_INICIALES])
    datos = json.loads(ARCHIVO.read_text(encoding="utf-8"))
    return _migrar(datos)


def _migrar_avance(objetivo: Objetivo, avance: dict) -> None:
    """The old single `{"rubro", "celda"}` pair becomes per-rubro progress.

    The old sweep walked the whole catalog in order, so every rubro before the
    saved one was already finished.
    """
    from .prospeccion import rubros as catalogo

    rubro = avance["rubro"]
    for clave in catalogo.RUBROS:
        if clave == rubro:
            break
        if clave not in objetivo.rubros_completos:
            objetivo.rubros_completos.append(clave)
    objetivo.en_curso[rubro] = int(avance.get("celda") or 0)


def _migrar(datos: list[dict]) -> list[Objetivo]:
    """Collapses the old (category, city) targets into one per city.

    An old file could have five rows of "X in La Plata". Without this, loading
    would crash with `TypeError: unexpected keyword argument 'rubro'` and the agent
    would never start again. The oldest run of each city is kept.
    """
    por_ciudad: dict[str, Objetivo] = {}
    hubo_migracion = False

    for fila in datos:
        fila = dict(fila)
        if "rubro" in fila:
            fila.pop("rubro")
            hubo_migracion = True
        avance = fila.pop("avance", None)
        # Fields of older versions (cooldown turn, ...) are dropped, not fatal.
        desconocidos = set(fila) - _CAMPOS
        for clave in desconocidos:
            fila.pop(clave)
        hubo_migracion = hubo_migracion or bool(desconocidos) or avance is not None
        ciudad = fila["ciudad"]
        objetivo = Objetivo(**fila)
        if avance and avance.get("rubro"):
            _migrar_avance(objetivo, avance)
        anterior = por_ciudad.get(ciudad)
        if anterior is None:
            por_ciudad[ciudad] = objetivo
            continue
        # Keeps the OLDEST run (or "never") and adds up the leads.
        if anterior.ultima_corrida and (
            objetivo.ultima_corrida is None or objetivo.ultima_corrida < anterior.ultima_corrida
        ):
            anterior.ultima_corrida = objetivo.ultima_corrida
        anterior.leads_totales += objetivo.leads_totales
        anterior.activo = anterior.activo or objetivo.activo

    objetivos = list(por_ciudad.values())
    if hubo_migracion:
        log.info(
            "Objetivos migrados: de %d filas (rubro, ciudad) a %d ciudades",
            len(datos),
            len(objetivos),
        )
        guardar(objetivos)
    return objetivos


async def motivo_por_el_que_no_sirve(ciudad: str) -> str | None:
    """Returns why `ciudad` is not a valid target, or None if it is fine.

    Two checks, from cheapest to most expensive:

    1. That it is not a category. This mistake already happened: the panel's
       suggestions button sent the category in place of the city, and that is how
       "veterinaria" got in. Nominatim would not catch it — ask it for
       "veterinaria" in Argentina and it returns some specific vet clinic with a
       thirty-meter bounding box, so the run "works" and brings back zero.
    2. That Nominatim can locate it. If it cannot, the agent would fail anyway,
       but only when its turn came, hours later and visible only in the log.
    """
    from .prospeccion.rubros import RUBROS

    limpio = ciudad.strip().lower()
    if not limpio:
        return mensaje("error.falta_ciudad")

    # Only the first part: "Baradero, Buenos Aires" has to pass.
    primera = limpio.split(",")[0].strip()
    for rubro in RUBROS.values():
        if primera in {rubro.clave, rubro.etiqueta.lower(), *rubro.sinonimos}:
            return mensaje("objetivos.es_rubro", ciudad=repr(ciudad))

    from .pais import pais_de_busqueda
    from .prospeccion.geo import geocodificar

    try:
        await geocodificar(ciudad, pais_de_busqueda())
    except ValueError:
        return mensaje("objetivos.no_encontrado", ciudad=repr(ciudad))
    except Exception as e:  # noqa: BLE001 - Nominatim being down must not block loading
        log.warning("No se pudo verificar %r contra Nominatim: %s", ciudad, e)
    return None


def guardar(objetivos: list[Objetivo]) -> None:
    texto = json.dumps([asdict(o) for o in objetivos], indent=2, ensure_ascii=False)
    ARCHIVO.write_text(texto, encoding="utf-8")
    _copia().write_text(texto, encoding="utf-8")


def buscar(objetivos: list[Objetivo], ciudad: str) -> Objetivo | None:
    """The city as stored, matched without caring about case or spaces."""
    clave = ciudad.strip().lower()
    return next((o for o in objetivos if o.ciudad.strip().lower() == clave), None)


def paises() -> dict[str, str]:
    """City (lowercase) -> its country code, for the cities that know theirs.

    Only reads: without an objetivos.json there is nothing to say, and creating
    one here would be a side effect of auditing.
    """
    if not ARCHIVO.exists():
        return {}
    return {o.ciudad.strip().lower(): o.pais for o in cargar() if o.pais}


def asegurar(
    ciudad: str, pais: str | None = None, caja: tuple[float, ...] | list[float] | None = None
) -> Objetivo:
    """The stored city, adding it first if it is new.

    `pais` and `caja` are the place picked in the panel; a city already stored
    keeps its own.
    """
    objetivos = cargar()
    objetivo = buscar(objetivos, ciudad)
    if objetivo is None:
        objetivo = Objetivo(
            ciudad=ciudad.strip(), pais=pais, caja=list(caja) if caja is not None else None
        )
        guardar(objetivos + [objetivo])
    return objetivo


async def zona_de(objetivo: Objetivo):
    """Where to sweep `objetivo`: its saved place, or looked up and then saved.

    A city swept before places were saved was found in Argentina, when that was
    the only country: without a country chosen it keeps being looked up there. A
    new one is looked up in the chosen country (`pais.pais_de_busqueda`), or
    anywhere when there is none.
    """
    from .pais import pais_de_busqueda
    from .prospeccion import motor
    from .prospeccion.base import Zona

    if objetivo.caja:
        return Zona(objetivo.ciudad, *objetivo.caja, pais=objetivo.pais or "")

    pais = pais_de_busqueda() or ("AR" if objetivo.ultima_corrida else "")
    zona = await motor.geocodificar(objetivo.ciudad, pais)
    objetivos = cargar()
    guardado = buscar(objetivos, objetivo.ciudad)
    if guardado is not None:
        guardado.pais = zona.pais or pais or None
        guardado.caja = [zona.lat_min, zona.lon_min, zona.lat_max, zona.lon_max]
        guardar(objetivos)
    return zona


def registrar_barrido(
    ciudad: str,
    leads_nuevos: int,
    terminados: list[str],
    avance: dict | None,
    seleccion: list[str],
    celdas: int | None = None,
    requests: int = 0,
    modo: str = "rubros",
    zona_pendiente: list[list[float]] | None = None,
) -> Objetivo:
    """Saves what one sweep did: finished rubros, where it stopped, leads."""
    objetivos = cargar()
    objetivo = buscar(objetivos, ciudad)
    if objetivo is None:
        objetivo = Objetivo(ciudad=ciudad.strip())
        objetivos.append(objetivo)
    ahora = datetime.now().isoformat(timespec="seconds")
    for rubro in terminados:
        if rubro not in objetivo.rubros_completos:
            objetivo.rubros_completos.append(rubro)
        objetivo.en_curso.pop(rubro, None)
    if avance and avance.get("rubro"):
        objetivo.en_curso[avance["rubro"]] = int(avance.get("celda") or 0)
    if celdas:
        objetivo.celdas = celdas
    objetivo.ultima_corrida = ahora
    objetivo.ultimos_rubros = list(seleccion)
    objetivo.ultimo_modo = modo
    if modo == "zona":
        objetivo.zona_pendiente = list(zona_pendiente or [])
    objetivo.leads_totales += leads_nuevos
    objetivo.historial.append(f"{ahora}: {leads_nuevos} nuevos con {requests} pedidos")
    objetivo.historial = objetivo.historial[-10:]  # does not grow forever
    guardar(objetivos)
    return objetivo


def reiniciar_progreso(ciudad: str) -> None:
    """Forget what was swept in a city so it can be swept from scratch.

    Leads already found stay in the database and in `leads_totales`.
    """
    objetivos = cargar()
    objetivo = buscar(objetivos, ciudad)
    if objetivo is None:
        raise ErrorConClave("objetivos.no_barrida", ciudad=repr(ciudad))
    objetivo.rubros_completos = []
    objetivo.en_curso = {}
    objetivo.zona_pendiente = None
    guardar(objetivos)
    log.info("Progreso de barrido reiniciado para %s", objetivo.ciudad)
