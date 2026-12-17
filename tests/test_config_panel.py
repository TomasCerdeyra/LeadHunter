"""Who can get into the panel, and that the panel depends on no sending channel.

What is guarded here is that it cannot be left open without noticing. The real
`.env` is never touched.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.config import Config, get_config
from leadhunter.models import Base
from leadhunter.objetivos import Objetivo
from leadhunter.web import crear_app
from leadhunter.web.seguridad import ErrorDeSeguridad, verificar_configuracion


@pytest.fixture(autouse=True)
def entorno_limpio():
    """Puts `os.environ` back as it was when each test finishes.

    Without this, the test of the panel password leaves it set for the rest of the
    suite and everything starts returning 401.
    """
    import os

    antes = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(antes)
    get_config.cache_clear()


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    """In-memory base, throwaway objectives and a config with no sending channels."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="La Plata")])
    # An empty `.env` of its own, whatever the machine's has. The environment
    # wins over the file, so it is cleaned there too.
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=sqlite://\n", encoding="utf-8")
    monkeypatch.setitem(Config.model_config, "env_file", env)
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    for clave in ("PANEL_PASSWORD", "PANEL_HOST"):
        monkeypatch.delenv(clave, raising=False)
    get_config.cache_clear()
    return env


@pytest.fixture
def cliente(entorno):
    with TestClient(crear_app()) as c:
        yield c


# ------------------------------------------------ minimal configuration


def test_el_panel_contesta_con_la_config_minima(cliente):
    """With only DATABASE_URL in the `.env`, the panel already works."""
    resumen = cliente.get("/api/resumen")
    assert resumen.status_code == 200
    cuerpo = resumen.json()
    assert cuerpo["base"]["disponible"] is True

    leads = cliente.get("/api/leads")
    assert leads.status_code == 200
    assert leads.json()["total"] == 0


def test_la_configuracion_del_correo_ya_no_existe(cliente):
    assert cliente.get("/api/config/correo").status_code in (404, 405)
    assert cliente.put("/api/config/correo", json={}).status_code in (404, 405)


# ------------------------------------------------------------- security


class _Cfg:
    def __init__(self, host, password=""):
        self.panel_host = host
        self.panel_password = password


def test_localhost_no_necesita_password():
    verificar_configuracion(_Cfg("127.0.0.1"))  # does not blow up


def test_abrirlo_a_la_red_sin_password_no_arranca():
    """It is the error that keeps the panel from being left open unnoticed."""
    with pytest.raises(ErrorDeSeguridad, match="no tiene contraseña"):
        verificar_configuracion(_Cfg("0.0.0.0"))


def test_abrirlo_a_la_red_con_password_esta_bien():
    verificar_configuracion(_Cfg("0.0.0.0", "una-larga"))


def test_con_password_el_panel_pide_credenciales(entorno, monkeypatch):
    monkeypatch.setenv("PANEL_PASSWORD", "abrete-sesamo")
    monkeypatch.setenv("PANEL_USUARIO", "admin")
    get_config.cache_clear()

    with TestClient(crear_app()) as c:
        assert c.get("/api/resumen").status_code == 401
        assert c.get("/api/resumen", auth=("admin", "mal")).status_code == 401
        assert c.get("/api/resumen", auth=("admin", "abrete-sesamo")).status_code == 200
