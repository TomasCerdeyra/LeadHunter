"""The dataset exporter: what may leave the base and what may not.

The most important test in this file is the first one, and it does not measure
a feature but a legal restriction. The base mixes three sources with three
mutually incompatible licenses:

- Overture is permissive (CDLA-Permissive 2.0 / Apache 2.0 / CC0) and can be
  sold with attribution. It is the product.
- Overpass is OpenStreetMap under ODbL, which is share-alike: a repackaged base
  that contains its rows is a "Derivative Database" and forces publishing the
  whole combined base. In other words, giving the product away.
- Google's ToS explicitly forbid using its content for "a listings or
  directory service".

A bug here does not break a screen: it sends a client a file that cannot be
recalled. That is why the source filter is tested from both paths —the query
and the serialization— and why the columns are tested to be picked by hand, so
that adding a new column to the model does not leak it into the product.
"""

import csv
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from leadhunter import db
from leadhunter.exportacion import (
    COLUMNAS,
    FUENTES_EXPORTABLES,
    aviso_legal_pendiente,
    exportar,
    exportar_informe,
    filas_exportables,
    informe_ciudad,
    marcar_aviso_legal_visto,
    obtener_filas,
)
from leadhunter.models import (
    Base,
    Contacto,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    Vitalidad,
)


@pytest.fixture
def sesion_local(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    return engine


def _lead(**kw) -> Lead:
    """An Overture lead with sensible values; override whatever matters."""
    base = dict(
        fuente=Fuente.OVERTURE,
        place_id="pid",
        nombre="Almacén Don Pepe",
        direccion="Sarmiento 1234",
        telefono_original="03329 15-412345",
        sitio_web=None,
        rubro="almacen",
        ciudad="Baradero, Buenos Aires",
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.SIN_WEB,
        puntaje_ficha=70,
        lat=-33.81,
        lon=-59.51,
    )
    return Lead(**{**base, **kw})


def _sembrar(*leads) -> None:
    with db.sesion() as s:
        s.add_all(leads)


# --------------------------------------------------------------------------
# The license rule
# --------------------------------------------------------------------------


def test_un_lead_de_overpass_no_aparece_en_el_export(sesion_local):
    """ODbL is share-alike: a single OSM row contaminates the whole base."""
    _sembrar(
        _lead(place_id="ov", nombre="El de Overture"),
        _lead(place_id="op", nombre="El de Overpass", fuente=Fuente.OVERPASS),
    )

    nombres = [f["nombre"] for f in obtener_filas()]

    assert nombres == ["El de Overture"]


def test_un_lead_de_google_no_aparece_en_el_export(sesion_local):
    """Google's ToS forbid building a directory with its content."""
    _sembrar(
        _lead(place_id="ov", nombre="El de Overture"),
        _lead(place_id="g", nombre="El de Google", fuente=Fuente.GOOGLE),
    )

    nombres = [f["nombre"] for f in obtener_filas()]

    assert nombres == ["El de Overture"]


def test_la_serializacion_tambien_filtra_aunque_le_pasen_el_lead_a_mano(sesion_local):
    """The second lock.

    The query filter can get lost by copying and editing a SELECT. This one
    protects any new path —a panel endpoint, a one-off script— that wants to
    serialize leads without going through `obtener_filas`.
    """
    filas = filas_exportables(
        [
            _lead(place_id="a", nombre="Overture", fuente=Fuente.OVERTURE),
            _lead(place_id="b", nombre="Overpass", fuente=Fuente.OVERPASS),
            _lead(place_id="c", nombre="Google", fuente=Fuente.GOOGLE),
            _lead(place_id="d", nombre="Manual", fuente=Fuente.MANUAL),
        ]
    )

    assert [f["nombre"] for f in filas] == ["Overture"]


def test_la_unica_fuente_exportable_es_overture():
    """Pins the constant: adding a source here is a legal call, not a technical one."""
    assert FUENTES_EXPORTABLES == frozenset({Fuente.OVERTURE})


# --------------------------------------------------------------------------
# The columns
# --------------------------------------------------------------------------

# Everything that must not leave, even if the lead has it loaded. `vitalidad`
# mixes in Google values (ToS); the rest is the pipeline's internal state.
COLUMNAS_PROHIBIDAS = (
    "vitalidad",
    "contacto_id",
    "contacto_email_id",
    "estado",
    "detalle_diagnostico",
)


@pytest.fixture
def lead_con_todo_cargado(sesion_local):
    """A lead with ALL the sensitive fields filled. None of this may leave."""
    with db.sesion() as s:
        contacto = Contacto(telefono_e164="+5493329412345", es_movil=True, origen="overture")
        s.add(contacto)
        s.flush()
        s.add(
            _lead(
                place_id="completo",
                contacto_id=contacto.id,
                vitalidad=Vitalidad.GOOGLE_ABIERTO,
                es_cadena=True,
                estado=EstadoLead.AUDITADO,
                detalle_diagnostico={"tiene_web": False},
            )
        )
    return None


def test_las_columnas_internas_y_de_google_no_salen(lead_con_todo_cargado):
    filas = obtener_filas()

    assert len(filas) == 1
    for prohibida in COLUMNAS_PROHIBIDAS:
        assert prohibida not in filas[0], f"{prohibida} se filtró al export"


def test_el_csv_escribe_exactamente_las_columnas_declaradas(lead_con_todo_cargado, tmp_path):
    """The CSV header is `COLUMNAS` and nothing else.

    Without this, adding a column to the model and using an automatic dump would
    publish it without anyone deciding to.
    """
    exportar(tmp_path / "leads.csv", formato="csv")

    with (tmp_path / "leads.csv").open(encoding="utf-8") as f:
        filas = list(csv.DictReader(f))

    assert tuple(filas[0]) == COLUMNAS
    for prohibida in COLUMNAS_PROHIBIDAS:
        assert prohibida not in filas[0]


def test_el_telefono_sale_normalizado_cuando_lo_hay(lead_con_todo_cargado):
    """E.164 is our own work and it is the format that can be dialed as is."""
    assert obtener_filas()[0]["telefono"] == "+5493329412345"


def test_sin_contacto_normalizado_sale_el_crudo_del_proveedor(sesion_local):
    _sembrar(_lead(place_id="a"))

    assert obtener_filas()[0]["telefono"] == "03329 15-412345"


# --------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------


@pytest.fixture
def catalogo(sesion_local):
    _sembrar(
        _lead(place_id="a", nombre="Almacén", rubro="almacen", puntaje_ficha=80),
        _lead(
            place_id="b",
            nombre="Carnicería",
            rubro="carniceria",
            diagnostico=Diagnostico.SOLO_REDES,
            puntaje_ficha=40,
        ),
        _lead(
            place_id="c",
            nombre="Gimnasio",
            rubro="gimnasio",
            ciudad="La Plata, Buenos Aires",
            diagnostico=Diagnostico.WEB_VIEJA,
            puntaje_ficha=90,
        ),
    )


def test_el_filtro_por_rubro_recorta(catalogo):
    assert [f["nombre"] for f in obtener_filas(rubro="carniceria")] == ["Carnicería"]


def test_el_filtro_por_ciudad_acepta_el_principio_del_nombre(catalogo):
    """Cities are stored as "Baradero, Buenos Aires" and nobody types them whole."""
    nombres = sorted(f["nombre"] for f in obtener_filas(ciudad="Baradero"))

    assert nombres == ["Almacén", "Carnicería"]


def test_el_filtro_por_diagnostico_recorta(catalogo):
    filas = obtener_filas(diagnostico=Diagnostico.WEB_VIEJA)

    assert [f["nombre"] for f in filas] == ["Gimnasio"]


def test_el_puntaje_minimo_deja_afuera_las_fichas_flojas(catalogo):
    nombres = sorted(f["nombre"] for f in obtener_filas(puntaje_minimo=80))

    assert nombres == ["Almacén", "Gimnasio"]


def test_los_filtros_se_combinan(catalogo):
    filas = obtener_filas(ciudad="Baradero", diagnostico=Diagnostico.SOLO_REDES)

    assert [f["nombre"] for f in filas] == ["Carnicería"]


# --------------------------------------------------------------------------
# Attribution
# --------------------------------------------------------------------------


def test_el_csv_deja_la_atribucion_de_overture_al_lado(catalogo, tmp_path):
    """CDLA-Permissive 2.0 and Apache 2.0 ask to keep the notice and pass it on."""
    resultado = exportar(tmp_path / "leads.csv", formato="csv")

    texto = resultado.archivo_atribucion.read_text(encoding="utf-8")
    assert resultado.archivo_atribucion.name == "ATRIBUCION.txt"
    assert "Overture Maps Foundation" in texto
    assert "CDLA-Permissive 2.0" in texto
    assert "Apache License 2.0" in texto
    assert "CC0" in texto


def test_el_json_lleva_la_atribucion_adentro(catalogo, tmp_path):
    """In JSON it goes in the header so it cannot be separated from the file."""
    exportar(tmp_path / "leads.json", formato="json")

    cuerpo = json.loads((tmp_path / "leads.json").read_text(encoding="utf-8"))

    assert "Overture Maps Foundation" in cuerpo["atribucion"]
    assert cuerpo["cantidad"] == len(cuerpo["leads"]) == 3


def test_la_atribucion_avisa_que_no_hay_datos_de_osm_ni_de_google(catalogo, tmp_path):
    resultado = exportar(tmp_path / "leads.csv")

    texto = resultado.archivo_atribucion.read_text(encoding="utf-8")
    assert "no contiene datos de OpenStreetMap ni de Google" in texto


# --------------------------------------------------------------------------
# Legal notice
# --------------------------------------------------------------------------


def test_el_aviso_legal_se_muestra_una_sola_vez(sesion_local):
    """Repeating it on every run ends with nobody reading it."""
    assert aviso_legal_pendiente() is True

    marcar_aviso_legal_visto()

    assert aviso_legal_pendiente() is False


# --------------------------------------------------------------------------
# Digital gap report
# --------------------------------------------------------------------------


@pytest.fixture
def ciudad_relevada(sesion_local):
    """Four grocery stores and two gyms, with known diagnoses.

    Audited grocery stores: 4 (2 SIN_WEB, 1 SOLO_REDES, 1 WEB_OK) -> 75 % without
    their own website. Gyms: 1 WEB_VIEJA and 1 not audited -> 0 % over 1 audited.
    """
    _sembrar(
        _lead(place_id="a1", rubro="almacen", diagnostico=Diagnostico.SIN_WEB),
        _lead(place_id="a2", rubro="almacen", diagnostico=Diagnostico.SIN_WEB),
        _lead(place_id="a3", rubro="almacen", diagnostico=Diagnostico.SOLO_REDES),
        _lead(place_id="a4", rubro="almacen", diagnostico=Diagnostico.WEB_OK),
        _lead(place_id="g1", rubro="gimnasio", diagnostico=Diagnostico.WEB_VIEJA),
        _lead(place_id="g2", rubro="gimnasio", diagnostico=None),
    )


def test_el_informe_agrega_los_porcentajes_por_rubro(ciudad_relevada):
    inf = informe_ciudad("Baradero", minimo=1)
    por_rubro = {f.rubro: f for f in inf.filas}

    almacen = por_rubro["almacen"]
    assert almacen.negocios == 4
    assert almacen.auditados == 4
    assert almacen.sin_web == 2
    assert almacen.solo_redes == 1
    assert almacen.web_ok == 1
    assert almacen.sin_web_propia == 3
    assert almacen.pct_sin_web_propia == pytest.approx(75.0)
    assert almacen.pct_solo_redes == pytest.approx(25.0)

    gimnasio = por_rubro["gimnasio"]
    assert gimnasio.web_vieja == 1
    assert gimnasio.pct_web_vieja == pytest.approx(100.0)


def test_los_sin_auditar_no_entran_en_el_denominador(ciudad_relevada):
    """ "Unknown" is not "has a website": diluting it makes the number indefensible."""
    gimnasio = next(f for f in informe_ciudad("Baradero", minimo=1).filas if f.rubro == "gimnasio")

    assert gimnasio.negocios == 2
    assert gimnasio.sin_auditar == 1
    assert gimnasio.auditados == 1


def test_el_total_del_informe_suma_todos_los_rubros(ciudad_relevada):
    """The total is computed over every rubro, not only the ones shown."""
    inf = informe_ciudad("Baradero", minimo=3)

    assert [f.rubro for f in inf.filas] == ["almacen"]  # gimnasio does not reach the minimum
    assert inf.total.negocios == 6
    assert inf.total.auditados == 5
    assert inf.total.sin_web_propia == 3
    assert inf.total.pct_sin_web_propia == pytest.approx(60.0)


def test_sin_nada_auditado_el_porcentaje_es_none_y_no_cero(sesion_local):
    _sembrar(_lead(place_id="x", diagnostico=None))

    fila = informe_ciudad("Baradero", minimo=1).filas[0]

    assert fila.auditados == 0
    assert fila.pct_sin_web_propia is None


def test_el_informe_cuenta_todas_las_fuentes_y_nombra_a_osm(sesion_local):
    """An aggregate is a "Produced Work", not a "Derivative Database".

    ODbL does not trigger share-alike on a count, but it does require the source
    notice. That is why the report may count Overpass rows —filtering them out
    would answer a different question than the one the report promises— as long
    as it names them.
    """
    _sembrar(
        _lead(place_id="a", diagnostico=Diagnostico.SIN_WEB),
        _lead(place_id="b", fuente=Fuente.OVERPASS, diagnostico=Diagnostico.SIN_WEB),
    )

    inf = informe_ciudad("Baradero", minimo=1)

    assert inf.total.negocios == 2
    assert "OpenStreetMap" in inf.nota_de_fuentes
    assert "ODbL" in inf.nota_de_fuentes


def test_sin_filas_de_osm_el_informe_no_lo_nombra(ciudad_relevada):
    nota = informe_ciudad("Baradero", minimo=1).nota_de_fuentes

    assert "Overture" in nota
    assert "OpenStreetMap" not in nota


def test_el_informe_se_puede_exportar_a_csv(ciudad_relevada, tmp_path):
    archivo = exportar_informe(informe_ciudad("Baradero", minimo=1), tmp_path / "informe.csv")

    filas = list(csv.DictReader(archivo.open(encoding="utf-8")))
    almacen = next(f for f in filas if f["rubro"] == "almacen")

    assert almacen["pct_sin_web_propia"] == "75.0"
    assert filas[-1]["rubro"] == "TODOS"


def test_el_informe_en_json_lleva_la_nota_de_fuentes(ciudad_relevada, tmp_path):
    exportar_informe(informe_ciudad("Baradero", minimo=1), tmp_path / "informe.json", "json")

    cuerpo = json.loads((tmp_path / "informe.json").read_text(encoding="utf-8"))

    assert "Overture" in cuerpo["fuentes"]
    assert cuerpo["rubros"][-1]["rubro"] == "TODOS"
