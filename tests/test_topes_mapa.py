"""Google map loads: counted by the app, capped per day and month from the panel.

Google bills the Maps JavaScript API per map load (Dynamic Maps SKU, 10,000
free a month). The panel asks the server to reserve one load before it creates
a Google map; when a cap is reached the server refuses and the panel falls back
to OpenStreetMap without Google leads.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter.config import get_config
from leadhunter.models import Ajuste, Base
from leadhunter.web.app import crear_app


@pytest.fixture
def cliente(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    c = get_config()
    monkeypatch.setattr(c, "google_maps_api_key", "clave-places")
    monkeypatch.setattr(c, "google_maps_js_key", "")
    with TestClient(crear_app()) as cli:
        yield cli


def _ajustes() -> dict[str, str]:
    with db.sesion() as s:
        return {a.clave: a.valor for a in s.query(Ajuste)}


def _usados(proveedor: str) -> int:
    with db.sesion() as s:
        return db.consumo_hoy(s, proveedor)


def test_sin_cambios_rigen_los_topes_del_env(cliente):
    from leadhunter.cuota import topes_mapa

    c = get_config()
    assert (c.google_mapa_cuota_diaria, c.google_mapa_cuota_mensual) == (300, 9000)
    assert topes_mapa() == (300, 9000)
    d = cliente.get("/api/config/mapa").json()
    assert (d["diario"], d["mensual"]) == (300, 9000)
    assert d["gratis_por_mes"] == 10000
    assert d["paga"] is False
    assert d["propios"] is False
    assert d["recomendado"] == {"diario": 300, "mensual": 9000}
    assert d["uso"] == {
        "hoy": {"usados": 0, "tope": 300, "quedan": 300},
        "mes": {"usados": 0, "tope": 9000, "quedan": 9000},
    }


def test_los_topes_del_mapa_se_guardan_aparte_de_los_de_pedidos(cliente):
    r = cliente.post("/api/config/mapa", json={"diario": 500, "mensual": 10000})

    assert r.status_code == 200
    assert (r.json()["diario"], r.json()["mensual"]) == (500, 10000)
    assert _ajustes() == {"google_mapa_cuota_diaria": "500", "google_mapa_cuota_mensual": "10000"}
    c = get_config()
    pedidos = cliente.get("/api/config/google").json()
    assert (pedidos["diario"], pedidos["mensual"]) == (
        c.google_cuota_diaria,
        c.google_cuota_mensual,
    )


def test_pasar_las_10000_gratis_pide_aceptar_el_cobro(cliente):
    r = cliente.post("/api/config/mapa", json={"diario": 500, "mensual": 12000})

    assert r.status_code == 400
    assert "10.000 cargas del mapa gratis por mes" in r.json()["detail"]
    assert _ajustes() == {}

    r = cliente.post(
        "/api/config/mapa", json={"diario": 500, "mensual": 12000, "acepto_cobro": True}
    )
    assert r.status_code == 200
    assert r.json()["paga"] is True


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"diario": 0, "mensual": 9000},
        {"diario": 400, "mensual": 300},
        {"diario": 10, "mensual": 100_001, "acepto_cobro": True},
        {"diario": "10", "mensual": 9000},
    ],
)
def test_topes_imposibles_no_se_guardan(cliente, cuerpo):
    r = cliente.post("/api/config/mapa", json=cuerpo)

    assert r.status_code in (400, 422)
    assert _ajustes() == {}


def test_volver_a_lo_recomendado_borra_solo_los_topes_del_mapa(cliente):
    cliente.post("/api/config/google", json={"diario": 100, "mensual": 500})
    cliente.post("/api/config/mapa", json={"diario": 500, "mensual": 10000})

    d = cliente.delete("/api/config/mapa").json()

    assert (d["diario"], d["mensual"]) == (300, 9000)
    assert d["propios"] is False
    assert _ajustes() == {"google_cuota_diaria": "100", "google_cuota_mensual": "500"}


def test_reservar_una_carga_la_cuenta_y_devuelve_la_clave(cliente):
    r = cliente.post("/api/mapa/carga", json={})

    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert d["causa"] == ""
    assert d["clave"] == "clave-places"
    assert "GOOGLE_MAPS_JS_KEY" in d["aviso"]
    assert d["uso"]["hoy"]["usados"] == 1
    assert _usados("google_mapa") == 1
    assert _usados("google") == 0


def test_con_clave_propia_del_navegador_no_hay_aviso(cliente, monkeypatch):
    monkeypatch.setattr(get_config(), "google_maps_js_key", "clave-navegador")

    d = cliente.post("/api/mapa/carga", json={}).json()

    assert d["ok"] is True
    assert d["clave"] == "clave-navegador"
    assert d["aviso"] == ""


def test_sin_ninguna_clave_no_hay_mapa_de_google(cliente, monkeypatch):
    monkeypatch.setattr(get_config(), "google_maps_api_key", "")

    d = cliente.post("/api/mapa/carga", json={}).json()

    assert d["ok"] is False
    assert d["clave"] == ""
    assert d["causa"] == "sin_clave"
    assert "GOOGLE_MAPS_API_KEY" in d["motivo"]
    assert _usados("google_mapa") == 0


def test_con_el_tope_del_dia_agotado_no_se_cuenta_ni_se_da_la_clave(cliente):
    cliente.post("/api/config/mapa", json={"diario": 2, "mensual": 9000})
    assert cliente.post("/api/mapa/carga", json={}).json()["ok"] is True
    assert cliente.post("/api/mapa/carga", json={}).json()["ok"] is True

    d = cliente.post("/api/mapa/carga", json={}).json()

    assert d["ok"] is False
    assert d["clave"] == ""
    assert d["causa"] == "tope_dia"
    assert "por día" in d["motivo"]
    assert _usados("google_mapa") == 2


def test_con_el_tope_del_mes_agotado_no_se_cuenta(cliente):
    with db.sesion() as s:
        db.registrar_uso(s, "google_mapa", 9000)

    d = cliente.post("/api/mapa/carga", json={}).json()

    assert d["ok"] is False
    assert d["causa"] == "tope_mes"
    assert "del mes" in d["motivo"]
    assert _usados("google_mapa") == 9000


def test_una_pagina_ajena_no_puede_gastar_cargas(cliente):
    # A cross-site page can send a "simple" POST (text/plain, no preflight) but
    # not a JSON one: the endpoint takes only JSON, so it cannot drain the cap.
    r = cliente.post("/api/mapa/carga", content="{}", headers={"Content-Type": "text/plain"})

    assert r.status_code == 422
    assert _usados("google_mapa") == 0


def test_reservas_simultaneas_no_pasan_el_tope(cliente):
    from concurrent.futures import ThreadPoolExecutor

    cliente.post("/api/config/mapa", json={"diario": 3, "mensual": 9000})
    with ThreadPoolExecutor(max_workers=8) as pool:
        respuestas = list(pool.map(lambda _: cliente.post("/api/mapa/carga", json={}), range(8)))

    assert sum(r.json()["ok"] for r in respuestas) == 3
    assert _usados("google_mapa") == 3


def test_la_configuracion_tiene_los_topes_del_mapa(cliente):
    """S2, S4: same block as the Places caps, with the loads used so far."""
    html = cliente.get("/").text
    # The Spanish copy lives in es.json (i18n); the panel holds its keys.
    es = cliente.get("/static/locales/es.json").text

    assert 'data-i18n="settings.mapTitle"' in html and 'data-i18n-html="settings.mapFree"' in html
    assert "Cargas del mapa de Google" in es
    assert "10.000 cargas del mapa gratis por mes" in es
    for campo in ("cfgMapaDiario", "cfgMapaMensual", "cfgMapaCobro", "cfgMapaUso"):
        assert f'id="{campo}"' in html
    assert "guardarTopes('mapa')" in html and "topesRecomendados('mapa')" in html
    assert "las cargas del mapa que pasen de 10.000 en el mes" in es
    # The Places block is unchanged.
    assert "guardarTopes()" in html and "1.000 pedidos gratis por mes" in es
