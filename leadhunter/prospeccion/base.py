"""Common contract for the prospect providers.

Why an interface instead of calling Google directly: Overpass is free but has
less coverage, Google has far more but needs a credit card. You can start with
one and switch to the other without touching the rest of the pipeline.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from ..i18n import mensaje
from ..models import Vitalidad

if TYPE_CHECKING:
    from .rubros import Rubro


@dataclass(frozen=True)
class Zona:
    """A geographic area to search, with its bounding box."""

    nombre: str
    lat_min: float
    lon_min: float
    lat_max: float
    lon_max: float
    # ISO code of the country the zone is in ("AR"); empty when unknown.
    pais: str = ""

    @property
    def centro(self) -> tuple[float, float]:
        return ((self.lat_min + self.lat_max) / 2, (self.lon_min + self.lon_max) / 2)

    @property
    def bbox_overpass(self) -> str:
        """Overpass QL wants (south,west,north,east)."""
        return f"{self.lat_min},{self.lon_min},{self.lat_max},{self.lon_max}"

    def __repr__(self) -> str:
        return f"<Zona {self.nombre} [{self.lat_min:.3f},{self.lon_min:.3f} .. {self.lat_max:.3f},{self.lon_max:.3f}]>"


@dataclass
class NegocioCrudo:
    """A business as the provider returned it, before auditing it."""

    place_id: str
    nombre: str
    lat: float | None = None
    lon: float | None = None
    direccion: str | None = None
    telefono: str | None = None
    email: str | None = None
    sitio_web: str | None = None
    # The provider's raw category. With the zone sweep it is what decides the
    # rubro, so it travels from the query all the way to the lead.
    categoria: str | None = None
    # Rubro key when the provider already knows it. Google searches rubro by
    # rubro, so every result carries the rubro of the query that found it and
    # there is no need to guess it from the category.
    rubro: str | None = None
    # What the provider knows about whether the business is still open. Only
    # Google reports it (`businessStatus`); the others leave it as None.
    vitalidad: Vitalidad | None = None

    # Social networks the provider already gave us. Networks but no website is
    # an obvious SOLO_REDES, and it saves us a request in the audit.
    redes: dict[str, str] = field(default_factory=dict)

    # --- Listing quality signals (only Overture publishes them for now) ---
    # Overpass and Google have nothing equivalent and leave them as None; the
    # score in `leadhunter/puntaje.py` tolerates that on purpose.
    confianza: float | None = None
    fuente_actualizada_en: datetime | None = None

    # --- Full Google listing (Google only; the others leave it as None) ---
    # `ficha` is {Lead column: value} for every column in
    # `models.COLUMNAS_FICHA_GOOGLE`, raw response included; `resenas` is a
    # list of {Resena column: value}.
    ficha: dict | None = None
    resenas: list[dict] | None = None

    @property
    def tiene_algo_de_contacto(self) -> bool:
        return bool(self.telefono or self.email or self.sitio_web or self.redes)


# Google's `priceLevels` values the owner can filter by, with their label.
# PRICE_LEVEL_FREE / UNSPECIFIED are not accepted by Text Search as a filter.
NIVELES_PRECIO: dict[str, str] = {
    "PRICE_LEVEL_INEXPENSIVE": mensaje("precio.inexpensive"),
    "PRICE_LEVEL_MODERATE": mensaje("precio.moderate"),
    "PRICE_LEVEL_EXPENSIVE": mensaje("precio.expensive"),
    "PRICE_LEVEL_VERY_EXPENSIVE": mensaje("precio.very_expensive"),
}


@dataclass(frozen=True)
class ParametrosBusqueda:
    """Optional Text Search filters chosen for one sweep (S4).

    The defaults send nothing: a sweep without parameters asks exactly what it
    always asked. Validated by `prospeccion.barrido.normalizar_parametros`.
    """

    incluir_sin_local: bool = False
    calificacion_minima: float | None = None
    niveles_precio: tuple[str, ...] = ()
    abierto_ahora: bool = False
    # Only places whose types include the rubro's includedType. Off by default:
    # small-town businesses are often filed under a generic type ("store").
    tipo_estricto: bool = False

    def cuerpo(self) -> dict:
        """The keys to add to a Text Search body; only the chosen ones."""
        cuerpo: dict = {}
        if self.incluir_sin_local:
            cuerpo["includePureServiceAreaBusinesses"] = True
        if self.calificacion_minima is not None:
            cuerpo["minRating"] = self.calificacion_minima
        if self.niveles_precio:
            cuerpo["priceLevels"] = list(self.niveles_precio)
        if self.abierto_ahora:
            cuerpo["openNow"] = True
        if self.tipo_estricto:
            cuerpo["strictTypeFiltering"] = True
        return cuerpo


class Proveedor(ABC):
    """Source of prospects."""

    nombre: str

    # Overpass returns everything in a bbox with a single query.
    # Google stops at 60 results per search, so the area has to be gridded.
    necesita_grilla: bool = False

    # Sweeping a city in pieces. Only Google uses it: one sweep costs rubros x
    # cells requests and the owner decides how many to spend each time. Before
    # `buscar`, the engine sets `rubros_a_barrer` (None = whole catalog) and
    # `progreso` ({"completos": [...], "en_curso": {rubro: next_cell}}) and,
    # optionally, `informar` (a callback for live status). After it, the
    # provider leaves `rubros_terminados`, `avance_pendiente` (the unfinished
    # {"rubro", "celda", "celdas"} pair, or None), `celdas_total` and `corte`
    # (why it stopped early, or None). The other providers ignore all of this
    # and always finish.
    puede_retomar: bool = False
    rubros_a_barrer: list[str] | None = None
    progreso: dict | None = None
    informar: Callable[[str], None] | None = None
    rubros_terminados: list[str] = []
    avance_pendiente: dict | None = None
    celdas_total: int | None = None
    corte: str | None = None
    requests_hechas: int = 0
    # Search filters for this run (only Google reads them); None = no filter.
    parametros: ParametrosBusqueda | None = None

    @abstractmethod
    async def buscar(self, rubro: "Rubro", zona: Zona) -> list[NegocioCrudo]:
        """Returns the rubro's businesses inside the zone, already deduplicated."""

    async def cerrar(self) -> None:  # noqa: B027 - optional hook, a no-op by default
        """Releases resources (HTTP clients, etc.)."""
