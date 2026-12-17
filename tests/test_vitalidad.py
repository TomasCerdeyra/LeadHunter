"""Vitalidad: proof that the business exists, and who to audit first.

Two different things that share a reason. Overture does not know whether a
business is still open —`operating_status` is NULL in 14,266 of 14,266 rows— so
the only proof of life the system gets for free comes from the audit: if the
website answered, someone pays for hosting; if there is a published `wa.me`, the
number has WhatsApp. Both signals were already collected and only added ±5 to
the priority; here they are stored explicitly, so that the Google validation of
Phase 3.4 does not spend quota on leads already known to be alive.

On the other side, Instagram: it predicts that the business has NO website
(96.8% vs 62.7%), which is exactly the qualification criterion. It goes in the
audit queue, not the message queue, because after the audit the signal is
redundant.
"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter.auditoria import proceso as auditoria_proceso
from leadhunter.auditoria.auditor import ResultadoAuditoria
from leadhunter.models import (
    VITALIDAD_PROBADA,
    Base,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    Vitalidad,
)
from leadhunter.prospeccion.base import NegocioCrudo

TELEFONO = "+5492211234567"


@pytest.fixture
def base(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    return engine


# -------------------------------------- the signal, without touching the base


def test_una_web_que_responde_prueba_que_alguien_paga_el_hosting():
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.WEB_DEFICIENTE,
        detalle={"tiene_web": True, "responde": True, "status": 200},
    )
    assert r.vitalidad is Vitalidad.WEB_RESPONDE


def test_un_404_tambien_prueba_que_hay_un_host_levantado():
    """Existence is proved by something answering, not by the page being any good."""
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.WEB_CAIDA,
        detalle={"tiene_web": True, "responde": True, "status": 404},
    )
    assert r.vitalidad is Vitalidad.WEB_RESPONDE


def test_un_link_wa_me_publicado_es_la_senial_mas_fuerte():
    """Proves both things: the site responded AND the contact channel is published."""
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.WEB_DEFICIENTE,
        detalle={"tiene_web": True, "responde": True, "tiene_whatsapp_en_web": True},
        telefono_e164=TELEFONO,
        origen_telefono="link_whatsapp",
    )
    assert r.vitalidad is Vitalidad.WHATSAPP_PUBLICADO


def test_un_sin_web_no_deja_ninguna_prueba_de_vida():
    """SOLO_REDES and SIN_WEB are the best leads and prove absolutely nothing.

    That is the awkward correlation: the two diagnoses the system sends first are
    precisely the ones that do not say whether the business exists.
    """
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.SOLO_REDES,
        detalle={"tiene_web": False},
        telefono_e164=TELEFONO,
        origen_telefono="proveedor",
    )
    assert r.vitalidad is Vitalidad.SIN_SENIAL


def test_una_web_que_no_contesta_no_prueba_nada():
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.WEB_CAIDA,
        detalle={"tiene_web": True, "responde": False, "motivo": "timeout"},
    )
    assert r.vitalidad is Vitalidad.SIN_SENIAL


def test_la_fase_de_google_sabe_a_quien_no_preguntarle():
    """`VITALIDAD_PROBADA` is the contract the Phase 3.4 validator consumes."""
    assert Vitalidad.WEB_RESPONDE in VITALIDAD_PROBADA
    assert Vitalidad.WHATSAPP_PUBLICADO in VITALIDAD_PROBADA
    # The ones that do need to be asked about.
    assert Vitalidad.DESCONOCIDA not in VITALIDAD_PROBADA
    assert Vitalidad.SIN_SENIAL not in VITALIDAD_PROBADA
    # And the gap that leaves room for a negative answer, which no boolean could
    # express: "we know it is closed" is not "we don't know".
    assert Vitalidad.GOOGLE_CERRADO not in VITALIDAD_PROBADA


# ------------------------------------------------------ the signal, persisted


def _lead_nuevo(s, pid: str, sitio_web: str | None = None, redes: dict | None = None) -> int:
    lead = Lead(
        fuente=Fuente.OVERTURE,
        place_id=pid,
        nombre=f"Negocio {pid}",
        rubro="almacen",
        ciudad="Baradero, Buenos Aires",
        sitio_web=sitio_web,
        estado=EstadoLead.NUEVO,
        detalle_diagnostico={"redes": redes} if redes else None,
        tiene_instagram=bool(redes and "instagram" in redes),
    )
    s.add(lead)
    s.flush()
    return lead.id


def _mockear_auditoria(monkeypatch, resultado: ResultadoAuditoria):
    class _Auditor:
        def __init__(self, *a, **kw):
            pass

        async def auditar(self, web, tel, redes, pais=None):
            return resultado

        async def cerrar(self):
            pass

    monkeypatch.setattr(auditoria_proceso, "Auditor", _Auditor)


@pytest.mark.asyncio
async def test_la_vitalidad_queda_guardada_cuando_la_web_responde(base, monkeypatch):
    with db.sesion() as s:
        lead_id = _lead_nuevo(s, "p-web", sitio_web="https://negocio.com.ar")

    _mockear_auditoria(
        monkeypatch,
        ResultadoAuditoria(
            diagnostico=Diagnostico.WEB_DEFICIENTE,
            detalle={"tiene_web": True, "responde": True, "sin_viewport": True},
            telefono_e164=TELEFONO,
            telefono_es_movil=True,
            origen_telefono="proveedor",
        ),
    )
    await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        assert s.get(Lead, lead_id).vitalidad is Vitalidad.WEB_RESPONDE


@pytest.mark.asyncio
async def test_la_vitalidad_queda_guardada_cuando_hay_link_wa_me(base, monkeypatch):
    with db.sesion() as s:
        lead_id = _lead_nuevo(s, "p-wa", sitio_web="https://negocio.com.ar")

    _mockear_auditoria(
        monkeypatch,
        ResultadoAuditoria(
            diagnostico=Diagnostico.WEB_DEFICIENTE,
            detalle={"tiene_web": True, "responde": True, "tiene_whatsapp_en_web": True},
            telefono_e164=TELEFONO,
            telefono_es_movil=True,
            origen_telefono="link_whatsapp",
        ),
    )
    await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.vitalidad is Vitalidad.WHATSAPP_PUBLICADO
        assert lead.vitalidad in VITALIDAD_PROBADA


def test_un_lead_sin_auditar_queda_en_desconocida(base):
    """The honest default: nobody has looked at anything yet, not "no life"."""
    with db.sesion() as s:
        lead_id = _lead_nuevo(s, "p-virgen")

    with db.sesion() as s:
        assert s.get(Lead, lead_id).vitalidad is Vitalidad.DESCONOCIDA


# ----------------------------------------------------- Instagram in the audit queue


@pytest.mark.asyncio
async def test_la_cola_de_auditoria_adelanta_a_los_que_tienen_instagram(base, monkeypatch):
    """With room for only one, the audited one has to be the Instagram one.

    Even if it is the newer of the two: the "oldest first" rule gives way to the
    signal that predicts the lead will qualify.
    """
    with db.sesion() as s:
        _lead_nuevo(s, "p-viejo-sin-ig")
        con_ig = _lead_nuevo(s, "p-nuevo-con-ig", redes={"instagram": "https://instagram.com/x"})

    _mockear_auditoria(
        monkeypatch,
        ResultadoAuditoria(
            diagnostico=Diagnostico.SIN_WEB,
            detalle={"tiene_web": False},
            telefono_e164=TELEFONO,
            telefono_es_movil=True,
            origen_telefono="proveedor",
        ),
    )
    await auditoria_proceso.auditar_pendientes(limite=1)

    with db.sesion() as s:
        auditados = list(s.scalars(select(Lead).where(Lead.estado != EstadoLead.NUEVO)))
        assert [l.id for l in auditados] == [con_ig]


def test_el_facebook_numerico_no_se_penaliza(base):
    """The measurement says it is not a worse lead, and it is 91% of the base.

    Same confidence (0.623 vs 0.619) and MORE phones (88.0% vs 86.7%). Filtering it
    out or sending it to the back would remove almost the whole base on a hunch the
    numbers do not back. Only Instagram moves ahead; the rest does not fall behind.
    """
    n = NegocioCrudo(
        place_id="p-fb",
        nombre="Almacén Don José",
        redes={"facebook": "https://facebook.com/123456789012345"},
    )
    assert "instagram" not in n.redes

    with db.sesion() as s:
        lead_id = _lead_nuevo(s, "p-fb", redes=n.redes)

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.tiene_instagram is False
        # Still a normal lead: not discarded, priority untouched.
        assert lead.estado is EstadoLead.NUEVO
        assert lead.prioridad == 99


# ------------------------------------- Google: open, active, closed; audit merge


def test_una_resena_del_ultimo_anio_hace_activo_al_negocio():
    from datetime import UTC, datetime, timedelta

    from leadhunter.prospeccion.google_places import vitalidad_de_google

    ahora = datetime(2026, 12, 3, tzinfo=UTC)
    reciente = [{"publicada_en": ahora - timedelta(days=364)}]
    vieja = [{"publicada_en": ahora - timedelta(days=366)}]
    sin_zona = [{"publicada_en": (ahora - timedelta(days=10)).replace(tzinfo=None)}]

    assert vitalidad_de_google("OPERATIONAL", reciente, ahora) is Vitalidad.GOOGLE_ACTIVO
    assert vitalidad_de_google("OPERATIONAL", sin_zona, ahora) is Vitalidad.GOOGLE_ACTIVO
    assert vitalidad_de_google("OPERATIONAL", vieja, ahora) is Vitalidad.GOOGLE_ABIERTO
    assert vitalidad_de_google("OPERATIONAL", None, ahora) is Vitalidad.GOOGLE_ABIERTO
    assert vitalidad_de_google("CLOSED_TEMPORARILY", reciente, ahora) is Vitalidad.GOOGLE_CERRADO
    assert vitalidad_de_google(None, reciente, ahora) is None


def _con_vitalidad(s, pid: str, vitalidad: Vitalidad) -> int:
    lead_id = _lead_nuevo(s, pid, sitio_web="https://negocio.com.ar")
    s.get(Lead, lead_id).vitalidad = vitalidad
    return lead_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "de_google, queda",
    [
        # The website proves more than Google's bare "open".
        (Vitalidad.GOOGLE_ABIERTO, Vitalidad.WEB_RESPONDE),
        # A recent review proves more than a website that answers.
        (Vitalidad.GOOGLE_ACTIVO, Vitalidad.GOOGLE_ACTIVO),
        # Closed stays closed.
        (Vitalidad.GOOGLE_CERRADO, Vitalidad.GOOGLE_CERRADO),
    ],
)
async def test_la_auditoria_se_queda_con_la_mejor_prueba(base, monkeypatch, de_google, queda):
    with db.sesion() as s:
        lead_id = _con_vitalidad(s, "p", de_google)

    _mockear_auditoria(
        monkeypatch,
        ResultadoAuditoria(
            diagnostico=Diagnostico.WEB_DEFICIENTE,
            detalle={"tiene_web": True, "responde": True},
            telefono_e164=TELEFONO,
            telefono_es_movil=True,
            origen_telefono="proveedor",
        ),
    )
    await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        assert s.get(Lead, lead_id).vitalidad is queda
