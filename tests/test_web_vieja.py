"""The WEB_VIEJA diagnosis: the second product, on the only live segment.

Until now the diagnosis was binary and everything it looked at was technical:
viewport, HTTPS, certificate, speed, content, title. A website built in 2011
that technically works fine —valid certificate, loads in a second, has a
viewport— came out `WEB_OK` and was written off, when it is exactly the client
of the remodeling product.

What these tests pin, in order of importance:

1. That several age signals together give `WEB_VIEJA`, and that one alone is
   not enough. The threshold is not calibrated against real data (see
   `auditoria/antiguedad.py`), so what can be pinned today is not the exact
   number but the shape of the criterion: cumulative and with a floor.
2. That a technical problem still wins. An expired certificate is shown to the
   owner in two seconds; "it is old" is debatable.
3. That a trail of which signals fired is left, which is the only thing that
   will allow recalibrating without downloading the whole base's HTML again.
4. That it inherits the vitality of a website that answers. It is the segment's
   whole advantage: the server answered, someone pays for hosting.
"""

from datetime import UTC, datetime

import httpx
import pytest
import respx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter.auditoria import proceso as auditoria_proceso
from leadhunter.auditoria.antiguedad import UMBRAL_WEB_VIEJA, es_web_vieja
from leadhunter.auditoria.auditor import Auditor, ResultadoAuditoria
from leadhunter.models import (
    DIAGNOSTICOS_VENDIBLES,
    PRIORIDAD_DIAGNOSTICO,
    Base,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    Vitalidad,
)

ANIO_ACTUAL = datetime.now(UTC).year

RELLENO = (
    "Vendemos herramientas, tornillería, pinturas, electricidad y sanitarios "
    "para toda la zona. Atendemos de lunes a sábado de 8 a 13 y de 16 a 20 "
    "horas, y hacemos envíos a domicilio dentro de la ciudad. Trabajamos con "
    "las mejores marcas del mercado desde hace más de treinta años."
)

# A 2009 website with nothing technically broken: viewport, title,
# description, HTTPS and plenty of content. Before this phase it came out WEB_OK.
WEB_DE_2009 = f"""
<!DOCTYPE HTML PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN"
  "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html><head>
  <title>Ferretería El Tornillo</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Ferretería en Baradero, herramientas y pinturas">
  <meta name="generator" content="Microsoft FrontPage 5.0">
  <script src="js/jquery-1.7.2.min.js"></script>
</head><body bgcolor="#FFFFFF">
  <table width="780" cellpadding="0" cellspacing="0" border="0">
    <tr><td><center><font size="4">Ferretería El Tornillo</font></center></td></tr>
    <tr><td>{RELLENO}</td></tr>
  </table>
  <p>&copy; 2009 Ferretería El Tornillo. Todos los derechos reservados.</p>
</body></html>
"""

# The same hardware store, rebuilt this year. No signal: HTML5 doctype, no
# tables, up-to-date jQuery, Open Graph set and the footer with the current year.
WEB_MODERNA = f"""
<!doctype html>
<html><head>
  <title>Ferretería El Tornillo</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Ferretería en Baradero, herramientas y pinturas">
  <meta property="og:title" content="Ferretería El Tornillo">
  <meta property="og:image" content="https://tornillo.com.ar/tapa.jpg">
  <script src="/static/jquery-3.7.1.min.js"></script>
</head><body>
  <h1>Ferretería El Tornillo</h1>
  <p>{RELLENO}</p>
  <footer>© {ANIO_ACTUAL} Ferretería El Tornillo</footer>
</body></html>
"""


@pytest.fixture
async def auditor():
    a = Auditor(concurrencia=4, timeout=5)
    yield a
    await a.cerrar()


# --- The criterion --------------------------------------------------------


@respx.mock
async def test_varias_senales_juntas_dan_web_vieja(auditor: Auditor):
    """No signal is conclusive alone; six together leave little doubt."""
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_DE_2009))
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_VIEJA


@respx.mock
async def test_una_web_moderna_sigue_siendo_web_ok(auditor: Auditor):
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_MODERNA))
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_OK
    assert r.detalle["senales_antiguedad"] == {}


@respx.mock
async def test_que_le_falte_open_graph_no_alcanza(auditor: Auditor):
    """The weakest signal of all, and alone it cannot send anyone to the segment.

    A new, sober site can very well lack Open Graph. If this were enough, the
    remodeling segment would fill up with this year's websites.
    """
    respx.get("https://tornillo.com.ar").mock(
        return_value=httpx.Response(
            200,
            html=WEB_MODERNA.replace(
                '<meta property="og:title" content="Ferretería El Tornillo">', ""
            ).replace('<meta property="og:image" content="https://tornillo.com.ar/tapa.jpg">', ""),
        )
    )
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert r.detalle["senales_antiguedad"] == {"sin_open_graph": 1}
    assert r.diagnostico is Diagnostico.WEB_OK


@respx.mock
async def test_dos_senales_flojas_tampoco_alcanzan(auditor: Auditor):
    """There is a score floor on top of the minimum of two signals.

    No Open Graph and a footer a couple of years behind happens to half the
    internet, including sites that are maintained.
    """
    html = (
        WEB_MODERNA.replace('<meta property="og:title" content="Ferretería El Tornillo">', "")
        .replace('<meta property="og:image" content="https://tornillo.com.ar/tapa.jpg">', "")
        .replace(f"© {ANIO_ACTUAL}", f"© {ANIO_ACTUAL - 3}")
    )
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=html))
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert set(r.detalle["senales_antiguedad"]) == {"sin_open_graph", "copyright_desactualizado"}
    assert r.detalle["puntaje_antiguedad"] < UMBRAL_WEB_VIEJA
    assert r.diagnostico is Diagnostico.WEB_OK


@respx.mock
async def test_un_problema_tecnico_le_gana_a_la_antiguedad(auditor: Auditor):
    """Diagnoses do not override each other: what can be checked on the spot wins.

    A site without a viewport is a website that does not work on a phone, and that
    can be shown to the owner in two seconds on their own phone. "It is old" is a
    debatable argument, and trading one for the other is not worth it.
    """
    respx.get("https://tornillo.com.ar").mock(
        return_value=httpx.Response(
            200,
            html=WEB_DE_2009.replace(
                '<meta name="viewport" content="width=device-width, initial-scale=1">', ""
            ),
        )
    )
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_DEFICIENTE
    assert r.detalle["sin_viewport"] is True
    # But the age evidence is kept anyway: the day the remodeling offer exists,
    # this one is a client too.
    assert r.detalle["senales_antiguedad"], "se midió y se tiró"


# --- The trail for recalibrating -----------------------------------------


@respx.mock
async def test_el_detalle_guarda_que_senales_lo_dispararon(auditor: Auditor):
    """Without this, changing the threshold means fetching every site's HTML again."""
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_DE_2009))
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")

    senales = r.detalle["senales_antiguedad"]
    assert set(senales) == {
        "doctype_viejo",
        "generador_discontinuado",
        "jquery_viejo",
        "tablas_de_maquetacion",
        "html_de_presentacion",
        "copyright_viejo",
        "sin_open_graph",
    }
    # The weight is stored next to the finding, not just the name: when the
    # weights are recalibrated, there must be a way to compare against today's.
    assert senales["generador_discontinuado"] == 3
    assert r.detalle["puntaje_antiguedad"] == sum(senales.values())
    # And the raw evidence, which is what can be shown to the owner.
    assert r.detalle["anio_copyright"] == 2009
    assert r.detalle["jquery_version"] == "1.7"
    assert "FrontPage" in r.detalle["generador"]


def test_el_veredicto_se_puede_recalcular_desde_el_detalle_guardado():
    """`reparar.py` needs it: recompute without parsing the HTML again."""
    detalle = {"senales_antiguedad": {"flash": 3, "sin_open_graph": 1}, "puntaje_antiguedad": 4}
    assert es_web_vieja(detalle)
    assert not es_web_vieja({"senales_antiguedad": {}, "puntaje_antiguedad": 0})
    # A detail from before this phase lacks the keys and breaks nothing.
    assert not es_web_vieja({"tiene_web": True, "responde": True})


# --- Vitality -------------------------------------------------------------


@respx.mock
async def test_una_web_vieja_queda_con_vitalidad_de_web_que_responde(auditor: Auditor):
    """It is the segment's whole advantage over SIN_WEB and SOLO_REDES.

    The two diagnoses the system sends first prove nothing about whether the
    business is still open. Here the server answered: someone pays for hosting.
    """
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_DE_2009))
    r = await auditor.auditar("https://tornillo.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_VIEJA
    assert r.vitalidad is Vitalidad.WEB_RESPONDE


# --- Where it sits in the funnel -----------------------------------------


def test_web_vieja_no_entra_a_la_cola_de_mensajes():
    """Today's prompt opens by saying "vi que no tenés página".

    Telling that to someone who does have one, and pays for it too, is not a weak
    message: it is false, and it burns the contact for the day the remodeling
    offer exists. It goes in once it has a prompt of its own.
    """
    assert Diagnostico.WEB_VIEJA not in DIAGNOSTICOS_VENDIBLES


def test_esta_arriba_de_web_ok_y_abajo_de_todo_lo_vendible():
    """It is a worse opportunity than SIN_WEB for today's product —it already has
    a website— but it is the only segment with proven life, and that sets it apart
    from WEB_OK."""
    prioridad = PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_VIEJA]
    assert prioridad > max(PRIORIDAD_DIAGNOSTICO[d] for d in DIAGNOSTICOS_VENDIBLES)
    assert prioridad < PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_OK]


def test_un_web_vieja_no_es_vendible_aunque_tenga_telefono():
    r = ResultadoAuditoria(
        diagnostico=Diagnostico.WEB_VIEJA,
        detalle={"tiene_web": True, "responde": True},
        telefono_e164="+5492211234567",
    )
    assert not r.es_vendible


# --- Going through the pipeline ------------------------------------------


@pytest.fixture
def base(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    return engine


async def test_un_web_vieja_se_conserva_entero_y_sin_mensaje(base, monkeypatch):
    """Same treatment as WEB_OK: everything is kept, nothing is written to it."""

    class _Auditor:
        def __init__(self, *a, **kw):
            pass

        async def auditar(self, web, tel, redes, pais=None):
            return ResultadoAuditoria(
                diagnostico=Diagnostico.WEB_VIEJA,
                detalle={
                    "tiene_web": True,
                    "responde": True,
                    "senales_antiguedad": {"flash": 3, "copyright_viejo": 2},
                    "puntaje_antiguedad": 5,
                },
                telefono_e164="+5492211234567",
                telefono_es_movil=True,
                origen_telefono="proveedor",
            )

        async def cerrar(self):
            pass

    monkeypatch.setattr(auditoria_proceso, "Auditor", _Auditor)

    with db.sesion() as s:
        lead = Lead(
            fuente=Fuente.OVERTURE,
            place_id="p-vieja",
            nombre="Ferretería El Tornillo",
            telefono_original="03329 15-123456",
            sitio_web="https://tornillo.com.ar",
            rubro="ferreteria",
            ciudad="Baradero",
            estado=EstadoLead.NUEVO,
        )
        s.add(lead)
        s.flush()
        lead_id = lead.id

    resumen = await auditoria_proceso.auditar_pendientes(limite=10)

    assert resumen.web_viejas == 1
    assert resumen.vendibles == 0
    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.estado is EstadoLead.NO_VENDIBLE, "no puede entrar a la cola de mensajes"
        assert lead.diagnostico is Diagnostico.WEB_VIEJA
        assert lead.vitalidad is Vitalidad.WEB_RESPONDE
        # No Contacto is created: it must not take a slot in the phone dedupe of a
        # product that is not sold to it yet.
        assert lead.contacto is None
        # And the signals stay in the base, which is what makes the segment
        # queryable and calibratable.
        assert lead.detalle_diagnostico["senales_antiguedad"] == {"flash": 3, "copyright_viejo": 2}


# --- Recomputing the base without re-sweeping -----------------------------


def _web_ok_guardado(place_id: str = "p-guardado") -> int:
    """A lead the old audit left as NO_VENDIBLE for coming out WEB_OK."""
    with db.sesion() as s:
        lead = Lead(
            fuente=Fuente.OVERTURE,
            place_id=place_id,
            nombre="Ferretería El Tornillo",
            telefono_original="03329 15-123456",
            sitio_web="https://tornillo.com.ar",
            rubro="ferreteria",
            ciudad="Baradero",
            estado=EstadoLead.NO_VENDIBLE,
            diagnostico=Diagnostico.WEB_OK,
            prioridad=PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_OK] * 10,
            detalle_diagnostico={"tiene_web": True, "responde": True},
        )
        s.add(lead)
        s.flush()
        return lead.id


@respx.mock
async def test_el_dry_run_informa_pero_no_toca_nada(base):
    """It is the command's default: first see how many there are, then apply."""
    from leadhunter.reparar import rediagnosticar_web_vieja

    lead_id = _web_ok_guardado()
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_DE_2009))

    resumen = await rediagnosticar_web_vieja(dry_run=True)

    assert resumen.revisados == 1
    assert resumen.marcados_web_vieja == 1
    with db.sesion() as s:
        assert s.get(Lead, lead_id).diagnostico is Diagnostico.WEB_OK


@respx.mock
async def test_aplicar_reclasifica_sin_volver_a_barrer_la_ciudad(base):
    """Prospecting is the expensive part; this only downloads the HTML again."""
    from leadhunter.reparar import rediagnosticar_web_vieja

    lead_id = _web_ok_guardado()
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_DE_2009))

    resumen = await rediagnosticar_web_vieja(dry_run=False)

    assert resumen.marcados_web_vieja == 1
    with db.sesion() as s:
        lead = s.get(Lead, lead_id)
        assert lead.diagnostico is Diagnostico.WEB_VIEJA
        # Drops from priority 99 to 4, and still cannot receive a message.
        assert lead.prioridad == PRIORIDAD_DIAGNOSTICO[Diagnostico.WEB_VIEJA] * 10
        assert lead.estado is EstadoLead.NO_VENDIBLE
        assert lead.vitalidad is Vitalidad.WEB_RESPONDE
        assert lead.detalle_diagnostico["senales_antiguedad"]


@respx.mock
async def test_el_que_sigue_moderno_se_queda_como_esta(base):
    from leadhunter.reparar import rediagnosticar_web_vieja

    lead_id = _web_ok_guardado()
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(200, html=WEB_MODERNA))

    resumen = await rediagnosticar_web_vieja(dry_run=False)

    assert resumen.siguen_web_ok == 1
    assert resumen.marcados_web_vieja == 0
    with db.sesion() as s:
        assert s.get(Lead, lead_id).diagnostico is Diagnostico.WEB_OK


@respx.mock
async def test_un_sitio_que_hoy_se_cayo_no_se_toca(base):
    """Making it sellable is a full re-audit, not a re-diagnosis.

    It would need a `Contacto`, a pass through the phone dedupe and a place in the
    message queue. This command does one thing only; it reports and leaves it
    alone.
    """
    from leadhunter.reparar import rediagnosticar_web_vieja

    lead_id = _web_ok_guardado()
    respx.get("https://tornillo.com.ar").mock(return_value=httpx.Response(503))

    resumen = await rediagnosticar_web_vieja(dry_run=False)

    assert resumen.cambiaron_a_otra_cosa == 1
    with db.sesion() as s:
        assert s.get(Lead, lead_id).diagnostico is Diagnostico.WEB_OK
