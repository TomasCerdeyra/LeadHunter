"""Single logging setup for the whole project: pretty in the console, plain in a file.

The file matters because the orchestrator can run unattended as a background
service, and there nobody is looking at the console.
"""

import logging
from logging.handlers import RotatingFileHandler

from rich.logging import RichHandler

from .config import RAIZ

_configurado = False


def configurar_logging(nivel: int = logging.INFO) -> None:
    global _configurado
    if _configurado:
        return

    dir_logs = RAIZ / "logs"
    dir_logs.mkdir(exist_ok=True)

    consola = RichHandler(rich_tracebacks=True, show_path=False, log_time_format="%H:%M:%S")
    consola.setFormatter(logging.Formatter("%(message)s"))

    archivo = RotatingFileHandler(
        dir_logs / "leadhunter.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8"
    )
    archivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)-28s %(message)s"))

    logging.basicConfig(level=nivel, handlers=[consola, archivo], force=True)

    # These libraries log every request and drown out everything else.
    for ruidosa in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(ruidosa).setLevel(logging.WARNING)

    _configurado = True


def get_logger(nombre: str) -> logging.Logger:
    configurar_logging()
    return logging.getLogger(nombre)
