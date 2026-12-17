"""What the panel does when the base does not respond.

This file exists because of a concrete gap: the panel's 644 tests always ran
against a healthy SQLite, so none of them saw coming the day Supabase paused the
project for inactivity and the six endpoints answered 500 with a blank screen.
Here the base is down on purpose.

The outage is simulated with a `creator` that blows up on connect, not with an
unreachable URL: no network, no timeouts, and the same error shape the real
driver gives (an `OperationalError` without `statement`, because it never got
to run a query).
"""

import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.models import Base
from leadhunter.objetivos import Objetivo
from leadhunter.web import crear_app
from leadhunter.web.estado_base import BaseCaida, _no_responde

# What Supabase says when a free-plan project was paused and its tenant
# stopped existing. Copied verbatim from the error the owner saw.
FALLA_REAL = "connection failed: FATAL:  (ENOTFOUND) tenant/user postgres.qhggbh not found"


def _motor_caido():
    """An engine that fails on connect, like the pooler of a paused project."""

    def explota():
        raise sqlite3.OperationalError(FALLA_REAL)

    return create_engine("sqlite://", creator=explota)


@pytest.fixture
def sin_base(tmp_path, monkeypatch):
    """The panel with the base down and the objectives intact.

    The objectives live in objetivos.json, not in the base: with the base down
    they must still show, and they are half of the Configuración screen.
    """
    engine = _motor_caido()
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="Baradero, Buenos Aires")])
    with TestClient(crear_app()) as c:
        yield c


@pytest.fixture
def base_vacia(tmp_path, monkeypatch):
    """The panel with a healthy base and not a single row.

    It is the other side of the coin: an empty base is NOT a base that is down,
    and the panel has to say different things.
    """
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="Baradero, Buenos Aires")])
    with TestClient(crear_app()) as c:
        yield c


# --- the summary does not go down ---------------------------------------


def test_el_resumen_contesta_igual_con_la_base_caida(sin_base):
    """200, not 500: it is the endpoint that draws the whole header."""
    r = sin_base.get("/api/resumen")
    assert r.status_code == 200


def test_el_resumen_avisa_que_la_base_no_responde(sin_base):
    b = sin_base.get("/api/resumen").json()["base"]
    assert b["disponible"] is False
    assert b["error"] == "base_caida"
    # The detail and the steps are what make the notice actionable: without them
    # the owner does not know whether to call a programmer or go into Supabase.
    assert "ENOTFOUND" in b["detalle"]
    assert any("supabase" in paso.lower() for paso in b["que_hacer"])
    assert any("DATABASE_URL" in paso for paso in b["que_hacer"])


def test_lo_que_no_sale_de_la_base_se_sigue_viendo(sin_base):
    """Provider and objectives come from the .env and the JSON."""
    d = sin_base.get("/api/resumen").json()
    assert d["agente"]["proveedor"]
    assert d["trabajo"]["objetivos_totales"] == 1
    assert d["actividad"] is not None


def test_los_numeros_de_la_base_viajan_en_null_y_no_en_cero(sin_base):
    """0 means "the base answered and there is nothing"; with it down, nobody knows."""
    d = sin_base.get("/api/resumen").json()
    assert d["embudo"] is None
    assert d["cola"] is None
    assert d["descartados"] is None
    assert d["datos"] is None
    assert d["base"].get("negocios_procesados") is None
    # The switch lives in the `ajustes` table: without a base there is no knowing
    # whether it is on, and saying "apagado" would be making it up.
    assert d["agente"]["encendido"] is None


# --- the other endpoints: 503 with a body, never 500 ---------------------


@pytest.mark.parametrize(
    "url",
    [
        "/api/leads",
        "/api/facetas",
        "/api/rendimiento",
        "/api/informe?ciudad=Baradero",
        "/api/exportar?formato=csv",
    ],
)
def test_los_endpoints_de_base_dan_503_y_no_500(sin_base, url):
    r = sin_base.get(url)
    assert r.status_code == 503, f"{url} contestó {r.status_code}"
    cuerpo = r.json()
    assert cuerpo["error"] == "base_caida"
    assert cuerpo["titulo"]
    assert cuerpo["que_hacer"]


def test_el_interruptor_no_miente_cuando_no_puede_guardar(sin_base):
    """Answering "ok" without having written the row would leave the panel saying
    "encendido" while the agent never finds out."""
    r = sin_base.post("/api/agente", json={"encendido": False})
    assert r.status_code == 503
    assert r.json()["error"] == "base_caida"


@pytest.mark.parametrize("url", ["/", "/api/objetivos", "/api/rubros"])
def test_lo_que_no_necesita_base_sigue_andando(sin_base, url):
    assert sin_base.get(url).status_code == 200


def test_se_pueden_editar_los_objetivos_con_la_base_caida(sin_base):
    """They live in objetivos.json. Supabase being down does not touch them."""
    r = sin_base.patch("/api/objetivos", json={"ciudad": "Baradero, Buenos Aires", "activo": False})
    assert r.status_code == 200
    assert sin_base.get("/api/objetivos").json()[0]["activo"] is False


# --- an empty base is not a base that is down ----------------------------


def test_la_base_vacia_contesta_normal(base_vacia):
    d = base_vacia.get("/api/resumen").json()
    assert d["base"]["disponible"] is True
    # An empty dict, not None: the base answered and there are no leads yet.
    assert d["embudo"] == {}
    assert d["cola"]["por_auditar"] == 0
    assert d["agente"]["encendido"] is True


def test_el_explorador_vacio_no_es_un_error(base_vacia):
    r = base_vacia.get("/api/leads")
    assert r.status_code == 200
    assert r.json()["total"] == 0


# --- classifying the error -----------------------------------------------


def test_un_error_de_consulta_no_se_disfraza_de_base_caida():
    """ "no such table" is our own bug and must stay a 500.

    Covering it with the friendly notice sends the owner to look at Supabase,
    which is exactly the problem this file fixes, but the other way around.
    """
    engine = create_engine("sqlite://")
    with pytest.raises(OperationalError) as e:
        with engine.connect() as c:
            c.execute(text("select * from tabla_que_no_existe"))
    assert _no_responde(e.value) is False


def test_un_fallo_al_conectar_si_es_base_caida():
    engine = _motor_caido()
    with pytest.raises(OperationalError) as e:
        engine.connect()
    assert _no_responde(e.value) is True


def test_el_detalle_no_filtra_la_contrasenia():
    """The detail is sent to the browser, and the error of a mistyped URL
    includes it in full."""
    caida = BaseCaida(
        ValueError("no se pudo parsear postgresql://postgres:secreto123@host:5432/db")
    )
    assert "secreto123" not in caida.detalle
    assert "***" in caida.detalle
