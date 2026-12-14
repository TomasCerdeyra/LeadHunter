"""Google data is deleted 30 days after it arrived.

Google's terms only allow caching latitude/longitude for 30 days (Maps Service
Specific Terms 15.3) and the place_id without limit. LeadHunter keeps the place
card for at most that long: after 30 days without a re-sweep, everything that
came from Google is emptied and only our own data (place_id, diagnosis, state,
what the audit found on the business's website) stays.

In-memory SQLite: no network, no Supabase.
"""

import hashlib
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from typer.testing import CliRunner

from leadhunter import db, orquestador, retencion
from leadhunter import objetivos as objetivos_mod
from leadhunter.cli import app as cli_app
from leadhunter.models import (
    COLUMNAS_FICHA_GOOGLE,
    Base,
    Contacto,
    ContactoEmail,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    Resena,
    ahora,
)
from leadhunter.objetivos import Objetivo
from leadhunter.prospeccion import motor
from leadhunter.prospeccion.base import NegocioCrudo
from leadhunter.web import crear_app


@pytest.fixture
def base(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", tmp_path / "objetivos.json")
    objetivos_mod.guardar([Objetivo(ciudad="Pueblo")])
    return engine


def _lead(s, place_id="p1", dias=31, fuente=Fuente.GOOGLE, telefono="+5492211000001", **kw):
    """A fully loaded lead whose Google data arrived `dias` days ago."""
    datos = dict(
        fuente=fuente,
        place_id=place_id,
        nombre="Peluquería Rosa",
        direccion="Calle 7 1234",
        telefono_original="02329 15-123456",
        sitio_web="https://rosa.example",
        rubro="peluqueria",
        ciudad="Pueblo",
        lat=-33.81,
        lon=-59.5,
        estado=EstadoLead.AUDITADO,
        diagnostico=Diagnostico.WEB_DEFICIENTE,
        prioridad=2,
        calificacion=4.5,
        cantidad_resenas=12,
        horarios={"regulares": {"weekdayDescriptions": ["lunes: 9-18"]}},
        resumen_resenas="Atienden bien",
        datos_google={"id": place_id, "rating": 4.5},
        detalle_diagnostico={
            "redes": {
                "instagram": "https://instagram.com/rosa",
                "facebook": "https://facebook.com/rosa",
            },
            "redes_en_web": ["facebook"],
            "redes_verificadas": {
                "instagram": "https://instagram.com/rosa",
                "facebook": "https://facebook.com/rosa",
            },
            "email_web": "hola@rosa.example",
            "segundos_carga": 9.1,
        },
        datos_refrescados_en=None if dias is None else ahora() - timedelta(days=dias),
    )
    lead = Lead(**{**datos, **kw})
    if telefono:
        contacto = s.scalar(select(Contacto).where(Contacto.telefono_e164 == telefono))
        if contacto is None:
            contacto = Contacto(telefono_e164=telefono, es_movil=True, origen="proveedor")
            s.add(contacto)
        lead.contacto = contacto
    lead.resenas = [Resena(autor="Ana", calificacion=5, texto="Excelente")]
    s.add(lead)
    s.flush()
    return lead


def _huella(engine) -> str:
    """Every row of every table, to prove a dry run touched nothing."""
    h = hashlib.sha256()
    with engine.connect() as c:
        for tabla in sorted(Base.metadata.tables):
            for fila in c.execute(text(f"SELECT * FROM {tabla} ORDER BY 1")):
                h.update(repr(tuple(fila)).encode())
    return h.hexdigest()


# ------------------------------------------------------------------ purge


def test_un_lead_de_google_vencido_pierde_los_datos_de_google(base):
    with db.sesion() as s:
        lead = _lead(s)
        lead.contacto_email = ContactoEmail(email="hola@rosa.example", origen="web")
        lead_id = lead.id

    r = retencion.purgar_google_vencidos()

    assert r.leads_purgados == 1
    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        for columna in ("nombre", "direccion", "telefono_original", "sitio_web", "lat", "lon"):
            assert getattr(lead, columna) is None, columna
        for columna in COLUMNAS_FICHA_GOOGLE:
            assert getattr(lead, columna) is None, columna
        assert lead.datos_refrescados_en is None
        assert s.scalar(select(func.count()).select_from(Resena)) == 0
        assert lead.contacto is None
        # The provider's networks go; what the audit found on the website stays.
        assert lead.detalle_diagnostico["redes"] == {"facebook": "https://facebook.com/rosa"}
        assert lead.detalle_diagnostico["redes_verificadas"] == {
            "facebook": "https://facebook.com/rosa"
        }
        assert lead.detalle_diagnostico["email_web"] == "hola@rosa.example"
        assert lead.detalle_diagnostico["segundos_carga"] == 9.1
        # Our own data stays.
        assert lead.place_id == "p1"
        assert (lead.rubro, lead.ciudad) == ("peluqueria", "Pueblo")
        assert lead.estado is EstadoLead.AUDITADO
        assert lead.diagnostico is Diagnostico.WEB_DEFICIENTE
        assert lead.prioridad == 2
        assert lead.contacto_email.email == "hola@rosa.example"


def test_un_lead_de_google_de_29_dias_no_se_toca(base):
    with db.sesion() as s:
        _lead(s, dias=29)
    antes = _huella(base)

    r = retencion.purgar_google_vencidos()

    assert r.leads_purgados == 0
    assert _huella(base) == antes


def test_un_lead_de_google_sin_fecha_se_purga(base):
    """Unknown age is treated as expired: it may well be older than 30 days."""
    with db.sesion() as s:
        lead = _lead(s)
        # The column's default fills it on insert: only an UPDATE leaves it NULL,
        # as in rows saved before the column existed.
        s.execute(
            Lead.__table__.update().where(Lead.id == lead.id).values(datos_refrescados_en=None)
        )
        lead_id = lead.id

    assert retencion.purgar_google_vencidos().leads_purgados == 1
    with db.sesion() as s:
        assert s.get(Lead, lead_id).nombre is None


@pytest.mark.parametrize("fuente", [Fuente.OVERTURE, Fuente.OVERPASS])
def test_las_otras_fuentes_no_se_tocan(base, fuente):
    with db.sesion() as s:
        _lead(s, fuente=fuente, dias=400)
    antes = _huella(base)

    assert retencion.purgar_google_vencidos().leads_purgados == 0
    assert _huella(base) == antes


def test_el_telefono_de_google_se_borra_y_el_de_la_web_queda(base):
    with db.sesion() as s:
        de_google = _lead(s, "p1", telefono="+5492211000001")
        de_la_web = _lead(s, "p2", telefono="+5492211000002")
        de_la_web.contacto.origen = "link_whatsapp"
        ids = (de_google.id, de_la_web.id)

    r = retencion.purgar_google_vencidos()

    assert (r.leads_purgados, r.contactos_borrados) == (2, 1)
    with db.sesion() as s:
        assert s.get(Lead, ids[0]).contacto is None
        assert s.get(Lead, ids[1]).contacto.telefono_e164 == "+5492211000002"
        assert [c.telefono_e164 for c in s.scalars(select(Contacto))] == ["+5492211000002"]


def test_un_telefono_compartido_con_un_lead_vigente_no_se_borra(base):
    with db.sesion() as s:
        vencido = _lead(s, "p1", dias=31)
        vigente = _lead(s, "p2", dias=3)
        ids = (vencido.id, vigente.id)

    r = retencion.purgar_google_vencidos()

    assert (r.leads_purgados, r.contactos_borrados) == (1, 0)
    with db.sesion() as s:
        assert s.get(Lead, ids[0]).contacto is None
        assert s.get(Lead, ids[1]).contacto.telefono_e164 == "+5492211000001"


def test_purgar_dos_veces_no_hace_nada_la_segunda(base):
    with db.sesion() as s:
        _lead(s)
    assert retencion.purgar_google_vencidos().leads_purgados == 1
    antes = _huella(base)

    r = retencion.purgar_google_vencidos()

    assert (r.leads_purgados, r.contactos_borrados) == (0, 0)
    assert _huella(base) == antes


def test_las_redes_verificadas_en_formato_lista_tambien_se_filtran(base):
    """Older audits stored `redes_verificadas` as a list of network names."""
    with db.sesion() as s:
        lead = _lead(s)
        lead.detalle_diagnostico = {
            **lead.detalle_diagnostico,
            "redes_verificadas": ["instagram", "facebook"],
        }
        lead_id = lead.id

    retencion.purgar_google_vencidos()

    with db.sesion() as s:
        assert s.get(Lead, lead_id).detalle_diagnostico["redes_verificadas"] == ["facebook"]


def test_simular_cuenta_sin_tocar_nada(base):
    with db.sesion() as s:
        _lead(s)
    antes = _huella(base)

    r = retencion.purgar_google_vencidos(simular=True)

    assert (r.leads_purgados, r.contactos_borrados) == (1, 1)
    assert _huella(base) == antes


# --------------------------------------------------------------- re-sweep


def test_volver_a_barrer_un_lead_purgado_lo_recupera(base):
    with db.sesion() as s:
        lead_id = _lead(s).id
    retencion.purgar_google_vencidos()

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        motor._refrescar(
            lead,
            NegocioCrudo(
                place_id="p1",
                nombre="Peluquería Rosa",
                lat=-33.81,
                lon=-59.5,
                direccion="Calle 7 1234",
                telefono="02329 15-123456",
                sitio_web="https://rosa.example",
                ficha={"calificacion": 4.6},
                resenas=[],
            ),
        )

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.nombre == "Peluquería Rosa"
        assert (lead.lat, lead.lon) == (-33.81, -59.5)
        assert lead.telefono_original == "02329 15-123456"
        assert lead.calificacion == 4.6
        assert lead.datos_refrescados_en is not None
        # The audit has to link the phone again.
        assert lead.estado is EstadoLead.NUEVO
        assert lead.intentos_auditoria == 0


def test_volver_a_barrer_un_lead_vigente_no_lo_manda_a_auditar(base):
    """Previous behaviour: a normal refresh keeps the audit's result."""
    with db.sesion() as s:
        lead_id = _lead(s, dias=5).id

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        motor._refrescar(lead, NegocioCrudo(place_id="p1", nombre="Rosa", ficha={}, resenas=[]))

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.estado is EstadoLead.AUDITADO
        assert lead.contacto is not None


# ------------------------------------------------------------------ panel


def test_el_panel_no_muestra_leads_purgados(base):
    with db.sesion() as s:
        _lead(s, "p1", dias=31)
        _lead(s, "p2", dias=3, telefono="+5492211000002")
        _lead(s, "p3", fuente=Fuente.OVERTURE, telefono="+5492211000003")
    retencion.purgar_google_vencidos()

    with TestClient(crear_app()) as c:
        d = c.get("/api/leads").json()
        facetas = c.get("/api/facetas").json()

    assert d["total"] == 2
    assert sorted(x["nombre"] for x in d["items"]) == ["Peluquería Rosa", "Peluquería Rosa"]
    # The dropdowns must not contradict the table.
    assert facetas["ciudades"] == [{"valor": "Pueblo", "n": 2}]
    assert sum(r["n"] for r in facetas["rubros"]) == 2


# -------------------------------------------------------------------- CLI


def test_un_lead_viejo_sin_fecha_se_ve_hasta_que_se_purga(base):
    """A row saved before the date existed still holds its data: it is not
    "purged" until the purge empties it, and a re-sweep only refreshes it."""
    with db.sesion() as s:
        lead = _lead(s)
        s.execute(
            Lead.__table__.update().where(Lead.id == lead.id).values(datos_refrescados_en=None)
        )
        lead_id = lead.id

    with TestClient(crear_app()) as c:
        assert c.get("/api/leads").json()["total"] == 1
        assert c.get("/api/facetas").json()["ciudades"] == [{"valor": "Pueblo", "n": 1}]

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        motor._refrescar(lead, NegocioCrudo(place_id="p1", nombre="Rosa", ficha={}, resenas=[]))
    with db.sesion() as s:
        assert s.get(Lead, lead_id).estado is EstadoLead.AUDITADO


def test_el_comando_purgar_google(base):
    with db.sesion() as s:
        lead_id = _lead(s).id

    simulado = CliRunner().invoke(cli_app, ["purgar-google", "--simular"])
    assert simulado.exit_code == 0, simulado.output
    assert "1 leads" in simulado.output
    with db.sesion() as s:
        assert s.get(Lead, lead_id).nombre == "Peluquería Rosa"

    real = CliRunner().invoke(cli_app, ["purgar-google"])
    assert real.exit_code == 0, real.output
    assert "1 leads" in real.output
    with db.sesion() as s:
        assert s.get(Lead, lead_id).nombre is None


def test_el_comando_leads_no_lista_purgados(base):
    with db.sesion() as s:
        _lead(s, "p1", dias=31, nombre="Vencida")
        _lead(s, "p2", dias=3, nombre="Vigente", telefono="+5492211000002")
    retencion.purgar_google_vencidos()

    r = CliRunner().invoke(cli_app, ["leads"])

    assert r.exit_code == 0, r.output
    assert "Leads (1)" in r.output
    assert "Vigente" in r.output


# ------------------------------------------------------------------- loop


@pytest.mark.asyncio
async def test_el_bucle_purga_al_arrancar_y_una_vez_por_dia(base, monkeypatch):
    llamadas = []
    monkeypatch.setattr(retencion, "purgar_google_vencidos", lambda: llamadas.append(1))
    monkeypatch.setattr(orquestador.get_config(), "pausa_esperando_seg", 0)

    await orquestador.bucle_de_trabajo(vueltas=3)

    assert llamadas == [1], "once when the loop starts, not on every turn"


@pytest.mark.asyncio
async def test_si_la_purga_falla_el_bucle_sigue(base, monkeypatch):
    def revienta():
        raise RuntimeError("base caída")

    monkeypatch.setattr(retencion, "purgar_google_vencidos", revienta)
    monkeypatch.setattr(orquestador.get_config(), "pausa_esperando_seg", 0)
    racha = orquestador.RachaDeFallos(tope=1)

    pasos = await orquestador.bucle_de_trabajo(vueltas=2, racha=racha)

    assert len(pasos) == 2
    assert [e["etapa"] for e in racha.estancadas()] == ["retencion"]
