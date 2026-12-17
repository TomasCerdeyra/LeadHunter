"""The only place the panel touches the database, and the one that can say "it is down".

The panel used to show three different things the same way (a blank screen):
the database not answering, the database answering with nothing loaded, and
the code breaking. The day Supabase paused the project for inactivity, all
six endpoints answered 500 and the owner had no way to tell which of the three
it was.

The first one lives here. `base()` wraps `sesion()` and translates "could not
reach the database" into `BaseCaida`. Whatever the database answers, zero rows
included, passes straight through: an empty database is a normal state of the
system and each panel card explains it with its own text.

It covers the whole block, not just the session it opens: inside
`with base():` you can call functions that open their own session
(`agente_encendido`, `tablero`, `informe_ciudad`) and the error still comes out
classified.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import ArgumentError, DBAPIError, DisconnectionError, NoSuchModuleError
from sqlalchemy.orm import Session

from ..db import sesion
from ..i18n import mensaje
from ..logging_setup import get_logger

log = get_logger(__name__)

# What to do, in the order worth checking it. It goes to the browser and is
# shown as is: a banner that only says "connection error" leaves the owner
# exactly where the blank screen did.
QUE_HACER = [
    mensaje("base.que_hacer.pausado"),
    mensaje("base.que_hacer.url"),
    mensaje("base.que_hacer.esperar"),
]

# The error for a malformed URL includes the whole URL, password and all, and
# this text is sent to the browser. It is masked before it leaves the process.
_CREDENCIALES = re.compile(r"://[^/\s]*:[^/\s@]*@")


class BaseCaida(RuntimeError):
    """The database could not be reached.

    Not the same as "the database answered and there is nothing": that is not
    an error, it is the normal state of a freshly installed system.
    """

    def __init__(self, causa: Exception) -> None:
        # `orig` is the driver's error ("FATAL: tenant/user ... not found"),
        # without the SQL and parameters SQLAlchemy attaches to its own. It is
        # the only line that tells anyone what happened.
        crudo = str(getattr(causa, "orig", None) or causa).strip()
        self.detalle = _CREDENCIALES.sub("://***:***@", crudo.splitlines()[0])[:200]
        super().__init__(self.detalle)


def _no_responde(e: Exception) -> bool:
    """Is it "could not reach the database" or "the query is wrong"?

    `statement is None` means the error happened while opening the connection,
    not while running a query: DNS that does not resolve, a paused project, a
    changed password. `connection_invalidated` is the other half: the
    connection died midway, which is what the Supabase pooler does to idle ones.

    An error WITH a `statement` does not count: "no such column" is our bug and
    has to stay a loud 500. Covering it with a friendly banner that says "check
    Supabase" sends the owner looking for the problem in the wrong place, which
    is exactly what this fixes.
    """
    if isinstance(e, DBAPIError):
        return e.statement is None or bool(e.connection_invalidated)
    # Malformed URL or missing driver: there was never a database to reach.
    return isinstance(e, ArgumentError | NoSuchModuleError | DisconnectionError)


@contextmanager
def base() -> Iterator[Session]:
    """`sesion()`, but translating "the database is not answering" into `BaseCaida`."""
    try:
        with sesion() as s:
            yield s
    except BaseCaida:
        raise
    except Exception as e:
        if not _no_responde(e):
            raise
        caida = BaseCaida(e)
        # Warning, not error: the process is healthy, what went down is
        # something outside. The log must keep the cause, because the browser
        # only gets a single line.
        log.warning("La base no responde: %s", caida.detalle)
        raise caida from e


def como_dict(e: BaseCaida) -> dict:
    """The body the browser sees. Same format in the 503s and in the summary."""
    return {
        "disponible": False,
        "error": "base_caida",
        "titulo": mensaje("base.titulo"),
        "detalle": e.detalle,
        "que_hacer": QUE_HACER,
    }
