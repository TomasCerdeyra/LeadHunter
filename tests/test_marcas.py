"""Lead marks (contacted / discarded + note) and the Google data in the card.

The panel stops showing the same leads every day: the owner marks what they
already did with each one, and the default list hides those. The card also
shows the Google data the sweep already paid for (rating, hours, summary).
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.config import get_config
from leadhunter.models import Base, Diagnostico, EstadoLead, Fuente, Lead
from leadhunter.objetivos import Objetivo
from leadhunter.web import crear_app


@pytest.fixture
def cliente(tmp_path, monkeypatch):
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


def _lead(place_id: str, **kw) -> Lead:
    base = dict(
        fuente=Fuente.GOOGLE,
        place_id=place_id,
        nombre=f"Negocio {place_id}",
        rubro="almacen",
        ciudad="Baradero, Buenos Aires",
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.SIN_WEB,
        prioridad=1,
    )
    return Lead(**{**base, **kw})


def _sembrar(*leads: Lead) -> list[int]:
    with db.sesion() as s:
        s.add_all(leads)
        s.flush()
        return [l.id for l in leads]


def _ids(cliente, **params) -> set[int]:
    return {l["id"] for l in cliente.get("/api/leads", params=params).json()["items"]}


# ------------------------------------------------------------------ marks


def test_marcar_contactado_lo_guarda_con_la_fecha(cliente):
    (lid,) = _sembrar(_lead("a"))

    r = cliente.patch(f"/api/leads/{lid}", json={"marca": "CONTACTADO"})

    assert r.status_code == 200
    assert r.json()["marca"] == "CONTACTADO"
    assert r.json()["marcado_en"]
    with db.sesion() as s:
        lead = s.get(Lead, lid)
        assert lead.marca == "CONTACTADO"
        assert lead.marcado_en is not None


def test_la_marca_se_ve_en_la_lista(cliente):
    (lid,) = _sembrar(_lead("a"))
    cliente.patch(f"/api/leads/{lid}", json={"marca": "DESCARTADO", "nota": "cerró"})

    (fila,) = cliente.get("/api/leads").json()["items"]

    assert fila["marca"] == "DESCARTADO"
    assert fila["nota"] == "cerró"


def test_marca_nula_la_saca(cliente):
    (lid,) = _sembrar(_lead("a"))
    cliente.patch(f"/api/leads/{lid}", json={"marca": "CONTACTADO"})

    r = cliente.patch(f"/api/leads/{lid}", json={"marca": None})

    assert r.json()["marca"] is None
    assert r.json()["marcado_en"] is None
    with db.sesion() as s:
        assert s.get(Lead, lid).marca is None


def test_la_nota_sola_no_toca_la_marca(cliente):
    (lid,) = _sembrar(_lead("a"))
    cliente.patch(f"/api/leads/{lid}", json={"marca": "CONTACTADO"})

    r = cliente.patch(f"/api/leads/{lid}", json={"nota": "  llamar el lunes  "})

    assert r.json()["marca"] == "CONTACTADO"
    assert r.json()["nota"] == "llamar el lunes"


def test_nota_vacia_queda_nula(cliente):
    (lid,) = _sembrar(_lead("a"))
    cliente.patch(f"/api/leads/{lid}", json={"nota": "algo"})

    r = cliente.patch(f"/api/leads/{lid}", json={"nota": "   "})

    assert r.json()["nota"] is None


def test_una_marca_desconocida_se_rechaza_sin_escribir(cliente):
    (lid,) = _sembrar(_lead("a"))

    r = cliente.patch(f"/api/leads/{lid}", json={"marca": "VENDIDO"})

    assert r.status_code == 422
    with db.sesion() as s:
        assert s.get(Lead, lid).marca is None


def test_marcar_un_lead_que_no_existe_da_404(cliente):
    r = cliente.patch("/api/leads/999", json={"marca": "CONTACTADO"})

    assert r.status_code == 404


def test_ocultar_marcados_saca_contactados_y_descartados(cliente):
    libre, contactado, descartado = _sembrar(_lead("a"), _lead("b"), _lead("c"))
    cliente.patch(f"/api/leads/{contactado}", json={"marca": "CONTACTADO"})
    cliente.patch(f"/api/leads/{descartado}", json={"marca": "DESCARTADO"})

    assert _ids(cliente, ocultar_marcados=True) == {libre}
    assert cliente.get("/api/leads", params={"ocultar_marcados": True}).json()["total"] == 1


def test_sin_el_filtro_la_lista_sigue_mostrando_todos(cliente):
    """Previous behavior: the map, the CLI and old clients do not send it."""
    ids = _sembrar(_lead("a"), _lead("b"))
    cliente.patch(f"/api/leads/{ids[0]}", json={"marca": "CONTACTADO"})

    assert _ids(cliente) == set(ids)


def test_la_migracion_agrega_las_columnas(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'nueva.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_config.cache_clear()
    monkeypatch.setattr(db, "_engine", None)
    monkeypatch.setattr(db, "_Sesion", None)
    try:
        db.preparar_base()
        columnas = {c["name"] for c in inspect(create_engine(url)).get_columns("leads")}
    finally:
        get_config.cache_clear()

    assert {"marca", "nota", "marcado_en"} <= columnas


# ------------------------------------------------------- Google in the card


HORARIOS = {
    "regulares": {
        "openNow": True,
        "periods": [
            {
                "open": {"day": 1, "hour": 9, "minute": 0},
                "close": {"day": 1, "hour": 18, "minute": 0},
            }
        ],
        "weekdayDescriptions": ["lunes: 9:00–18:00"],
    }
}


def test_la_fila_trae_los_datos_de_google(cliente):
    _sembrar(
        _lead(
            "a",
            calificacion=4.3,
            cantidad_resenas=87,
            horarios=HORARIOS,
            resumen_resenas="Buena atención.",
            google_maps_uri="https://maps.google.com/?cid=1",
            zona_horaria="America/Argentina/Buenos_Aires",
        )
    )

    (fila,) = cliente.get("/api/leads").json()["items"]

    assert fila["calificacion"] == 4.3
    assert fila["cantidad_resenas"] == 87
    assert fila["horario"] == {
        "periodos": HORARIOS["regulares"]["periods"],
        "semana": ["lunes: 9:00–18:00"],
    }
    assert fila["resumen"] == "Buena atención."
    assert fila["google_maps"] == "https://maps.google.com/?cid=1"
    assert fila["zona_horaria"] == "America/Argentina/Buenos_Aires"


def test_el_resumen_cae_en_el_generativo_y_el_editorial(cliente):
    _sembrar(
        _lead("a", resumen_generativo="Generativo."),
        _lead("b", resumen_editorial="Editorial."),
    )

    filas = {f["nombre"]: f for f in cliente.get("/api/leads").json()["items"]}

    assert filas["Negocio a"]["resumen"] == "Generativo."
    assert filas["Negocio b"]["resumen"] == "Editorial."


def test_un_lead_sin_datos_de_google_no_inventa_nada(cliente):
    _sembrar(_lead("a", fuente=Fuente.OVERTURE))

    (fila,) = cliente.get("/api/leads").json()["items"]

    assert fila["calificacion"] is None
    assert fila["horario"] is None
    assert fila["resumen"] is None
    assert fila["google_maps"] is None


def test_creado_en_viaja_con_zona_horaria(cliente):
    """SQLite drops the offset; the "nuevo" chip compares instants in the browser."""
    _sembrar(_lead("a", creado_en=datetime(2026, 12, 1, 15, 0, tzinfo=UTC)))

    (fila,) = cliente.get("/api/leads").json()["items"]

    assert datetime.fromisoformat(fila["creado_en"]) == datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def test_el_mapa_no_carga_los_datos_de_la_ficha(cliente):
    """The map draws hundreds of dots and its cards do not show this data:
    sending the weekly hours of each one made the payload 2.6x bigger."""
    _sembrar(
        _lead("a", lat=-33.8, lon=-59.5, calificacion=4.3, horarios=HORARIOS, resumen_resenas="x")
    )

    (punto,) = cliente.get("/api/mapa").json()["leads"]

    for clave in ("horario", "resumen", "calificacion", "nota", "marca"):
        assert clave not in punto
    assert punto["nombre"] == "Negocio a"
