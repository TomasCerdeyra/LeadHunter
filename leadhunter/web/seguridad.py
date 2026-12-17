"""Who can get into the panel.

While the panel listens on 127.0.0.1 no password is needed: to reach it you
already have to be on the computer. That changes the moment it is opened up to
be seen from a phone: then anyone on the same network can reach it, and the
panel turns the agent on and off, edits objetivos and runs actions on the
database.

That is why `crear_app` refuses to start listening outside localhost if there
is no `PANEL_PASSWORD` in the `.env`. A clear error at startup is better than a
panel left open without anyone noticing.

It uses HTTP Basic because the browser already knows how to do it: there is no
login screen to maintain and it works the same on a phone. Basic sends the
credentials encoded but NOT encrypted, so the recommendation is to come in
through Tailscale (which encrypts the whole tunnel) rather than opening a
router port.
"""

import secrets

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from ..config import Config
from ..logging_setup import get_logger

log = get_logger(__name__)

HOSTS_LOCALES = {"127.0.0.1", "localhost", "::1"}


class ErrorDeSeguridad(RuntimeError):
    """The panel is configured in a way that would leave it open."""


def verificar_configuracion(c: Config) -> None:
    """Stops startup if the panel would be exposed without a password."""
    if c.panel_host in HOSTS_LOCALES or c.panel_password:
        return
    raise ErrorDeSeguridad(
        f"El panel está configurado para escuchar en {c.panel_host}, que lo deja "
        "accesible desde otras máquinas, y no tiene contraseña.\n"
        "Poné PANEL_PASSWORD en el .env, o dejá PANEL_HOST=127.0.0.1 para que "
        "sólo se vea desde esta computadora."
    )


class AutenticacionBasica(BaseHTTPMiddleware):
    """Asks for username and password if one is configured."""

    def __init__(self, app, usuario: str, password: str) -> None:
        super().__init__(app)
        self._usuario = usuario
        self._password = password

    async def dispatch(self, request: Request, call_next):
        cabecera = request.headers.get("authorization", "")
        if not self._valida(cabecera):
            # Without WWW-Authenticate the browser does not show the login prompt.
            return _pedir_credenciales()
        return await call_next(request)

    def _valida(self, cabecera: str) -> bool:
        import base64

        if not cabecera.lower().startswith("basic "):
            return False
        try:
            crudo = base64.b64decode(cabecera[6:]).decode("utf-8")
            usuario, _, password = crudo.partition(":")
        except Exception:  # noqa: BLE001 - malformed header
            return False
        # compare_digest, not ==: comparing one character at a time leaks, through
        # how long it takes to fail, how many leading characters were right.
        return secrets.compare_digest(usuario, self._usuario) and secrets.compare_digest(
            password, self._password
        )


def _pedir_credenciales():
    from starlette.responses import Response

    return Response(
        status_code=401,
        content="Panel de LeadHunter",
        headers={"WWW-Authenticate": 'Basic realm="LeadHunter"'},
    )


__all__ = [
    "AutenticacionBasica",
    "ErrorDeSeguridad",
    "HTTPException",
    "verificar_configuracion",
]
