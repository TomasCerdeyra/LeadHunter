"""Web panel tests.

Tested against in-memory SQLite and a temporary objetivos.json: no network, no
touching Supabase, and no depending on which runs the user did.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.config import RAIZ
from leadhunter.models import (
    Base,
    Contacto,
    ContactoEmail,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
)
from leadhunter.objetivos import Objetivo
from leadhunter.web import crear_app


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    # StaticPool + check_same_thread: TestClient runs the app in another thread,
    # and an in-memory SQLite base is a different base per connection. Without
    # this, the app's thread opens its own empty base and everything fails with
    # "no such table".
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", Sesion)
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="La Plata")])

    # `pg_database_size` does not exist in SQLite; the summary has to tolerate it.
    with TestClient(crear_app()) as c:
        yield c


def _lead(s, **kw) -> Lead:
    base = dict(
        fuente=Fuente.OVERTURE,
        place_id="pid-1",
        nombre="Full Gym",
        rubro="gimnasio",
        ciudad="La Plata",
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.SOLO_REDES,
    )
    lead = Lead(**{**base, **kw})
    s.add(lead)
    return lead


# --- Agent switch --------------------------------------------------------


def test_el_agente_arranca_encendido(cliente):
    """If the switch was never touched, the agent works."""
    assert cliente.get("/api/resumen").json()["agente"]["encendido"] is True


def test_se_puede_apagar_y_prender_el_agente(cliente):
    assert cliente.post("/api/agente", json={"encendido": False}).json()["encendido"] is False
    assert cliente.get("/api/resumen").json()["agente"]["encendido"] is False

    assert cliente.post("/api/agente", json={"encendido": True}).json()["encendido"] is True


@pytest.mark.asyncio
async def test_el_trabajo_no_corre_con_el_agente_apagado(cliente):
    """The switch has to really stop the work, not just the screen.

    This used to be tested against POST /api/ciclo. That endpoint no longer
    exists: the continuous loop does the work, so it is tested against the loop.
    """
    from leadhunter.orquestador import un_paso

    cliente.post("/api/agente", json={"encendido": False})

    paso = await un_paso()

    assert paso.que == "apagado"
    assert not paso.hubo_trabajo


# --- Objectives -----------------------------------------------------------


def test_listar_objetivos(cliente):
    d = cliente.get("/api/objetivos").json()
    assert len(d) == 1
    assert d[0]["ciudad"] == "La Plata"
    assert d[0]["rubros_completos"] == 0


def test_agregar_objetivo(cliente):
    r = cliente.post("/api/objetivos", json={"ciudad": "Berisso"})
    assert r.status_code == 200
    assert {o["ciudad"] for o in cliente.get("/api/objetivos").json()} == {"La Plata", "Berisso"}


def test_no_se_puede_agregar_dos_veces_el_mismo(cliente):
    cliente.post("/api/objetivos", json={"ciudad": "Berisso"})
    r = cliente.post("/api/objetivos", json={"ciudad": "berisso"})
    assert r.status_code == 409


def test_una_ciudad_vacia_se_rechaza(cliente):
    """An objective is a city; without a city there is nothing to sweep."""
    r = cliente.post("/api/objetivos", json={"ciudad": "   "})
    assert r.status_code == 400


def test_pausar_y_reactivar_un_objetivo(cliente):
    cuerpo = {"ciudad": "La Plata", "activo": False}
    assert cliente.patch("/api/objetivos", json=cuerpo).status_code == 200
    assert cliente.get("/api/objetivos").json()[0]["activo"] is False

    cuerpo["activo"] = True
    cliente.patch("/api/objetivos", json=cuerpo)
    assert cliente.get("/api/objetivos").json()[0]["activo"] is True


def test_borrar_un_objetivo(cliente):
    r = cliente.delete("/api/objetivos", params={"ciudad": "La Plata"})
    assert r.status_code == 200
    assert cliente.get("/api/objetivos").json() == []


def test_borrar_algo_que_no_existe_da_404(cliente):
    r = cliente.delete("/api/objetivos", params={"ciudad": "Marte"})
    assert r.status_code == 404


# --- Data the panel shows -------------------------------------------------


def test_el_resumen_trae_el_embudo(cliente):
    with db.sesion() as s:
        _lead(s)
    embudo = cliente.get("/api/resumen").json()["embudo"]
    assert embudo.get("AUDITADO") == 1


def test_el_resumen_ya_no_anuncia_la_proxima_ciudad(cliente):
    """S12: the loop does not pick cities; the summary shows the manual sweep."""
    trabajo = cliente.get("/api/resumen").json()["trabajo"]
    assert "actual" not in trabajo
    assert trabajo["objetivos_totales"] == 1
    assert trabajo["barrido"]["corriendo"] is False


def test_los_leads_traen_el_contacto(cliente):
    with db.sesion() as s:
        lead = _lead(s)
        lead.contacto = Contacto(telefono_e164="+542214774870", es_movil=False)

    d = cliente.get("/api/leads").json()["items"]
    assert d[0]["nombre"] == "Full Gym"
    assert d[0]["telefono"] == "+542214774870"
    assert d[0]["ambiguo"] is True, "el panel tiene que avisar que el número es ambiguo"


def test_los_leads_se_pueden_filtrar_por_estado(cliente):
    with db.sesion() as s:
        _lead(s)
        _lead(s, place_id="pid-2", nombre="Otro", estado=EstadoLead.NUEVO)

    assert cliente.get("/api/leads", params={"estado": "nuevo"}).json()["total"] == 1


def test_no_hay_un_catalogo_fijo_de_ciudades(cliente):
    """Any place can be swept: it is located when it is typed. A built-in list
    of one country's cities only got in the way of everyone else."""
    import importlib.util
    from pathlib import Path

    assert cliente.get("/api/ciudades").status_code == 404
    assert importlib.util.find_spec("leadhunter.ciudades") is None
    assert not (Path(__file__).resolve().parent.parent / "ciudades_coords.json").exists()


def test_las_sugerencias_de_ciudad_son_las_ya_barridas(cliente):
    """The city field suggests what was swept before, to pick it faster."""
    html = cliente.get("/").text
    assert "/api/ciudades" not in html
    assert 'd.ciudades.map(c => `<option value="${esc(c.ciudad)}">`)' in html


def test_el_catalogo_de_rubros_no_toca_la_base(cliente):
    """Configuración shows it, and it has to be visible with the base down.

    It came back after a while with no screen asking for it: it is part of "what
    the agent can do", which is what Configuración answers when what comes from
    the base cannot be shown.
    """
    rubros = cliente.get("/api/rubros").json()
    assert len(rubros) > 10
    assert all(r["clave"] and r["etiqueta"] for r in rubros)


def test_el_panel_se_sirve(cliente):
    r = cliente.get("/")
    assert r.status_code == 200
    assert "LeadHunter" in r.text


# --- Digital gap report ---------------------------------------------------


def test_el_informe_devuelve_los_porcentajes_por_rubro(cliente):
    """The number you knock on the door with: "67 % of the grocery stores in your
    city have no website". It comes from `exportacion.informe_ciudad` and not from
    a query written in the panel, because the denominator is the delicate part."""
    with db.sesion() as s:
        for i, diag in enumerate([Diagnostico.SIN_WEB, Diagnostico.SOLO_REDES, Diagnostico.WEB_OK]):
            _lead(s, place_id=f"a{i}", rubro="almacen", diagnostico=diag)
        # Not audited: left out of the denominator, so it does not dilute the 67 %.
        _lead(s, place_id="a9", rubro="almacen", diagnostico=None)

    d = cliente.get("/api/informe", params={"ciudad": "La Plata", "minimo": 1}).json()

    almacen = next(f for f in d["filas"] if f["rubro"] == "almacen")
    assert almacen["negocios"] == 4
    assert almacen["auditados"] == 3
    assert almacen["sin_web_propia"] == 2
    assert almacen["pct"] == pytest.approx(66.7, abs=0.1)
    assert d["total"]["sin_auditar"] == 1


def test_el_informe_de_una_ciudad_sin_nada_no_rompe(cliente):
    d = cliente.get("/api/informe", params={"ciudad": "Marte"}).json()
    assert d["filas"] == []
    assert d["total"]["negocios"] == 0
    assert d["total"]["pct"] is None, "sin auditados no hay porcentaje, ni siquiera 0"


def test_el_informe_cuenta_todas_las_fuentes(cliente):
    """The opposite of the export: an aggregate is a Produced Work, not a derived
    database, so Overpass and Google do go in here. And they must: the number shown
    to the owner is "how many businesses in your city"."""
    with db.sesion() as s:
        _lead(s, place_id="o1", fuente=Fuente.OVERPASS, diagnostico=Diagnostico.SIN_WEB)
        _lead(s, place_id="g1", fuente=Fuente.GOOGLE, diagnostico=Diagnostico.SIN_WEB)

    d = cliente.get("/api/informe", params={"ciudad": "La Plata", "minimo": 1}).json()

    assert d["total"]["negocios"] == 2
    assert "OpenStreetMap" in d["fuentes"], "la ODbL exige el aviso hasta en un agregado"


# --- Export ----------------------------------------------------------------


def test_el_export_del_panel_sale_por_el_modulo_de_exportacion(cliente, monkeypatch):
    """The license filter (`FUENTES_EXPORTABLES`) and the `COLUMNAS` list live in
    `exportacion.py`. If the panel serialized on its own, the filter would stop
    applying exactly in the file that is handed to a third party."""
    from leadhunter import exportacion

    llamadas = []
    original = exportacion.exportar

    def espia(*a, **kw):
        llamadas.append(kw)
        return original(*a, **kw)

    monkeypatch.setattr(exportacion, "exportar", espia)

    with db.sesion() as s:
        _lead(s, place_id="ov", fuente=Fuente.OVERTURE)

    r = cliente.get("/api/exportar", params={"formato": "json", "ciudad": "La Plata"})

    assert r.status_code == 200
    assert llamadas, "el endpoint tiene que pasar por exportacion.exportar"
    assert llamadas[0]["ciudad"] == "La Plata"


def test_el_export_no_incluye_leads_de_overpass_ni_de_google(cliente):
    """Overpass is ODbL share-alike —repackaging it forces releasing the combined
    base— and Google's ToS forbid building a directory with its content. Neither
    may go out in the file downloaded from the panel."""
    import json

    with db.sesion() as s:
        _lead(s, place_id="ov", nombre="De Overture", fuente=Fuente.OVERTURE)
        _lead(s, place_id="os", nombre="De OpenStreetMap", fuente=Fuente.OVERPASS)
        _lead(s, place_id="go", nombre="De Google", fuente=Fuente.GOOGLE)

    cuerpo = json.loads(cliente.get("/api/exportar", params={"formato": "json"}).content)

    assert [l["nombre"] for l in cuerpo["leads"]] == ["De Overture"]
    assert {l["fuente"] for l in cuerpo["leads"]} == {"overture"}
    assert "Overture" in cuerpo["atribucion"]


def test_el_csv_baja_con_la_atribucion_al_lado(cliente):
    """Overture's licenses require the notice to travel with the data, and a CSV
    cannot hold a text header without breaking parsing: they go in a ZIP."""
    import io
    import zipfile

    with db.sesion() as s:
        _lead(s, place_id="ov", fuente=Fuente.OVERTURE)

    r = cliente.get("/api/exportar", params={"formato": "csv"})

    assert r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(n.split("-")[0] for n in z.namelist()) == ["ATRIBUCION.txt", "leads"]
    csv = z.read([n for n in z.namelist() if n.endswith(".csv")][0]).decode()
    # The columns are an explicit list in `exportacion.py`: no dumping the
    # model. None of the ones left out on purpose may show up.
    assert "vitalidad" not in csv and "contacto_id" not in csv


def test_exportar_sin_resultados_avisa_y_no_baja_un_archivo_vacio(cliente):
    with db.sesion() as s:
        _lead(s, place_id="os", fuente=Fuente.OVERPASS)

    assert cliente.get("/api/exportar").status_code == 404
    assert cliente.get("/api/exportar", params={"formato": "xml"}).status_code == 400
    # A misspelled diagnosis would return zero rows without failing, and that
    # reads as "I have no leads like that" instead of "you misspelled the filter".
    assert cliente.get("/api/exportar", params={"diagnostico": "sin_wev"}).status_code == 400
    assert cliente.get("/api/exportar", params={"diagnostico": "sin_web"}).status_code == 404


# --- Contact data and stalls ----------------------------------------------


def test_el_resumen_cuenta_los_leads_con_email_y_los_que_solo_tienen_email(cliente):
    with db.sesion() as s:
        email = ContactoEmail(email="hola@ejemplo.com", origen="web")
        s.add(email)
        s.flush()
        solo = _lead(s, place_id="e1")
        solo.contacto_email = email
        ambos = _lead(s, place_id="e2")
        ambos.contacto_email = email
        ambos.contacto = Contacto(telefono_e164="+5492211234567", es_movil=True)
        _lead(s, place_id="e3")

    datos = cliente.get("/api/resumen").json()["datos"]

    assert datos == {"con_email": 2, "solo_email": 1}


def test_el_resumen_no_trae_nada_de_mensajeria(cliente):
    d = cliente.get("/api/resumen").json()
    for clave in ("correo", "google", "agenda"):
        assert clave not in d
    assert set(d["cola"]) == {"por_auditar"}


def test_el_panel_muestra_las_etapas_estancadas(cliente, monkeypatch):
    """If a stage has been failing for a while, the panel must be able to say so:
    nobody reads the log on its own."""
    from leadhunter.orquestador import RachaDeFallos
    from leadhunter.web import app as modulo_web

    racha = RachaDeFallos(tope=2)
    racha.fallo("prospeccion", "Overture no contesta")
    racha.fallo("prospeccion", "Overture no contesta")
    monkeypatch.setattr(modulo_web, "RACHA", racha)

    estancado = cliente.get("/api/resumen").json()["estancado"]

    assert estancado == [{"etapa": "prospeccion", "fallos": 2, "motivo": "Overture no contesta"}]


def test_sin_servicio_corriendo_no_hay_estancamiento_que_mostrar(cliente):
    """The panel can run alone (`leadhunter panel`): there is no loop there, so
    no streak either, and that is not a failure."""
    assert cliente.get("/api/resumen").json()["estancado"] == []


# --- The panel points at nothing that no longer exists ---------------------


def test_el_panel_no_quedo_apuntando_a_nada_que_se_saco(cliente):
    """Removing a card from the HTML and leaving the JS that drew it breaks nothing
    loudly: the screen is left half drawn and there is no visible error."""
    import re

    html = cliente.get("/").text

    # `/api/rubros` came back: Configuración shows it, and it is one of the few
    # things still visible with the base down.
    for muerto in (
        "/api/salud",
        "d.diagnosticos",
        "#sugerencias",
    ):
        assert muerto not in html, f"el panel todavía usa {muerto}, que se sacó"

    # Only literal selectors: `$('#cfg_' + campo)` is built at runtime and
    # cannot be checked by reading the text.
    ids = set(re.findall(r'id="([A-Za-z_]+)"', html))
    for buscado in set(re.findall(r"\$\('#([A-Za-z_]+)'\)", html)):
        assert buscado in ids, f"el JS busca #{buscado} y no existe en el marcado"


def test_el_panel_marca_los_web_vieja_como_remodelacion(cliente):
    """WEB_VIEJA can be filtered, and it is marked as the remodeling segment:
    without the mark it reads as just another lead for today's product."""
    html = cliente.get("/").text

    assert 'value="WEB_VIEJA"' in html, "tiene que poder filtrarse"
    assert 'value="WEB_VIEJA" data-i18n="leads.filters.oldWebsite"' in html
    assert "Web vieja (remodelación)" in cliente.get("/static/locales/es.json").text


def test_cada_pagina_de_la_navegacion_tiene_su_seccion(cliente):
    """The menu is built in JS from `PAGINAS`; the sections are in the markup.

    If a page is added to the menu but not its section, the link shows nothing and
    there is no visible error: the screen stays blank, which is exactly the way of
    failing this panel is no longer allowed.
    """
    import re

    html = cliente.get("/").text
    paginas = re.search(r"const PAGINAS = \{(.*?)\r?\n\};", html, re.S).group(1)
    claves = re.findall(r"^  (\w+): \{", paginas, re.M)

    assert claves == ["prospectos", "mapa", "barrido", "analisis"]
    for clave in claves:
        assert f'id="pg-{clave}"' in html, f"la página {clave} no tiene sección"


def test_el_cartel_de_base_caida_es_uno_solo(cliente):
    """One at the very top, not one per card: eight red notices saying the same
    thing are the other way of saying nothing."""
    html = cliente.get("/").text
    assert html.count('id="cartelBase"') == 1


# --- New panel: mobiles and rubros in Spanish -------------------------------


def test_los_leads_se_pueden_filtrar_por_celular(cliente):
    with db.sesion() as s:
        _lead(s).contacto = Contacto(telefono_e164="+5493329568123", es_movil=True)
        _lead(s, place_id="pid-2", nombre="Fijo").contacto = Contacto(
            telefono_e164="+543329438123", es_movil=False
        )
        _lead(s, place_id="pid-3", nombre="Sin teléfono")

    d = cliente.get("/api/leads", params={"contacto": "celular"}).json()
    assert d["total"] == 1
    assert d["items"][0]["nombre"] == "Full Gym"


def test_los_leads_traen_el_rubro_en_castellano(cliente):
    with db.sesion() as s:
        _lead(s, rubro="locksmith")
        _lead(s, place_id="pid-2", rubro="gimnasio")

    etiquetas = {i["rubro"]: i["rubro_etiqueta"] for i in cliente.get("/api/leads").json()["items"]}
    assert etiquetas == {"locksmith": "Cerrajería", "gimnasio": "Gimnasios"}


def test_las_facetas_traducen_los_tipos_de_google(cliente):
    with db.sesion() as s:
        _lead(s, rubro="auto_parts_store")
        _lead(s, place_id="pid-2", rubro="tipo_que_nadie_tradujo")

    rubros = {r["valor"]: r["etiqueta"] for r in cliente.get("/api/facetas").json()["rubros"]}
    assert rubros["auto_parts_store"] == "Repuestos de autos"
    assert rubros["tipo_que_nadie_tradujo"] == "tipo que nadie tradujo"


def test_el_informe_trae_el_rubro_en_castellano(cliente):
    with db.sesion() as s:
        _lead(s, rubro="brewpub", diagnostico=Diagnostico.SIN_WEB)

    filas = cliente.get("/api/informe", params={"ciudad": "La Plata", "minimo": 1}).json()["filas"]
    assert filas[0]["etiqueta"] == "Cervecería"


def test_el_estado_del_programa_esta_en_analisis(cliente):
    html = cliente.get("/").text
    analisis = html[
        html.index('id="pg-analisis"') : html.index("</section>", html.index('id="pg-analisis"'))
    ]
    assert 'id="mEstado"' in analisis
    assert 'id="mRevision"' in analisis
    assert "const ACCIONES_DEL_PANEL = ['rediagnosticar-web-vieja'];" in html


def test_con_una_base_local_no_se_muestra_el_limite_de_supabase(cliente):
    """The 500 MB are Supabase's free plan; a local file has no such limit."""
    base = cliente.get("/api/resumen").json()["base"]
    assert base["limite_mb"] is None


def test_el_campo_de_ciudad_dice_como_ver_las_opciones():
    """The places are searched on Enter or on leaving the field, never while
    typing (Nominatim forbids autocomplete): the field says so."""
    html = (RAIZ / "leadhunter" / "web" / "panel.html").read_text(encoding="utf-8")
    es = (RAIZ / "leadhunter" / "web" / "static" / "locales" / "es.json").read_text(
        encoding="utf-8"
    )
    assert "t('sweep.places.pressEnter')" in html
    assert "Apretá Enter para ver las opciones" in es
    assert "e.key === 'Enter'" in html


def test_el_panel_arranca_oscuro_y_el_claro_se_elige_con_un_boton():
    """Dark is the panel's look whatever the system prefers; light is opt-in
    from the header button and remembered in the browser."""
    html = (RAIZ / "leadhunter" / "web" / "panel.html").read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in html
    assert ':root[data-tema="claro"]' in html
    assert 'id="botonTema"' in html
    assert "localStorage.getItem('tema')" in html
