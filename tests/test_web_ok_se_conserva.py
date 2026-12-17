"""A business with a sound website is not a lead today, but it is not junk either.

Until now the audit sent `WEB_OK` leads to `vistos`, which keeps six fields
(source, place_id, reason, rubro, city, date) and deletes the name, phone,
address, website and diagnosis detail. Forever.

That destroyed two things:

1. The market for the old-website remodeling product: it is exactly those
   businesses.
2. The only funnel segment with **positive proof that the business
   exists** — the server answered, someone pays for hosting. The diagnoses the
   system prioritizes (`SOLO_REDES`, `SIN_WEB`) prove none of that.

Recovering them later costs re-sweeping the whole city. Keeping them costs a
few KB. These tests pin that they are kept whole and that, at the same time,
they do not slip into any downstream stage or take a slot in the phone dedupe.
"""

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter.auditoria import proceso as auditoria_proceso
from leadhunter.auditoria.auditor import ResultadoAuditoria
from leadhunter.models import (
    ESTADOS_TERMINALES,
    Base,
    Contacto,
    ContactoEmail,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    Visto,
)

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


def _lead_con_web(email: str | None = "dueño@olimpo.com.ar") -> int:
    """A freshly prospected business, with all the data that must be kept."""
    with db.sesion() as s:
        lead = Lead(
            fuente=Fuente.OVERTURE,
            place_id="p-web-ok",
            nombre="Gimnasio Olimpo",
            direccion="Calle 7 1234, La Plata",
            telefono_original="0221 15-4123456",
            sitio_web="https://olimpo.com.ar",
            rubro="gimnasio",
            ciudad="La Plata",
            estado=EstadoLead.NUEVO,
            detalle_diagnostico={"email": email} if email else {},
        )
        s.add(lead)
        s.flush()
        return lead.id


def _mockear_auditoria_web_ok(monkeypatch, telefono: str | None = TELEFONO):
    """The real audit hits the site; here the WEB_OK verdict is fixed.

    It returns a phone on purpose: the interesting proof is that, even with a
    number, the lead does not get a `Contacto`.
    """

    class _Auditor:
        def __init__(self, *a, **kw):
            pass

        async def auditar(self, web, tel, redes, pais=None):
            return ResultadoAuditoria(
                diagnostico=Diagnostico.WEB_OK,
                detalle={"https": True, "segundos_carga": 1.2},
                redes={"instagram": "olimpo"},
                telefono_e164=telefono,
                telefono_es_movil=bool(telefono),
                origen_telefono="proveedor" if telefono else "ninguno",
            )

        async def cerrar(self):
            pass

    monkeypatch.setattr(auditoria_proceso, "Auditor", _Auditor)


@pytest.mark.asyncio
async def test_un_web_ok_conserva_sus_datos_y_no_se_archiva(base, monkeypatch):
    lead_id = _lead_con_web()
    _mockear_auditoria_web_ok(monkeypatch)

    resumen = await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead is not None, "se archivó y se perdió el negocio entero"
        assert lead.estado is EstadoLead.NO_VENDIBLE
        # What `vistos` used to delete and now survives.
        assert lead.nombre == "Gimnasio Olimpo"
        assert lead.telefono_original == "0221 15-4123456"
        assert lead.direccion == "Calle 7 1234, La Plata"
        assert lead.sitio_web == "https://olimpo.com.ar"
        # And the full diagnosis, which is what the remodeling product will read
        # to decide whether the website is old.
        assert lead.diagnostico is Diagnostico.WEB_OK
        assert lead.detalle_diagnostico["segundos_carga"] == 1.2
        assert lead.detalle_diagnostico["redes"] == {"instagram": "olimpo"}

    assert resumen.web_ok_conservados == 1
    assert "conservados" in str(resumen)


@pytest.mark.asyncio
async def test_un_web_ok_no_deja_fila_en_vistos(base, monkeypatch):
    """`vistos` is the table that deletes the data: WEB_OK must not go through it."""
    _lead_con_web()
    _mockear_auditoria_web_ok(monkeypatch)

    await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        assert s.scalar(select(Visto)) is None


@pytest.mark.asyncio
async def test_un_web_ok_no_ocupa_un_lugar_en_el_dedupe_de_telefonos(base, monkeypatch):
    """It has a number, but it does not get a `Contacto`.

    `Contacto` is the record of "we already used this number". A business we will
    never write to cannot burn the phone of another shop sharing the line, nor
    show up as a possible recipient at any stage.
    """
    _lead_con_web()
    _mockear_auditoria_web_ok(monkeypatch)

    await auditoria_proceso.auditar_pendientes(limite=10)

    with db.sesion() as s:
        lead = s.scalar(select(Lead))
        assert lead.contacto is None
        assert lead.contacto_email is None
        assert s.scalar(select(func.count(Contacto.id))) == 0
        # No email either: it stays in `detalle_diagnostico`, not in `contactos_email`.
        assert s.scalar(select(func.count(ContactoEmail.id))) == 0


@pytest.mark.asyncio
async def test_un_no_vendible_no_queda_en_la_cola_del_bucle(base, monkeypatch):
    """If it still counted as queue, the loop would spin and never lower the counter."""
    from leadhunter.orquestador import cola_pendiente

    _lead_con_web()
    _mockear_auditoria_web_ok(monkeypatch)
    await auditoria_proceso.auditar_pendientes(limite=10)

    assert cola_pendiente() == 0
    with db.sesion() as s:
        assert s.scalar(select(Lead)).estado is EstadoLead.NO_VENDIBLE


def test_no_vendible_es_terminal():
    """Without this, some future stage could move it again and lose track of it."""
    assert EstadoLead.NO_VENDIBLE in ESTADOS_TERMINALES
