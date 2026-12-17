"""Project configuration, read from .env and validated at startup.

Anything secret or environment-dependent goes through here. No module reads
os.environ directly.
"""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent


class Proveedor(StrEnum):
    """Where prospects come from."""

    OVERPASS = "overpass"
    OVERTURE = "overture"
    GOOGLE = "google"


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=RAIZ / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Database ---
    # Empty = a local file, `leadhunter.db`, with nothing to set up. A Postgres
    # URL (Supabase, for one) puts the base in the cloud instead.
    database_url: str = ""

    # --- Prospecting ---
    proveedor: Proveedor = Proveedor.GOOGLE
    google_maps_api_key: str = ""
    google_cuota_diaria: int = 200
    # Monthly cap for Places requests. Sweeps ask for the full Enterprise +
    # Atmosphere field set (phone and website alone are already Enterprise);
    # that SKU's free tier is 1,000 requests per month; 900 leaves a margin.
    google_cuota_mensual: int = 900
    # Key the browser gets for the Maps JavaScript API. Optional: empty = the
    # Places key above, with a warning in the panel. Restrict it in Google
    # Cloud to HTTP referrers and to the Maps JavaScript API.
    google_maps_js_key: str = ""
    # Caps for Google map loads (Dynamic Maps SKU: 10,000 free a month; every
    # `new google.maps.Map` is one load). 9,000 leaves the same 10% margin.
    google_mapa_cuota_diaria: int = 300
    google_mapa_cuota_mensual: int = 9000

    # --- Panel web ---
    # 127.0.0.1 on purpose: listening there, only someone already on the
    # computer can reach it. Seeing it from a phone means opening it up (0.0.0.0),
    # and then nothing protects it anymore — that is why `panel_password` becomes
    # mandatory: startup refuses to go on without it. See `web/seguridad.py`.
    panel_host: str = "127.0.0.1"
    panel_puerto: int = 8777
    panel_usuario: str = "admin"
    panel_password: str = ""

    # --- Work loop pacing ---
    # The agent audits nonstop while there is a queue. These pauses exist to keep
    # the machine from pinning at 100%, not to ration the work.
    pausa_trabajando_seg: int = 5
    # When nothing is left to audit there is no point asking again every 5
    # seconds: the queue only grows when the owner starts a sweep.
    pausa_esperando_seg: int = 900
    # Switched off from the panel: checked often so that flipping the switch back
    # on takes effect almost at once instead of after 15 minutes.
    pausa_apagado_seg: int = 30
    # Batch sizes. Small on purpose: every turn of the loop checks again whether
    # the agent is still on, so switching it off stops it within seconds and not
    # after it finishes processing 250 leads.
    lote_auditoria: int = 40
    # Handbrake: with the database at this percentage of Supabase's 500MB, the
    # panel does not start new sweeps (see `prospeccion/barrido.py`).
    freno_base_por_ciento: int = 90

    # --- Business ---
    # Country to search in, as its two-letter code ("AR"). Empty = any country:
    # each place carries its own, detected when it is looked up.
    pais: str = ""

    @field_validator("pais")
    @classmethod
    def _pais_en_mayusculas(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("database_url")
    @classmethod
    def _driver_psycopg(cls, v: str) -> str:
        """SQLAlchemy needs the driver spelled out; Supabase gives the URL without it."""
        v = v.strip()
        if not v:
            return f"sqlite:///{RAIZ / 'leadhunter.db'}"
        if v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+psycopg://", 1)
        return v

    @property
    def google_habilitado(self) -> bool:
        return bool(self.google_maps_api_key)


@lru_cache
def get_config() -> Config:
    return Config()
