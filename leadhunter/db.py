"""Database connection and access helpers.

Notes on Supabase: the connection string is the *pooler* one (pgbouncer), not the
direct one — the direct one only resolves over IPv6 and usually does not work
from an Argentine home connection. Since the pooler drops idle connections,
`pool_pre_ping` is a must; without it, an orchestrator running 24/7 dies with
"server closed the connection unexpectedly" on the first query after a while of
inactivity.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from .config import get_config
from .i18n import ErrorConClave
from .logging_setup import get_logger
from .models import (
    Ajuste,
    Base,
    Contacto,
    ContactoEmail,
    Lead,
    MotivoDescarte,
    UsoApi,
    Visto,
)

log = get_logger(__name__)

_engine = None
_Sesion: sessionmaker[Session] | None = None


def get_engine():
    global _engine
    if _engine is None:
        c = get_config()
        if c.database_url.startswith("sqlite"):
            _engine = _engine_sqlite(c.database_url)
        else:
            _engine = create_engine(
                c.database_url,
                pool_pre_ping=True,  # the pooler closes idle connections
                pool_recycle=300,
                pool_size=5,
                max_overflow=2,
                connect_args={"connect_timeout": 15},
            )
    return _engine


def _engine_sqlite(url: str):
    """The local base: one file, several threads writing to it.

    SQLite takes one writer at a time. Three settings make the others wait
    their turn instead of failing with "database is locked":

    - WAL: readers do not block the writer, nor the writer the readers.
    - busy_timeout: a writer that finds the base taken waits up to 30 s.
    - BEGIN IMMEDIATE: a transaction takes the write turn when it starts. A
      plain BEGIN takes it at the first write, and two transactions that read
      first and then both write deadlock: SQLite fails one of them at once,
      without waiting, whatever the timeout.
    """
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _al_conectar(conexion, _registro) -> None:
        # Let SQLAlchemy open the transactions, so `_al_empezar` decides how.
        conexion.isolation_level = None
        cursor = conexion.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _al_empezar(conexion) -> None:
        conexion.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


def get_sessionmaker() -> sessionmaker[Session]:
    global _Sesion
    if _Sesion is None:
        _Sesion = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return _Sesion


@contextmanager
def sesion() -> Iterator[Session]:
    """Session that commits on a clean exit and rolls back if something blows up."""
    s = get_sessionmaker()()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def crear_tablas() -> None:
    Base.metadata.create_all(get_engine())
    log.info("Tablas creadas/verificadas")


def preparar_base() -> None:
    """Brings the database to the latest schema: creates it on a new install.

    Runs the Alembic migrations, so it does nothing on a base already up to
    date. The Alembic config is built in code, without `alembic.ini`, because
    loading that file reconfigures logging and silences the app's loggers.
    """
    from alembic import command
    from alembic.config import Config as ConfigAlembic

    from .config import RAIZ

    config = ConfigAlembic()
    config.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(config, "head")
    log.info("Base de datos al día")


# --------------------------------------------------------------------------
# Dedupe
# --------------------------------------------------------------------------


def obtener_o_crear_contacto(
    s: Session, telefono_e164: str, es_movil: bool, origen: str
) -> Contacto:
    """One number = one row. If it already exists, the existing one is returned.

    This is what avoids writing 5 times to the owner of a chain with 5 branches:
    all 5 leads point to the same Contacto.
    """
    contacto = s.scalar(select(Contacto).where(Contacto.telefono_e164 == telefono_e164))
    if contacto is not None:
        return contacto

    contacto = Contacto(telefono_e164=telefono_e164, es_movil=es_movil, origen=origen)
    s.add(contacto)
    s.flush()
    return contacto


def obtener_o_crear_email(s: Session, email: str, origen: str) -> ContactoEmail:
    """One address = one row, same as with phone numbers."""
    contacto = s.scalar(select(ContactoEmail).where(ContactoEmail.email == email))
    if contacto is not None:
        return contacto
    contacto = ContactoEmail(email=email, origen=origen)
    s.add(contacto)
    s.flush()
    return contacto


def ya_procesado(s: Session, fuente: str, place_id: str) -> bool:
    """True if we already looked at this business, whether lead or discard.

    Queries BOTH tables. If it only checked `leads`, discarded businesses would
    re-enter the pipeline on every run and their site would be audited again.
    """
    es_lead = s.scalar(
        select(Lead.id).where(Lead.fuente == fuente, Lead.place_id == place_id).limit(1)
    )
    if es_lead is not None:
        return True
    return (
        s.scalar(
            select(Visto.id).where(Visto.fuente == fuente, Visto.place_id == place_id).limit(1)
        )
        is not None
    )


def lead_existe(s: Session, fuente: str, place_id: str) -> bool:
    """Only checks `leads`. For the prospecting filter use `ya_procesado`."""
    return (
        s.scalar(select(Lead.id).where(Lead.fuente == fuente, Lead.place_id == place_id).limit(1))
        is not None
    )


def archivar_lead(s: Session, lead: Lead, motivo: MotivoDescarte) -> Visto:
    """Removes the lead from `leads` and leaves a record in `vistos`.

    The contact is NOT touched: other leads may share the same number.
    """
    visto = s.scalar(
        select(Visto).where(Visto.fuente == lead.fuente, Visto.place_id == lead.place_id)
    )
    if visto is None:
        visto = Visto(
            fuente=lead.fuente,
            place_id=lead.place_id,
            motivo=motivo,
            rubro=lead.rubro,
            ciudad=lead.ciudad,
        )
        s.add(visto)
    else:
        visto.motivo = motivo
    s.delete(lead)
    s.flush()
    return visto


# --------------------------------------------------------------------------
# API quota
# --------------------------------------------------------------------------


def consumo_hoy(s: Session, proveedor: str) -> int:
    hoy = date.today().isoformat()
    fila = s.scalar(select(UsoApi).where(UsoApi.fecha == hoy, UsoApi.proveedor == proveedor))
    return fila.requests if fila else 0


def registrar_uso(s: Session, proveedor: str, cantidad: int = 1) -> int:
    """Adds requests to the day's counter. Returns the running total."""
    hoy = date.today().isoformat()
    fila = s.scalar(select(UsoApi).where(UsoApi.fecha == hoy, UsoApi.proveedor == proveedor))
    if fila is None:
        fila = UsoApi(fecha=hoy, proveedor=proveedor, requests=0)
        s.add(fila)
    fila.requests += cantidad
    s.flush()
    return fila.requests


# --------------------------------------------------------------------------
# Live settings
# --------------------------------------------------------------------------

AGENTE_ACTIVO = "agente_activo"

# The loop stages that can be paused on their own, without switching off the
# whole agent. A saved stage that no longer exists (e.g. the old "redaccion") is
# ignored on read: see `pausas_desde_texto`.
ETAPAS_EN_PAUSA = "etapas_en_pausa"
ETAPAS_DEL_BUCLE = ("prospeccion", "auditoria")


def get_ajuste(clave: str, por_defecto: str = "") -> str:
    with sesion() as s:
        fila = s.get(Ajuste, clave)
        return fila.valor if fila else por_defecto


def set_ajuste(clave: str, valor: str) -> None:
    with sesion() as s:
        fila = s.get(Ajuste, clave)
        if fila is None:
            s.add(Ajuste(clave=clave, valor=valor))
        else:
            fila.valor = valor


def agente_encendido() -> bool:
    """On by default: if the switch was never touched, the agent works."""
    return get_ajuste(AGENTE_ACTIVO, "true") == "true"


def encender_agente(encendido: bool) -> None:
    set_ajuste(AGENTE_ACTIVO, "true" if encendido else "false")
    log.info("Agente %s desde el panel", "encendido" if encendido else "apagado")


def pausas_desde_texto(crudo: str) -> set[str]:
    """From the saved text to known stages. Anything unrecognized is ignored."""
    return {e.strip() for e in crudo.split(",") if e.strip() in ETAPAS_DEL_BUCLE}


def etapas_en_pausa() -> set[str]:
    return pausas_desde_texto(get_ajuste(ETAPAS_EN_PAUSA))


def pausar_etapa(etapa: str, pausada: bool) -> set[str]:
    """Pauses or resumes a loop stage. Returns how they all ended up.

    It goes to the `ajustes` table and not to a process variable on purpose: the
    service restarts (the system relaunches it, a deploy, a Ctrl-C), and a pause
    that is forgotten on restart is worse than none — the owner thinks the stage
    is paused when it has actually started running again on its own.
    """
    if etapa not in ETAPAS_DEL_BUCLE:
        raise ErrorConClave("bucle.etapa_inexistente", etapa=repr(etapa))
    quedan = etapas_en_pausa()
    quedan.add(etapa) if pausada else quedan.discard(etapa)
    set_ajuste(ETAPAS_EN_PAUSA, ",".join(sorted(quedan)))
    log.info("Etapa %s %s desde el panel", etapa, "pausada" if pausada else "reanudada")
    return quedan


def interruptores() -> tuple[bool, set[str]]:
    """The main switch and the paused stages, in a single trip to the database.

    The loop asks for both on EVERY turn, and from Argentina each round trip to
    the Supabase pooler takes ~300ms. Two separate `get_ajuste` calls would cost
    half a second per turn just to read two rows of the same table.
    """
    with sesion() as s:
        filas = {
            a.clave: a.valor
            for a in s.scalars(
                select(Ajuste).where(Ajuste.clave.in_([AGENTE_ACTIVO, ETAPAS_EN_PAUSA]))
            )
        }
    # No row = on, same as `agente_encendido`: if the switch was never touched,
    # the agent works.
    return filas.get(AGENTE_ACTIVO, "true") == "true", pausas_desde_texto(
        filas.get(ETAPAS_EN_PAUSA, "")
    )


def tamanio_base_mb(s: Session) -> float:
    """How big the database is, or 0 if the engine cannot tell.

    `pg_database_size` is Postgres-only; the tests run against SQLite, which
    lacks it. Returning 0 instead of blowing up is on purpose: this is an
    informational number and a guardrail, nothing worth bringing down a run for.
    """
    try:
        return float(
            s.execute(text("SELECT pg_database_size(current_database())/1048576.0")).scalar() or 0
        )
    except Exception:  # noqa: BLE001 - engine without that function
        return 0.0
