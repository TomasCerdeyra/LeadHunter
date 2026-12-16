"""Tests of the panel's map: the leads with coordinates and the swept zone.

Same setup as test_panel.py: in-memory SQLite and a temporary objetivos.json.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.models import Base, Contacto, Diagnostico, EstadoLead, Fuente, Lead
from leadhunter.objetivos import Objetivo
from leadhunter.web import app as app_mod
from leadhunter.web import crear_app

CAJA = [-33.71, -59.69, -33.66, -59.64]
PENDIENTE = [-33.71, -59.69, -33.70, -59.68]


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", Sesion)
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar(
        [
            Objetivo(
                ciudad="San Pedro",
                caja=CAJA,
                ultimo_modo="zona",
                zona_pendiente=[PENDIENTE],
            ),
            Objetivo(ciudad="Baradero"),
            # Swept by zone before places were saved: no box, pending cells.
            Objetivo(ciudad="Ramallo", ultimo_modo="zona", zona_pendiente=[PENDIENTE]),
        ]
    )
    with TestClient(crear_app()) as c:
        yield c


def _lead(s, **kw) -> Lead:
    base = dict(
        fuente=Fuente.GOOGLE,
        place_id="pid-1",
        nombre="Full Gym",
        rubro="gimnasio",
        ciudad="San Pedro",
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.SOLO_REDES,
        lat=-33.68,
        lon=-59.66,
    )
    lead = Lead(**{**base, **kw})
    s.add(lead)
    return lead


def test_el_mapa_trae_solo_los_leads_con_coordenadas(cliente):
    with db.sesion() as s:
        _lead(s)
        _lead(s, place_id="pid-2", nombre="Sin ubicación", lat=None, lon=None)

    d = cliente.get("/api/mapa").json()

    assert d["total"] == 1
    assert d["recortado"] is False
    [l] = d["leads"]
    assert l["nombre"] == "Full Gym"
    assert (l["lat"], l["lon"]) == (-33.68, -59.66)
    assert l["rubro_etiqueta"]
    assert "id" in l and "puntaje" in l and l["diagnostico"] == "SOLO_REDES"


def test_el_mapa_usa_los_filtros_del_explorador(cliente):
    with db.sesion() as s:
        _lead(s)
        _lead(s, place_id="pid-2", nombre="Otro", ciudad="Baradero")
        _lead(s, place_id="pid-3", nombre="Nuevo", estado=EstadoLead.NUEVO)

    d = cliente.get("/api/mapa", params={"ciudad": "San Pedro", "estado": "AUDITADO"}).json()

    assert [l["nombre"] for l in d["leads"]] == ["Full Gym"]


def test_el_mapa_avisa_cuando_recorta(cliente, monkeypatch):
    monkeypatch.setattr(app_mod, "TOPE_MAPA", 1)
    with db.sesion() as s:
        _lead(s)
        _lead(s, place_id="pid-2", nombre="Otro")

    d = cliente.get("/api/mapa").json()

    assert len(d["leads"]) == 1
    assert d["total"] == 2
    assert d["recortado"] is True


def test_el_mapa_trae_la_zona_y_las_celdas_que_faltan(cliente):
    d = cliente.get("/api/mapa", params={"ciudad": "San Pedro"}).json()

    assert d["zonas"] == [
        {"ciudad": "San Pedro", "caja": CAJA, "modo": "zona", "pendientes": [PENDIENTE]}
    ]


def test_sin_ciudad_el_mapa_trae_todas_las_zonas_conocidas(cliente):
    """A city never located and never swept by zone has nothing to draw."""
    d = cliente.get("/api/mapa").json()

    assert [z["ciudad"] for z in d["zonas"]] == ["San Pedro", "Ramallo"]


def test_una_zona_sin_caja_igual_muestra_lo_que_falta(cliente):
    d = cliente.get("/api/mapa", params={"ciudad": "Ramallo"}).json()

    assert d["zonas"] == [
        {"ciudad": "Ramallo", "caja": None, "modo": "zona", "pendientes": [PENDIENTE]}
    ]


def test_los_leads_del_explorador_traen_sus_coordenadas(cliente):
    with db.sesion() as s:
        _lead(s)

    [l] = cliente.get("/api/leads").json()["items"]

    assert (l["lat"], l["lon"]) == (-33.68, -59.66)


def test_cada_punto_del_mapa_trae_lo_mismo_que_la_lista(cliente):
    """S7: the marker's card shows the phone, WhatsApp and the profiles."""
    with db.sesion() as s:
        lead = _lead(
            s,
            direccion="Mitre 123",
            detalle_diagnostico={"redes": {"instagram": "https://instagram.com/fullgym"}},
        )
        lead.contacto = Contacto(telefono_e164="+5493329123456", es_movil=True)

    [punto] = cliente.get("/api/mapa").json()["leads"]
    [fila] = cliente.get("/api/leads").json()["items"]

    # The list adds what only its card shows (marks, Google data); every
    # field the map does send must say the same as the list.
    assert punto == {clave: fila[clave] for clave in punto}
    assert punto["telefono"] == "+5493329123456"
    assert punto["whatsapp"] == "https://wa.me/5493329123456"
    assert punto["red_instagram"]["usuario"] == "fullgym"
    assert punto["direccion"] == "Mitre 123"


def test_el_mapa_es_una_seccion_aparte_y_prospectos_ya_no_lo_tiene(cliente):
    """S5: its own page in the navigation; Prospectos keeps only the list."""
    import re

    html = cliente.get("/").text
    prospectos = re.search(
        r'<section class="pagina" id="pg-prospectos">(.*?)</section>', html, re.S
    )
    mapa = re.search(r'<section class="pagina" id="pg-mapa">(.*?)</section>', html, re.S)

    assert mapa and 'id="mapaGrande"' in mapa.group(1)
    assert 'id="mCiudad"' in mapa.group(1) and 'id="mLista"' in mapa.group(1)
    assert "mapa" not in prospectos.group(1).lower()


def test_el_mapa_explica_que_significan_el_recuadro_y_los_cuadros_grises(cliente):
    """S10: a small legend says what the zone outline and the grey cells mean."""
    import re

    html = cliente.get("/").text
    mapa = re.search(r'<section class="pagina" id="pg-mapa">(.*?)</section>', html, re.S)

    assert 'id="mZona"' in mapa.group(1)
    assert "faltan barrer" in html and "barrida entera" in html
    # S11.8: the parts are "zonas"; the outline is the city's limit.
    assert "Límite de la ciudad" in html and "Zona de la ciudad" not in html
    assert "partes que faltan" not in html and "celdas miradas" not in html
    # S11.6: the dot colours are explained.
    assert "80 o más" in html and "60 a 79" in html and "menos de 60" in html


def test_cada_numero_dice_que_cuenta_y_la_ciudad_sin_terminar_lo_dice(cliente):
    """S11.7 and S11.8."""
    html = cliente.get("/").text

    assert "prospectos en el mapa" in html
    assert "Faltan zonas por terminar" in html and "'en curso'" not in html


def test_ver_en_el_mapa_solo_en_prospectos(cliente):
    """S11.3: the map only shows prospects, so only they get the link."""
    html = cliente.get("/").text

    assert "l.lat != null && l.estado === 'AUDITADO'" in html


def test_la_primera_ventana_dice_por_donde_empezar_y_lleva_a_barrer(cliente):
    """S11.9."""
    html = cliente.get("/").text

    assert "Para empezar" in html and "Entendido" in html
    assert "location.hash = 'barrido'" in html


def test_cada_punto_dice_de_que_fuente_salio(cliente):
    """S1: the panel must know which dots are Google's to keep them off OSM."""
    with db.sesion() as s:
        _lead(s)
        _lead(s, fuente=Fuente.OVERTURE, place_id="ov-1", nombre="Otro")

    puntos = cliente.get("/api/mapa?ciudad=San Pedro").json()["leads"]

    assert sorted(p["fuente"] for p in puntos) == ["google", "overture"]


def test_el_mapa_de_prospectos_es_de_google_y_pide_permiso_antes(cliente):
    """S1, S3, S5: the Google map is reserved on the server before it is created,
    the script is loaded only from the Mapa page, and it is created once."""
    html = cliente.get("/").text

    assert '<script src="https://maps.googleapis.com' not in html
    assert "maps.googleapis.com/maps/api/js" in html
    assert "api('/api/mapa/carga'" in html
    assert "new Map($('#mapaGrande')" in html
    assert "creandoVista ??= crearVista()" in html
    # The sweep map stays on OpenStreetMap.
    assert "nuevoMapa('mapaBarrido')" in html


def test_sin_mapa_de_google_no_hay_otro_mapa_sino_un_cartel(cliente):
    """S3 (L11): no OpenStreetMap fallback on the Mapa page; a notice instead."""
    import re

    html = cliente.get("/").text
    mapa = re.search(r'<section class="pagina" id="pg-mapa">(.*?)</section>', html, re.S)

    assert 'id="mSinMapa"' in mapa.group(1)
    assert "vistaOsm" not in html and "l.fuente !== 'google'" not in html
    assert "nuevoMapa('mapaGrande')" not in html
    assert "gm_authFailure" in html


def test_el_cartel_del_tope_del_mes_dice_que_cobra_google_y_no_leadhunter(cliente):
    """S3 (L11), verbatim intent: free loads used up; to keep seeing the map,
    Google's API charges; the charge is Google's, not ours."""
    html = cliente.get("/").text

    assert "Se terminaron las cargas gratuitas del mapa" in html
    assert "la API de Google te cobra" in html
    assert "No es LeadHunter el que cobra" in html
    assert "Se terminaron las cargas del mapa de hoy" in html
    assert "abrirConfig()" in html


def test_la_ficha_de_un_negocio_de_google_dice_google_maps(cliente):
    """S3: Places data shown without a Google map carries Google's attribution."""
    html = cliente.get("/").text

    assert "l.fuente === 'google'" in html and "['Datos de', 'Google Maps']" in html


def test_si_falla_la_primera_vez_el_mapa_se_puede_reintentar(cliente):
    """A failed first attempt (database down) is not kept: "Reintentar" or coming
    back to the page asks again instead of repeating the old error."""
    html = cliente.get("/").text

    assert "crearVista().catch(e => { creandoVista = null; throw e; })" in html


def test_el_mapa_no_trae_la_respuesta_cruda_de_google(cliente):
    """L13: a city's raw Google replies weigh megabytes and the map never shows
    them; loading them made each city take more than a second."""
    from sqlalchemy import event

    with db.sesion() as s:
        _lead(s, datos_google={"crudo": "x" * 1000}, horarios={"lunes": "9-18"})
    sentencias = []

    def anotar(conn, cursor, sql, params, context, executemany):
        sentencias.append(sql)

    event.listen(db._engine, "before_cursor_execute", anotar)
    try:
        d = cliente.get("/api/mapa", params={"ciudad": "San Pedro"}).json()
    finally:
        event.remove(db._engine, "before_cursor_execute", anotar)

    assert [p["nombre"] for p in d["leads"]] == ["Full Gym"]
    leads = [q for q in sentencias if "FROM leads" in q]
    assert leads and not any("datos_google" in q or "horarios" in q for q in leads)


def test_los_puntos_del_mapa_no_escuchan_cada_uno_su_click(cliente):
    """L13: removing 1,379 pins that each listen for clicks took seconds when
    changing city; one listener on the map finds the pin under the pointer."""
    html = cliente.get("/").text

    assert "p.addListener('click'" not in html
    assert "clickable: false" in html
    assert "m.addListener('click', alTocar)" in html


def test_el_aviso_de_la_clave_de_places_solo_sale_si_google_la_rechaza(cliente):
    """L13: the "same key as Places" warning means nothing while the map works;
    it belongs to the notice shown when Google refuses the key."""
    import re

    html = cliente.get("/").text
    mapa = re.search(r'<section class="pagina" id="pg-mapa">(.*?)</section>', html, re.S)

    assert 'id="mAviso"' not in mapa.group(1)
    assert "avisoClave" in html and "claveRechazada && avisoClave" in html


def test_los_puntos_se_dibujan_en_un_solo_lienzo(cliente):
    """1,379 Google markers made each zoom stall for seconds; the dots are
    drawn on one canvas over the map instead."""
    html = cliente.get("/").text

    assert "new Marker(" not in html
    assert "getPanes().overlayLayer.append(lienzo)" in html


def test_la_ficha_no_muestra_barras_de_scroll_vacias(cliente):
    """Google gives the card body overflow: scroll; with always-visible
    scrollbars (macOS with a mouse) empty bars showed around a card that fits."""
    html = cliente.get("/").text

    assert ".mapa .gm-style .gm-style-iw-d { overflow: auto !important; }" in html


def test_arriba_del_mapa_una_barrita_dice_cuantas_cargas_se_usaron(cliente):
    """L18: a small bar above the map with the loads used and the total."""
    import re

    html = cliente.get("/").text
    mapa = re.search(r'<section class="pagina" id="pg-mapa">(.*?)</section>', html, re.S).group(1)

    assert mapa.index('id="mUso"') < mapa.index('id="mapaGrande"')
    assert "Cargas del mapa este mes" in html
    assert "pintarUsoMapa(r.uso)" in html
    assert "if (cual === 'mapa') pintarUsoMapa(t.uso)" in html
