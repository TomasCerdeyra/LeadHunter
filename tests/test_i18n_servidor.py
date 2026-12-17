"""Server texts follow the panel's language (S3, S4).

The panel sends `Accept-Language`. English when its first language starts with
`en`, Spanish otherwise; with no header every text stays exactly as before, so
the CLI and the rest of the suite see no change.
"""

import re
import sqlite3
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db, i18n, orquestador
from leadhunter import objetivos as objetivos_mod
from leadhunter.actividad import ACTIVIDAD
from leadhunter.auditoria.proceso import ResumenAuditoria
from leadhunter.config import get_config
from leadhunter.models import Base, Diagnostico, EstadoLead, Fuente, Lead
from leadhunter.objetivos import Objetivo
from leadhunter.prospeccion import barrido
from leadhunter.prospeccion.etiquetas import TIPOS_GOOGLE_ES, etiqueta_rubro
from leadhunter.prospeccion.rubros import RUBROS
from leadhunter.web import barrido as barrido_web
from leadhunter.web import crear_app

SIN = None
ES = {"Accept-Language": "es-AR"}
EN = {"Accept-Language": "en-US,en;q=0.9"}


def _motor():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    engine = _motor()
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="La Plata")])
    monkeypatch.setattr(barrido_web, "BARRIDO", barrido_web.nuevo_registro())
    c = get_config()
    monkeypatch.setattr(c, "google_maps_api_key", "clave-de-prueba")
    monkeypatch.setattr(c, "google_maps_js_key", "")
    monkeypatch.setattr(c, "google_cuota_mensual", 900)
    monkeypatch.setattr(c, "google_cuota_diaria", 200)
    with TestClient(crear_app()) as cli:
        yield cli


@pytest.fixture
def sin_base(tmp_path, monkeypatch):
    def explota():
        raise sqlite3.OperationalError("connection failed: tenant not found")

    engine = create_engine("sqlite://", creator=explota)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="La Plata")])
    with TestClient(crear_app()) as cli:
        yield cli


def _en_tres_idiomas(cliente, metodo, url, **kwargs):
    """The same request with no header, with Spanish and with English."""
    salida = []
    for cabecera in (SIN, ES, EN):
        r = cliente.request(metodo, url, headers=cabecera or {}, **kwargs)
        salida.append(r)
    return salida


# --- the language of a request ---------------------------------------------


@pytest.mark.parametrize(
    "cabecera, idioma",
    [
        (None, "es"),
        ("", "es"),
        ("es-AR", "es"),
        ("es-AR,es;q=0.9,en;q=0.8", "es"),
        ("en", "en"),
        ("en-US,en;q=0.9", "en"),
        ("EN-gb", "en"),
        ("fr-FR,en;q=0.5", "es"),
    ],
)
def test_el_idioma_sale_del_primer_idioma_de_la_cabecera(cabecera, idioma):
    assert i18n.idioma_de(cabecera) == idioma


# --- one representative per source family ----------------------------------


def test_un_error_400_de_un_valueerror_sigue_el_idioma(cliente):
    sin, es, en = _en_tres_idiomas(
        cliente, "POST", "/api/config/google", json={"diario": 0, "mensual": 10}
    )

    esperado = "Los topes tienen que ser números mayores que cero."
    assert sin.status_code == es.status_code == en.status_code == 400
    assert sin.json()["detail"] == esperado
    assert es.json()["detail"] == esperado
    assert en.json()["detail"] == "Both limits must be numbers greater than zero."


def test_un_error_400_escrito_en_el_endpoint_sigue_el_idioma(cliente):
    sin, es, en = _en_tres_idiomas(cliente, "POST", "/api/objetivos", json={"ciudad": "  "})

    assert sin.json()["detail"] == es.json()["detail"] == "Falta la ciudad"
    assert en.json()["detail"] == "The city is missing."


def test_el_motivo_de_la_cuota_del_mapa_sigue_el_idioma(cliente, monkeypatch):
    monkeypatch.setattr(get_config(), "google_maps_api_key", "")

    sin, es, en = _en_tres_idiomas(cliente, "POST", "/api/mapa/carga", json={})

    assert sin.json()["causa"] == en.json()["causa"] == "sin_clave"
    assert sin.json()["motivo"].startswith("Falta la clave de Google en el .env")
    assert es.json()["motivo"] == sin.json()["motivo"]
    assert en.json()["motivo"].startswith("The Google key is missing from .env")


def test_el_cartel_de_base_caida_sigue_el_idioma(sin_base):
    sin, es, en = _en_tres_idiomas(sin_base, "GET", "/api/leads")

    assert sin.status_code == en.status_code == 503
    assert sin.json()["titulo"] == "No me puedo conectar a la base de datos"
    assert es.json() == sin.json()
    assert en.json()["titulo"] == "I can't connect to the database"
    assert en.json()["que_hacer"][0].startswith("Go to supabase.com")
    # The driver's own error is not ours to translate.
    assert en.json()["detalle"] == sin.json()["detalle"]


def test_el_resumen_con_la_base_caida_sigue_el_idioma(sin_base):
    sin, _, en = _en_tres_idiomas(sin_base, "GET", "/api/resumen")

    assert sin.json()["base"]["titulo"] == "No me puedo conectar a la base de datos"
    assert en.json()["base"]["titulo"] == "I can't connect to the database"


def test_las_etiquetas_de_rubro_siguen_el_idioma(cliente):
    with db.sesion() as s:
        for i, rubro in enumerate(("gimnasio", "locksmith", "tattoo_parlor")):
            s.add(
                Lead(
                    fuente=Fuente.GOOGLE,
                    place_id=f"p{i}",
                    nombre=f"Negocio {i}",
                    rubro=rubro,
                    ciudad="La Plata",
                )
            )

    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/facetas")

    def etiquetas(r):
        return {f["valor"]: f["etiqueta"] for f in r.json()["rubros"]}

    assert etiquetas(sin) == {
        "gimnasio": "Gimnasios",
        "locksmith": "Cerrajería",
        "tattoo_parlor": "tattoo parlor",
    }
    assert etiquetas(es) == etiquetas(sin)
    assert etiquetas(en) == {
        "gimnasio": "Gyms",
        "locksmith": "Locksmiths",
        "tattoo_parlor": "Tattoo parlor",
    }


def test_el_catalogo_de_rubros_y_su_dolor_siguen_el_idioma(cliente):
    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/rubros")

    gym_sin = next(r for r in sin.json() if r["clave"] == "gimnasio")
    gym_en = next(r for r in en.json() if r["clave"] == "gimnasio")
    assert es.json() == sin.json()
    assert gym_sin["etiqueta"] == "Gimnasios"
    assert gym_sin["dolor"].startswith("la gente busca gimnasio cerca")
    assert gym_en["etiqueta"] == "Gyms"
    assert gym_en["dolor"] and gym_en["dolor"] != gym_sin["dolor"]


def test_los_niveles_de_precio_siguen_el_idioma(cliente):
    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/barrido")

    def niveles(r):
        return {n["clave"]: n["etiqueta"] for n in r.json()["niveles_precio"]}

    assert niveles(sin)["PRICE_LEVEL_INEXPENSIVE"] == "Económico"
    assert niveles(es) == niveles(sin)
    assert niveles(en)["PRICE_LEVEL_INEXPENSIVE"] == "Inexpensive"


def test_el_catalogo_de_acciones_sigue_el_idioma(cliente):
    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/acciones")

    def salud(r):
        return next(a for a in r.json()["acciones"] if a["clave"] == "salud")

    assert salud(sin)["nombre"] == "Cuánto pesa la base"
    assert es.json()["acciones"] == sin.json()["acciones"]
    assert salud(en)["nombre"] == "How big the database is"
    censo = next(a for a in en.json()["acciones"] if a["clave"] == "censo")
    assert censo["campos"][0]["etiqueta"] == "City"
    assert en.json()["solo_terminal"][0]["comando"] == "leadhunter servicio"
    assert en.json()["solo_terminal"][0]["nombre"] == "Start the agent"


def test_las_etapas_del_bucle_siguen_el_idioma(cliente):
    sin, _, en = _en_tres_idiomas(cliente, "GET", "/api/bucle")

    assert sin.json()["etapas"][0]["nombre"] == "Revisar sus webs"
    assert en.json()["etapas"][0]["nombre"] == "Review their websites"


# --- sweeps -----------------------------------------------------------------


def _esperar(cliente, corriendo: bool):
    for _ in range(300):
        if cliente.get("/api/barrido/estado").json()["corriendo"] is corriendo:
            return
        time.sleep(0.01)
    raise AssertionError("the sweep never changed state")


def test_el_resultado_y_el_progreso_de_un_barrido_siguen_el_idioma(cliente, monkeypatch):
    """A real sweep stopped by a full database: its title comes from
    `prospeccion/barrido.py`, its detail from the web review after it."""
    monkeypatch.setattr(barrido, "base_llena", lambda: (True, 97.0))

    r = cliente.post(
        "/api/barrido",
        json={"ciudad": "La Plata", "presupuesto": 10, "rubros": ["gimnasio"]},
        headers=EN,
    )
    assert r.status_code == 202, r.text
    _esperar(cliente, False)

    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/barrido/estado")
    assert sin.json()["nombre"] == "Barrido de La Plata"
    assert sin.json()["resultado"]["titulo"] == (
        "La base está al 97%: no se barre para no llenarla. "
        "Liberá espacio en tu base de datos y probá de nuevo."
    )
    assert es.json() == sin.json()
    assert en.json()["nombre"] == "Sweep of La Plata"
    assert en.json()["resultado"]["titulo"].startswith("The database is 97% full")


def test_el_detalle_de_un_barrido_con_negocios_nuevos_sigue_el_idioma(cliente, monkeypatch):
    async def falso(ciudad, presupuesto, rubros=None, informar=None, parametros=None, modo=""):
        informar(i18n.mensaje("barrido.progreso_zona", negocios=3, celdas=4, pedidos=5))
        return barrido.ResultadoBarrido(ciudad=ciudad, requests=5, nuevos=2, mensaje="Listo")

    async def revisar(limite):
        return ResumenAuditoria(procesados=2, vendibles=1)

    monkeypatch.setattr(barrido, "barrer_ciudad", falso)
    monkeypatch.setattr(barrido_web.auditoria_proceso, "auditar_pendientes", revisar)

    cliente.post("/api/barrido", json={"ciudad": "La Plata", "presupuesto": 10})
    _esperar(cliente, False)

    sin, _, en = _en_tres_idiomas(cliente, "GET", "/api/barrido/estado")
    assert sin.json()["resultado"]["detalle"] == ["Webs revisadas: 2 (1 para contactar)"]
    assert en.json()["resultado"]["detalle"] == ["Websites reviewed: 2 (1 to contact)"]


def test_el_progreso_de_un_barrido_en_curso_sigue_el_idioma(cliente, monkeypatch):
    soltar = threading.Event()

    async def falso(ciudad, presupuesto, rubros=None, informar=None, parametros=None, modo=""):
        informar(i18n.mensaje("barrido.progreso_zona", negocios=3, celdas=4, pedidos=5))
        soltar.wait(5)
        return barrido.ResultadoBarrido(ciudad=ciudad)

    monkeypatch.setattr(barrido, "barrer_ciudad", falso)
    try:
        cliente.post("/api/barrido", json={"ciudad": "La Plata", "presupuesto": 10})
        _esperar(cliente, True)
        for _ in range(300):
            if cliente.get("/api/barrido/estado").json()["detalle"] != "en serio":
                break
            time.sleep(0.01)
        sin, _, en = _en_tres_idiomas(cliente, "GET", "/api/barrido/estado")
    finally:
        soltar.set()

    assert sin.json()["detalle"] == "Toda la zona · 3 negocios · 4 celdas por mirar · 5 pedidos"
    assert en.json()["detalle"] == "Whole area · 3 businesses · 4 cells to go · 5 requests"


def test_reiniciar_una_ciudad_que_se_barre_desde_un_pedido_en_ingles_se_rechaza(
    cliente, monkeypatch
):
    """Whether a city is being swept must not depend on the language the sweep
    was launched in."""
    soltar = threading.Event()

    async def falso(ciudad, presupuesto, rubros=None, informar=None, parametros=None, modo=""):
        soltar.wait(5)
        return barrido.ResultadoBarrido(ciudad=ciudad)

    monkeypatch.setattr(barrido, "barrer_ciudad", falso)
    try:
        r = cliente.post("/api/barrido", json={"ciudad": "La Plata", "presupuesto": 10}, headers=EN)
        assert r.status_code == 202
        _esperar(cliente, True)

        for cabecera in (SIN, ES, EN):
            r = cliente.post(
                "/api/barrido/reiniciar", json={"ciudad": "La Plata"}, headers=cabecera or {}
            )
            assert r.status_code == 409
        assert r.json()["detail"] == "That city is being swept right now. Wait for it to finish."
        # Another city is not blocked by it.
        r = cliente.post("/api/barrido/reiniciar", json={"ciudad": "Otra"}, headers=EN)
        assert r.status_code == 404
    finally:
        soltar.set()


# --- activity in the header ------------------------------------------------


def test_la_actividad_del_bucle_sigue_el_idioma(cliente, monkeypatch):
    for campo in ("tarea", "detalle", "ultima_tarea", "ultimo_detalle", "ultimo_resultado"):
        monkeypatch.setattr(ACTIVIDAD, campo, getattr(ACTIVIDAD, campo))

    async def auditar(limite):
        return ResumenAuditoria(procesados=4, vendibles=1)

    monkeypatch.setattr(orquestador, "auditar_pendientes", auditar)
    import asyncio

    asyncio.run(orquestador.ciclo_completo())

    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/resumen")
    a_sin, a_en = sin.json()["actividad"], en.json()["actividad"]
    assert a_sin["ultima_tarea"] == "Revisando sus webs"
    assert a_sin["ultimo_detalle"] == "ciclo a mano"
    assert (
        a_sin["ultimo_resultado"]
        == "auditoría: 0 leads nuevos de 0 encontrados, 4 auditados (1 vendibles)"
    )
    assert es.json()["actividad"] == a_sin
    assert a_en["ultima_tarea"] == "Reviewing their websites"
    assert a_en["ultimo_detalle"] == "manual run"
    assert a_en["ultimo_resultado"] == "audit: 0 new leads out of 0 found, 4 audited (1 sellable)"


# --- the catalogs are complete ---------------------------------------------


def test_cada_mensaje_tiene_espaniol_e_ingles_con_los_mismos_huecos():
    huecos = re.compile(r"{(\w+)[^}]*}")
    for clave, textos in i18n.MENSAJES.items():
        assert set(textos) == set(i18n.IDIOMAS), clave
        assert textos["es"].strip() and textos["en"].strip(), clave
        assert set(huecos.findall(textos["es"])) == set(huecos.findall(textos["en"])), clave


def test_cada_rubro_y_cada_tipo_de_google_tiene_nombre_en_ingles():
    for clave, rubro in RUBROS.items():
        assert rubro.etiqueta_en.strip(), clave
        assert rubro.dolor_en.strip(), clave
        assert etiqueta_rubro(clave).en == rubro.etiqueta_en
    for clave in TIPOS_GOOGLE_ES:
        en = etiqueta_rubro(clave).en
        assert en.strip() and en != clave, clave


def test_un_texto_sigue_siendo_el_texto_en_espaniol():
    """The CLI, the logs and `except ValueError` keep seeing Spanish."""
    t = i18n.mensaje("cuota.topes_positivos")
    assert t == "Los topes tienen que ser números mayores que cero."
    assert str(ValueError(t)) == t
    assert (
        i18n.texto("cuota.topes_positivos", "en")
        == "Both limits must be numbers greater than zero."
    )
    e = i18n.ErrorConClave("cuota.topes_positivos")
    assert isinstance(e, ValueError)
    assert str(e) == "Los topes tienen que ser números mayores que cero."


# --- results of the panel's actions ------------------------------------------


def _esperar_accion(cliente, segundos: float = 10) -> None:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if not cliente.get("/api/acciones/estado").json()["corriendo"]:
            return
        time.sleep(0.05)
    raise AssertionError("the action never finished")


def test_el_resultado_de_rediagnosticar_sigue_el_idioma(cliente):
    with db.sesion() as s:
        s.add(
            Lead(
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
        )
    cliente.post("/api/acciones/rediagnosticar", json={"simulacro": True})
    _esperar_accion(cliente)

    sin, es, en = _en_tres_idiomas(cliente, "GET", "/api/acciones/estado")

    assert sin.json()["resultado"] == es.json()["resultado"]
    assert sin.json()["resultado"]["titulo"] == (
        "Revisados 1 leads SOLO_REDES: 1 pasaron a SIN_WEB, 0 tenían un perfil real."
    )
    assert sin.json()["resultado"]["nota"] == (
        "Esto fue un simulacro: no se tocó ningún diagnóstico."
    )
    assert en.json()["resultado"]["titulo"] == (
        "Checked 1 “social media only” leads: 1 moved to no website, 0 had a real profile."
    )
    assert en.json()["resultado"]["nota"] == "This was a dry run: no diagnosis was changed."


def test_el_tope_pedido_en_el_error_de_cobro_lleva_separador_en_ingles(cliente):
    sin, es, en = _en_tres_idiomas(
        cliente, "POST", "/api/config/google", json={"diario": 500, "mensual": 90000}
    )

    assert sin.json()["detail"] == es.json()["detail"]
    assert "un tope de 90000 por mes" in sin.json()["detail"]
    assert "a limit of 90,000 a month" in en.json()["detail"]
