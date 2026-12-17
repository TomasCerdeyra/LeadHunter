"""What the agent is doing right now.

The panel used to say "working" and nothing else, which in practice tells you
nothing: the cycle runs every 6 hours, so 99% of the time the agent is waiting,
and "working" made it look like it was searching at that very moment.

This keeps track of the last action and of whether something is running now, so
the panel can tell "switched on" apart from "doing something".

It lives in process memory on purpose: it is information about the current run,
not history worth storing in the database.
"""

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class Actividad:
    """Live state of the agent."""

    tarea: str | None = None  # what it is doing NOW, or None while waiting
    detalle: str = ""
    desde: datetime | None = None

    ultima_tarea: str | None = None
    ultimo_detalle: str = ""
    ultima_vez: datetime | None = None
    ultimo_resultado: str = ""

    _candado: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def empezar(self, tarea: str, detalle: str = "") -> None:
        with self._candado:
            self.tarea = tarea
            self.detalle = detalle
            self.desde = datetime.now(UTC)

    def terminar(self, resultado: str = "") -> None:
        with self._candado:
            self.ultima_tarea = self.tarea
            self.ultimo_detalle = self.detalle
            self.ultima_vez = datetime.now(UTC)
            self.ultimo_resultado = resultado
            self.tarea = None
            self.detalle = ""
            self.desde = None

    @property
    def ocupado(self) -> bool:
        return self.tarea is not None

    def segundos_corriendo(self) -> float | None:
        if self.desde is None:
            return None
        return (datetime.now(UTC) - self.desde).total_seconds()

    def como_dict(self) -> dict:
        return {
            "ocupado": self.ocupado,
            "tarea": self.tarea,
            "detalle": self.detalle,
            "segundos": round(self.segundos_corriendo() or 0),
            "ultima_tarea": self.ultima_tarea,
            "ultimo_detalle": self.ultimo_detalle,
            "ultimo_resultado": self.ultimo_resultado,
            "ultima_vez": self.ultima_vez.isoformat() if self.ultima_vez else None,
        }


# A single instance for the whole process: the bot, the scheduler and the panel
# all live in it, so they all see the same thing.
ACTIVIDAD = Actividad()
