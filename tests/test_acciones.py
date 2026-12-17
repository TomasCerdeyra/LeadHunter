"""The Acciones page: run something by hand and steer the loop.

Everything runs against in-memory SQLite and a temporary objetivos.json: no
network and no Supabase. Actions that would really take long are replaced by a
fake held by a semaphore, which is the only way to test "does not block" and
"one at a time" without waiting for minutes.
"""

import sqlite3
import threading
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db, orquestador
from leadhunter import objetivos as objetivos_mod
from leadhunter.models import Base, Diagnostico, EstadoLead, Fuente, Lead
from leadhunter.objetivos import Objetivo
from leadhunter.web import acciones as acciones_mod
from leadhunter.web import crear_app


def _motor():
    # StaticPool + check_same_thread: the app runs in one thread and the actions in
    # their own. Without this, each thread would open its own empty in-memory base.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


def _enchufar(monkeypatch, tmp_path, engine, objetivos=None):
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar(objetivos or [Objetivo(ciudad="La Plata")])
    # Each test starts with no runs left over: `CORRIDAS` is process-wide and one
    # test's result must not leak into the next.
    monkeypatch.setattr(acciones_mod, "CORRIDAS", acciones_mod.Corridas())


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    engine = _motor()
    _enchufar(monkeypatch, tmp_path, engine)
    with TestClient(crear_app()) as c:
        yield c


@pytest.fixture
def sin_base(tmp_path, monkeypatch):
    """The panel with the base down, as when Supabase pauses the project."""

    def explota():
        raise sqlite3.OperationalError("connection failed: FATAL: tenant not found")

    _enchufar(monkeypatch, tmp_path, create_engine("sqlite://", creator=explota))
    with TestClient(crear_app()) as c:
        yield c


@pytest.fixture
def accion_lenta(monkeypatch):
    """An action that does not finish until the test releases it.

    It is what lets the test see the intermediate state: with a real, fast action,
    "corriendo" is already over by the time the test asks.
    """
    soltar = threading.Event()

    async def dormir(ctx):
        ctx.progreso("trabajando")
        soltar.wait(timeout=10)
        return acciones_mod.Resultado("la falsa terminó", nota="no tocó nada")

    monkeypatch.setitem(
        acciones_mod.ACCIONES,
        "lenta",
        acciones_mod.Accion(
            clave="lenta",
            nombre="Acción de prueba",
            que_hace="Espera a que el test la suelte.",
            consecuencia="Ninguna.",
            correr=dormir,
            necesita_base=False,
        ),
    )
    yield soltar
    soltar.set()


def _esperar_a_que_termine(cliente, segundos: float = 10) -> dict:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        estado = cliente.get("/api/acciones/estado").json()
        if not estado["corriendo"]:
            return estado
        time.sleep(0.05)
    raise AssertionError("la acción no terminó nunca")


# --- Background work ------------------------------------------------------


def test_una_accion_larga_no_bloquea_el_request(cliente, accion_lenta):
    """Answers right away; the progress is asked for separately.

    `rediagnosticar` runs take minutes: holding the request all that time leaves
    the browser spinning, and any proxy in between cuts it off.
    """
    empezo = time.monotonic()
    r = cliente.post("/api/acciones/lenta", json={"simulacro": False})

    assert r.status_code == 202, "202: se agarró, no se terminó"
    assert time.monotonic() - empezo < 3, "el request no puede esperar a la acción"

    estado = cliente.get("/api/acciones/estado").json()
    assert estado["corriendo"] is True
    assert estado["nombre"] == "Acción de prueba"

    accion_lenta.set()
    estado = _esperar_a_que_termine(cliente)
    assert estado["resultado"]["titulo"] == "la falsa terminó"
    assert estado["error"] is None


def test_no_se_puede_largar_una_segunda_con_una_corriendo(cliente, accion_lenta):
    """Two `rediagnosticar` runs at once write the same lead from two sides."""
    assert cliente.post("/api/acciones/lenta", json={}).status_code == 202

    r = cliente.post("/api/acciones/lenta", json={})

    assert r.status_code == 409
    assert "ya hay una acción corriendo" in r.json()["detail"].lower()

    accion_lenta.set()
    _esperar_a_que_termine(cliente)
    # And when it finishes, the next one gets in: the lock releases itself.
    assert cliente.post("/api/acciones/salud", json={}).status_code == 202
    _esperar_a_que_termine(cliente)


def test_el_error_de_una_accion_queda_a_la_vista(cliente, monkeypatch):
    """A failure cannot be a screen that says nothing."""

    async def explota(ctx):
        raise RuntimeError("se cayó Overture")

    monkeypatch.setitem(
        acciones_mod.ACCIONES,
        "salud",
        replace(acciones_mod.ACCIONES["salud"], correr=explota),
    )
    cliente.post("/api/acciones/salud", json={})

    estado = _esperar_a_que_termine(cliente)
    assert "se cayó Overture" in estado["error"]
    assert estado["resultado"] is None


# --- The dry run does not write -------------------------------------------


def _solo_redes_sin_perfil(s) -> Lead:
    """SOLO_REDES only because of a numeric Facebook: `rediagnosticar` fixes it."""
    lead = Lead(
        fuente=Fuente.OVERTURE,
        place_id="pid-solo-redes",
        nombre="Kiosco Don José",
        rubro="kiosco",
        ciudad="La Plata",
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.SOLO_REDES,
        prioridad=10,
        detalle_diagnostico={"redes": {"facebook": "https://facebook.com/100012345678"}},
    )
    s.add(lead)
    return lead


def test_el_simulacro_cuenta_y_no_cambia_nada(cliente):
    with db.sesion() as s:
        _solo_redes_sin_perfil(s)

    cliente.post("/api/acciones/rediagnosticar", json={"simulacro": True})
    estado = _esperar_a_que_termine(cliente)

    assert estado["simulacro"] is True
    assert "1 pasaron a SIN_WEB" in estado["resultado"]["titulo"]
    with db.sesion() as s:
        assert s.scalar(select(Lead)).diagnostico is Diagnostico.SOLO_REDES


def test_en_serio_si_cambia(cliente):
    with db.sesion() as s:
        _solo_redes_sin_perfil(s)

    cliente.post("/api/acciones/rediagnosticar", json={"simulacro": False})
    _esperar_a_que_termine(cliente)

    with db.sesion() as s:
        assert s.scalar(select(Lead)).diagnostico is Diagnostico.SIN_WEB


# --- What cannot run right now --------------------------------------------


def test_sin_api_key_la_accion_sale_deshabilitada_con_el_motivo(cliente, monkeypatch):
    """It does not fail when clicked: it cannot be clicked, and it says why."""
    from leadhunter.config import get_config

    monkeypatch.setattr(get_config(), "google_maps_api_key", "")

    comparar = next(
        a for a in cliente.get("/api/acciones").json()["acciones"] if a["clave"] == "comparar"
    )
    assert comparar["disponible"] is False
    assert "GOOGLE_MAPS_API_KEY" in comparar["motivo"]

    # And if someone launches it anyway (old tab, curl), it is a 400 with the
    # reason, not a run that starts and blows up inside.
    r = cliente.post(
        "/api/acciones/comparar", json={"parametros": {"rubro": "kiosco", "ciudad": "La Plata"}}
    )
    assert r.status_code == 400
    assert "GOOGLE_MAPS_API_KEY" in r.json()["detail"]
    assert cliente.get("/api/acciones/estado").json()["corriendo"] is False


def test_con_la_base_caida_el_catalogo_se_ve_igual(sin_base):
    """The screen has to be able to say "this cannot run now, and why".

    A 503 here would leave the screen empty, which is exactly what nobody can read:
    it does not tell "it is down" from "it is broken" or "there is nothing".
    """
    d = sin_base.get("/api/acciones").json()

    assert d["base"]["disponible"] is False
    rediagnosticar = next(a for a in d["acciones"] if a["clave"] == "rediagnosticar")
    assert rediagnosticar["disponible"] is False
    assert "base" in rediagnosticar["motivo"].lower()
    # The whole catalog is still shown, even if it cannot run.
    assert {"rediagnosticar", "censo", "salud"} <= {a["clave"] for a in d["acciones"]}


def test_con_la_base_caida_largar_una_accion_avisa_y_no_arranca(sin_base):
    r = sin_base.post("/api/acciones/rediagnosticar", json={"simulacro": True})

    assert r.status_code == 503
    assert r.json()["error"] == "base_caida"
    assert sin_base.get("/api/acciones/estado").json()["corriendo"] is False


def test_el_catalogo_dice_lo_que_no_tiene_boton(cliente):
    """Without this, the owner cannot tell if the button is missing or held back."""
    d = cliente.get("/api/acciones").json()

    comandos = {f["comando"] for f in d["lo_hace_el_bucle"]}
    assert {"leadhunter ciclo", "leadhunter auditar"} <= comandos
    assert "leadhunter prospectar" not in comandos, "S12: el bucle ya no prospecta"
    assert all(f["por_que"] for f in d["lo_hace_el_bucle"])
    assert any(f["donde"] == "leads" for f in d["en_otra_pagina"])
    assert any(
        f["donde"] == "barrido" and f["comando"] == "leadhunter prospectar"
        for f in d["en_otra_pagina"]
    )
    assert any(f["comando"] == "leadhunter servicio" for f in d["solo_terminal"])


def test_cada_accion_dice_que_hace_y_que_consecuencia_tiene(cliente):
    """The ask was to know what can be done just by looking at the screen."""
    for a in cliente.get("/api/acciones").json()["acciones"]:
        assert a["nombre"] and not a["nombre"].islower(), "nombre en criollo, no el comando"
        assert len(a["que_hace"]) > 30
        assert len(a["consecuencia"]) > 20
        assert a["tarda"]


def test_las_que_gastan_plata_lo_dicen_con_el_numero(cliente):
    d = {a["clave"]: a for a in cliente.get("/api/acciones").json()["acciones"]}

    assert "google" in d["comparar"]["costo"].lower(), "comparar gasta requests y tiene que decirlo"
    assert d["censo"]["costo"] == "", "mirar la base no gasta nada"


# --- The next city is no longer picked: the loop does not prospect ------


def test_ya_no_se_puede_forzar_la_proxima_ciudad(cliente):
    """S12: no city rotation to steer. Sweeps are launched from «Barrido»."""
    r = cliente.post("/api/bucle/proximo", json={"ciudad": "La Plata"})
    assert r.status_code in (404, 405)
    d = cliente.get("/api/bucle").json()
    assert "proxima" not in d and "forzada" not in d


# --- Steering the loop: pausing a single stage ----------------------------


class _Prospeccion:
    encontrados = 10
    nuevos = 4
    avance = None


def _mockear(monkeypatch, hechos):
    async def auditar(limite):
        hechos.append("auditoria")
        return "auditados 5"

    async def barrer(ciudad, *a, **kw):
        hechos.append("prospeccion")
        return _Prospeccion()

    from leadhunter.prospeccion import barrido, motor

    monkeypatch.setattr(orquestador, "auditar_pendientes", auditar)
    monkeypatch.setattr(motor, "barrer_zona", barrer)
    monkeypatch.setattr(barrido, "barrer_ciudad", barrer)


@pytest.mark.asyncio
async def test_pausar_una_etapa_hace_que_el_bucle_la_saltee(cliente, monkeypatch):
    """The missing step between "everything on" and "everything off"."""
    hechos = []
    _mockear(monkeypatch, hechos)
    with db.sesion() as s:
        s.add(
            Lead(
                fuente=Fuente.OVERTURE,
                place_id="p1",
                nombre="X",
                rubro="kiosco",
                ciudad="La Plata",
                estado=EstadoLead.NUEVO,
            )
        )

    r = cliente.post("/api/bucle/etapa", json={"etapa": "auditoria", "pausada": True})
    assert r.status_code == 200

    paso = await orquestador.un_paso()

    assert hechos == [], "la etapa pausada no se intenta, y el bucle no prospecta"
    assert paso.que == "pausa"
    assert "auditoría" in paso.detalle
    assert not paso.hubo_trabajo


def test_la_pausa_sobrevive_a_un_reinicio(tmp_path, monkeypatch):
    """It goes to the `ajustes` table, not to a process variable.

    A pause forgotten on restart is worse than none: the owner thinks the audit is
    stopped when it actually resumed on its own hours ago.
    """
    engine = _motor()
    _enchufar(monkeypatch, tmp_path, engine)

    with TestClient(crear_app()) as antes:
        antes.post("/api/bucle/etapa", json={"etapa": "auditoria", "pausada": True})

    # Another process: a new app, nothing in memory. The only thing that survives
    # is what was written to the base.
    monkeypatch.setattr(acciones_mod, "CORRIDAS", acciones_mod.Corridas())
    with TestClient(crear_app()) as despues:
        etapas = {e["clave"]: e for e in despues.get("/api/bucle").json()["etapas"]}
        assert etapas["auditoria"]["pausada"] is True
        assert "prospeccion" not in etapas, "el bucle ya no prospecta"

    assert db.etapas_en_pausa() == {"auditoria"}


def test_reanudar_una_etapa_la_devuelve_al_bucle(cliente):
    cliente.post("/api/bucle/etapa", json={"etapa": "auditoria", "pausada": True})
    cliente.post("/api/bucle/etapa", json={"etapa": "auditoria", "pausada": False})

    assert db.etapas_en_pausa() == set()


def test_una_etapa_inventada_se_rechaza(cliente):
    r = cliente.post("/api/bucle/etapa", json={"etapa": "vender", "pausada": True})
    assert r.status_code == 400


def test_la_unica_etapa_que_se_pausa_es_la_auditoria(cliente):
    claves = [e["clave"] for e in cliente.get("/api/bucle").json()["etapas"]]
    assert claves == ["auditoria"]


def test_una_pausa_vieja_de_redaccion_guardada_se_ignora(cliente):
    """A base with the old row ("redaccion") breaks nothing: it is ignored."""
    db.set_ajuste(db.ETAPAS_EN_PAUSA, "redaccion,auditoria")

    assert db.etapas_en_pausa() == {"auditoria"}
    assert cliente.get("/api/resumen").json()["etapas_en_pausa"] == ["auditoria"]


def test_las_pausas_se_ven_en_el_resumen(cliente):
    """A paused stage explains a funnel that does not move; Inicio shows it."""
    cliente.post("/api/bucle/etapa", json={"etapa": "auditoria", "pausada": True})

    assert cliente.get("/api/resumen").json()["etapas_en_pausa"] == ["auditoria"]


def test_con_la_base_caida_el_bucle_muestra_lo_que_puede(sin_base):
    """Cities come from a JSON; pauses, from the base."""
    d = sin_base.get("/api/bucle").json()

    assert d["etapas"] is None, "null y no una lista vacía: no se pudo leer"
    assert d["base"]["disponible"] is False
    assert [o["ciudad"] for o in d["objetivos"]] == ["La Plata"]


def test_el_bucle_dice_que_hay_en_cola_de_cada_etapa(cliente):
    with db.sesion() as s:
        s.add(
            Lead(
                fuente=Fuente.OVERTURE,
                place_id="p1",
                nombre="X",
                rubro="kiosco",
                ciudad="La Plata",
                estado=EstadoLead.NUEVO,
            )
        )

    etapas = {e["clave"]: e for e in cliente.get("/api/bucle").json()["etapas"]}

    assert etapas["auditoria"]["en_cola"] == 1
