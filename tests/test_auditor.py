"""Web auditor tests. HTTP mocked with respx: fast and deterministic."""

import httpx
import pytest
import respx

from leadhunter.auditoria.auditor import Auditor, resumir_problemas
from leadhunter.models import Diagnostico

WEB_BUENA = """
<html><head>
  <title>Gimnasio Olimpo — La Plata</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Gimnasio en La Plata con musculación y clases">
</head><body>
  <h1>Gimnasio Olimpo</h1>
  <p>Somos un gimnasio en el centro de La Plata con más de 20 años de trayectoria.
  Contamos con sala de musculación, clases de spinning, funcional y crossfit.
  Nuestros profesores están matriculados y armamos rutinas personalizadas para
  cada alumno según sus objetivos. Abrimos de lunes a viernes de 7 a 23hs.</p>
  <a href="https://wa.me/5492214123456">Escribinos por WhatsApp</a>
  <a href="https://instagram.com/gimnasioolimpo">Instagram</a>
</body></html>
"""

WEB_SIN_VIEWPORT = """
<html><head><title>Peluquería Ana</title></head><body>
<p>Peluquería Ana, atención con turno previo. Cortes, color, alisados y peinados
para eventos. Estamos en calle 7 nro 1234, La Plata. Trabajamos hace 15 años en
el barrio y nos especializamos en coloración.</p>
<a href="tel:+542214123456">Llamanos</a>
</body></html>
"""

WEB_EN_CONSTRUCCION = """
<html><head><title>Proximamente</title>
<meta name="viewport" content="width=device-width"></head>
<body><h1>Sitio en construcción</h1><p>Muy pronto vamos a estar online.</p></body></html>
"""

WEB_PARKEADA = """
<html><head><title>domain.com</title></head>
<body>This domain is for sale. Buy this domain at HugeDomains.</body></html>
"""


@pytest.fixture
async def auditor():
    a = Auditor(concurrencia=4, timeout=5)
    yield a
    await a.cerrar()


# --- No website -----------------------------------------------------------


async def test_sin_web_ni_redes_es_sin_web(auditor: Auditor):
    r = await auditor.auditar(None, "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.SIN_WEB
    assert r.telefono_e164 == "+5491134567890"
    assert r.origen_telefono == "proveedor"


async def test_sin_web_pero_con_instagram_es_solo_redes(auditor: Auditor):
    """The best lead: already invests in being online, but on rented ground."""
    r = await auditor.auditar(
        None, "011 15-3456-7890", {"instagram": "https://instagram.com/negocio"}
    )
    assert r.diagnostico is Diagnostico.SOLO_REDES
    assert r.es_vendible


async def test_solo_redes_tiene_mejor_prioridad_que_sin_web(auditor: Auditor):
    solo_redes = await auditor.auditar(
        None, "011 15-3456-7890", {"instagram": "https://instagram.com/negocio"}
    )
    sin_web = await auditor.auditar(None, "011 15-3456-7890")
    assert solo_redes.prioridad < sin_web.prioridad


# --- The Facebook that proves nothing -------------------------------------
#
# Overture pulls a `facebook.com/<numeric id>` from Meta's feed for almost any
# listed place, whether the owner opened it or not. On the real base, 4,134 of
# the 4,177 leads marked SOLO_REDES were marked for a URL like that: 82% of the
# whole funnel tied at the top priority, and every message telling the owner
# "vi que tenés Facebook".


async def test_facebook_con_id_numerico_no_alcanza_para_solo_redes(auditor: Auditor):
    r = await auditor.auditar(
        None, "011 15-3456-7890", {"facebook": "https://www.facebook.com/112066291129933"}
    )
    assert r.diagnostico is Diagnostico.SIN_WEB, (
        "un id numérico lo genera Meta: no prueba que el negocio haya abierto nada"
    )
    assert r.redes_verificadas == {}, "no se puede nombrar en el mensaje"
    assert r.redes, "pero se guarda igual, sirve para depurar el diagnóstico"


async def test_facebook_con_nombre_si_alcanza(auditor: Auditor):
    """A person chose the slug, so there is something the owner recognizes."""
    r = await auditor.auditar(
        None, "011 15-3456-7890", {"facebook": "https://www.facebook.com/EsteticaCorpoBeloLP"}
    )
    assert r.diagnostico is Diagnostico.SOLO_REDES
    assert "facebook" in r.redes_verificadas


async def test_sin_telefono_no_es_vendible(auditor: Auditor):
    r = await auditor.auditar(None, None)
    assert r.diagnostico is Diagnostico.SIN_WEB
    assert not r.es_vendible, "sin forma de contactarlo no sirve de nada"


# --- With a website -------------------------------------------------------


@respx.mock
async def test_web_completa_y_sana_es_web_ok(auditor: Auditor):
    respx.get("https://olimpo.com.ar").mock(return_value=httpx.Response(200, html=WEB_BUENA))
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.diagnostico is Diagnostico.WEB_OK
    assert not r.es_vendible


@respx.mock
async def test_web_404_es_web_caida(auditor: Auditor):
    respx.get("https://rota.com.ar").mock(return_value=httpx.Response(404, html="<h1>404</h1>"))
    r = await auditor.auditar("https://rota.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_CAIDA
    assert r.detalle["status"] == 404


@respx.mock
async def test_dns_que_no_resuelve_es_web_caida(auditor: Auditor):
    respx.get("https://noexiste.com.ar").mock(
        side_effect=httpx.ConnectError("Name or service not known")
    )
    r = await auditor.auditar("https://noexiste.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_CAIDA
    assert r.detalle["responde"] is False


@respx.mock
async def test_timeout_es_web_caida(auditor: Auditor):
    respx.get("https://lenta.com.ar").mock(side_effect=httpx.ReadTimeout("tardó demasiado"))
    r = await auditor.auditar("https://lenta.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.WEB_CAIDA
    assert r.detalle["motivo"] == "timeout"


@respx.mock
async def test_sin_viewport_es_web_deficiente(auditor: Auditor):
    respx.get("https://ana.com.ar").mock(return_value=httpx.Response(200, html=WEB_SIN_VIEWPORT))
    r = await auditor.auditar("https://ana.com.ar", None)
    assert r.diagnostico is Diagnostico.WEB_DEFICIENTE
    assert r.detalle["sin_viewport"] is True


@respx.mock
async def test_sin_https_es_web_deficiente(auditor: Auditor):
    respx.get("http://insegura.com.ar").mock(return_value=httpx.Response(200, html=WEB_BUENA))
    r = await auditor.auditar("http://insegura.com.ar", None)
    assert r.diagnostico is Diagnostico.WEB_DEFICIENTE
    assert r.detalle["https"] is False


@respx.mock
async def test_en_construccion_cuenta_como_sin_web(auditor: Auditor):
    """Commercially it is the same as having nothing."""
    respx.get("https://pronto.com.ar").mock(
        return_value=httpx.Response(200, html=WEB_EN_CONSTRUCCION)
    )
    r = await auditor.auditar("https://pronto.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.SIN_WEB
    assert r.detalle["en_construccion"] is True


@respx.mock
async def test_dominio_parkeado_cuenta_como_sin_web(auditor: Auditor):
    respx.get("https://parkeada.com.ar").mock(return_value=httpx.Response(200, html=WEB_PARKEADA))
    r = await auditor.auditar("https://parkeada.com.ar", "011 15-3456-7890")
    assert r.diagnostico is Diagnostico.SIN_WEB
    assert r.detalle["dominio_parkeado"] is True


# --- Contact extraction --------------------------------------------------


@respx.mock
async def test_el_wa_me_de_la_web_le_gana_al_telefono_del_proveedor(auditor: Auditor):
    """If the business published a wa.me link, that number surely has WhatsApp."""
    respx.get("https://olimpo.com.ar").mock(return_value=httpx.Response(200, html=WEB_BUENA))
    r = await auditor.auditar("https://olimpo.com.ar", "+54 221 412-3456")  # a landline
    assert r.telefono_e164 == "+5492214123456"
    assert r.origen_telefono == "link_whatsapp"
    assert r.telefono_es_movil is True


@respx.mock
async def test_se_toma_el_tel_del_html_si_no_hay_otro(auditor: Auditor):
    respx.get("https://ana.com.ar").mock(return_value=httpx.Response(200, html=WEB_SIN_VIEWPORT))
    r = await auditor.auditar("https://ana.com.ar", None)
    assert r.telefono_e164 == "+542214123456"
    assert r.origen_telefono == "html_web"


@respx.mock
async def test_se_juntan_las_redes_del_html(auditor: Auditor):
    respx.get("https://olimpo.com.ar").mock(return_value=httpx.Response(200, html=WEB_BUENA))
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert "instagram" in r.redes


@respx.mock
async def test_whatsapp_confirmado_mejora_la_prioridad(auditor: Auditor):
    respx.get("https://a.com.ar").mock(
        return_value=httpx.Response(
            200,
            html=WEB_SIN_VIEWPORT.replace(
                '<a href="tel:+542214123456">Llamanos</a>',
                '<a href="https://wa.me/5492214123456">Wsp</a>',
            ),
        )
    )
    respx.get("https://b.com.ar").mock(return_value=httpx.Response(200, html=WEB_SIN_VIEWPORT))
    con_wsp = await auditor.auditar("https://a.com.ar", None)
    con_fija = await auditor.auditar("https://b.com.ar", None)
    assert con_wsp.prioridad < con_fija.prioridad


@respx.mock
async def test_encuentra_wa_me_escondido_en_javascript(auditor: Auditor):
    """Floating WhatsApp widgets build the URL with JS, not with an <a href>."""
    html = """
    <html><head><title>Bar</title><meta name="viewport" content="width=device-width"></head>
    <body><p>Bar de tapas en Palermo con cocina de autor y carta de vinos naturales.</p>
    <script>var wa = {url: "https://wa.me/5491134567890?text=Hola"};</script>
    </body></html>
    """
    respx.get("https://bar.com.ar").mock(return_value=httpx.Response(200, html=html))
    r = await auditor.auditar("https://bar.com.ar", None)
    assert r.telefono_e164 == "+5491134567890"
    assert r.origen_telefono == "link_whatsapp"


@respx.mock
async def test_encuentra_wa_me_en_json_ld(auditor: Auditor):
    html = """
    <html><head><title>Café</title><meta name="viewport" content="w"></head><body>
    <p>Café de especialidad con tostado propio, brunch todos los días y wifi libre.</p>
    <script type="application/ld+json">
    {"@type":"Restaurant","sameAs":["https://api.whatsapp.com/send?phone=5492214123456"]}
    </script></body></html>
    """
    respx.get("https://cafe.com.ar").mock(return_value=httpx.Response(200, html=html))
    r = await auditor.auditar("https://cafe.com.ar", None)
    assert r.telefono_e164 == "+5492214123456"


@respx.mock
async def test_sigue_la_pagina_de_contacto_si_la_home_no_tiene_nada(auditor: Auditor):
    home = """
    <html><head><title>Estudio</title><meta name="viewport" content="w"></head><body>
    <p>Estudio jurídico especializado en derecho laboral y de familia, con más de
    veinte años de trayectoria atendiendo clientes en toda la provincia.</p>
    <a href="/contacto">Contacto</a></body></html>
    """
    contacto = '<html><body><a href="https://wa.me/5491134567890">Wsp</a></body></html>'
    # The specific route goes first: respx matches in registration order and a
    # pattern without a path would swallow /contacto too.
    respx.get("https://estudio.com.ar/contacto").mock(
        return_value=httpx.Response(200, html=contacto)
    )
    respx.get("https://estudio.com.ar").mock(return_value=httpx.Response(200, html=home))
    r = await auditor.auditar("https://estudio.com.ar", None)
    assert r.telefono_e164 == "+5491134567890"
    assert r.detalle["visito_pagina_contacto"].endswith("/contacto")


@respx.mock
async def test_no_visita_contacto_si_la_home_ya_dio_el_telefono_y_el_mail(auditor: Auditor):
    """One extra request per site, multiplied by thousands of leads, adds up."""
    ruta = respx.get("https://ana.com.ar/contacto").mock(
        return_value=httpx.Response(200, html="<a href='https://wa.me/5491100000000'>x</a>")
    )
    respx.get("https://ana.com.ar").mock(
        return_value=httpx.Response(
            200,
            html=WEB_SIN_VIEWPORT.replace(
                "</body>",
                "<a href='/contacto'>Contacto</a><p>turnos@peluqueriaana.com.ar</p></body>",
            ),
        )
    )
    r = await auditor.auditar("https://ana.com.ar", None)
    assert not ruta.called
    assert r.telefono_e164 == "+542214123456"


# --- Translation into plain language -------------------------------------


def test_resumir_problemas_habla_como_una_persona():
    problemas = resumir_problemas(
        {
            "tiene_web": True,
            "responde": True,
            "status": 200,
            "sin_viewport": True,
            "https": False,
            "lenta": True,
            "segundos_carga": 12.4,
        }
    )
    texto = " ".join(problemas)
    assert "celular" in texto
    assert "12.4 segundos" in texto
    assert "HTTPS" in texto
    # No raw JSON jargon.
    assert "viewport" not in texto
    assert "True" not in texto


def test_resumir_problemas_de_sitio_caido_corta_ahi():
    problemas = resumir_problemas({"tiene_web": True, "responde": False, "motivo": "timeout"})
    assert len(problemas) == 1
    assert "no abre" in problemas[0]


def test_sin_web_no_tiene_problemas_de_web_que_listar():
    assert resumir_problemas({"tiene_web": False}) == []


def test_los_motivos_tecnicos_se_traducen_a_criollo():
    """The LLM copies what it gets verbatim: a '(timeout)' ends up in the WhatsApp."""
    problemas = resumir_problemas({"tiene_web": True, "responde": False, "motivo": "timeout"})
    texto = " ".join(problemas)
    assert "timeout" not in texto
    assert "navegador" in texto


@pytest.mark.parametrize("motivo", ["ConnectError", "SSLCertVerificationError", "TooManyRedirects"])
def test_ningun_nombre_de_excepcion_llega_al_mensaje(motivo: str):
    problemas = resumir_problemas({"tiene_web": True, "responde": False, "motivo": motivo})
    assert motivo not in " ".join(problemas)


def test_un_motivo_desconocido_no_ensucia_el_mensaje():
    """If an exception shows up that is not in the table, better to say less."""
    problemas = resumir_problemas({"tiene_web": True, "responde": False, "motivo": "AlgoRaroError"})
    assert problemas == ["el sitio no abre"]


# --- emails published on the website ----------------------------------------


def _web_con(cuerpo: str) -> str:
    return WEB_BUENA.replace("</body>", cuerpo + "</body>")


@respx.mock
async def test_el_mail_de_un_link_mailto_queda_en_el_detalle(auditor: Auditor):
    respx.get("https://olimpo.com.ar").mock(
        return_value=httpx.Response(
            200, html=_web_con('<a href="mailto:Info@Olimpo.com.ar?subject=Hola">Mail</a>')
        )
    )
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.detalle["email_web"] == "info@olimpo.com.ar"
    assert r.detalle["emails_en_web"] == ["info@olimpo.com.ar"]


@respx.mock
async def test_el_mail_escrito_en_el_texto_tambien_se_encuentra(auditor: Auditor):
    respx.get("https://olimpo.com.ar").mock(
        return_value=httpx.Response(200, html=_web_con("<p>Escribinos a olimpogym@gmail.com</p>"))
    )
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.detalle["email_web"] == "olimpogym@gmail.com"


@respx.mock
async def test_los_mails_que_no_sirven_se_descartan(auditor: Auditor):
    basura = (
        '<a href="mailto:noreply@olimpo.com.ar">x</a><img src="logo@2x.png"><p>tu@email.com</p>'
    )
    respx.get("https://olimpo.com.ar").mock(return_value=httpx.Response(200, html=_web_con(basura)))
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.detalle["email_web"] is None
    assert r.detalle["emails_en_web"] == []


@respx.mock
async def test_sin_mail_en_la_home_se_busca_en_la_pagina_de_contacto(auditor: Auditor):
    # The home already has a WhatsApp, so before only a missing phone sent the
    # audit to the contact page.
    # The contact route goes first: respx would match the home route for it too.
    respx.get("https://olimpo.com.ar/contacto").mock(
        return_value=httpx.Response(200, html="<p>Mail: contacto@olimpo.com.ar</p>")
    )
    respx.get("https://olimpo.com.ar").mock(
        return_value=httpx.Response(200, html=_web_con('<a href="/contacto">Contacto</a>'))
    )
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.detalle["email_web"] == "contacto@olimpo.com.ar"
    assert r.detalle["visito_pagina_contacto"] == "https://olimpo.com.ar/contacto"
    assert r.telefono_e164 == "+5492214123456"


def _web_sin_contacto_con(cuerpo: str) -> str:
    """The good website without its WhatsApp and phone links, plus `cuerpo`."""
    limpia = WEB_BUENA.replace(
        '<a href="https://wa.me/5492214123456">Escribinos por WhatsApp</a>', ""
    ).replace('<a href="tel:+542214123456">Llamanos</a>', "")
    assert "wa.me" not in limpia and "tel:" not in limpia
    return limpia.replace("</body>", cuerpo + "</body>")


@respx.mock
async def test_los_telefonos_de_la_web_se_guardan_tal_cual_aunque_no_se_entiendan(
    auditor: Auditor,
):
    # Whatever the website publishes is kept as written: it may be the owner's
    # mobile in a format the parser does not understand.
    links = '<a href="tel:+54 3329 55-8742">x</a><a href="tel:llamanos al 15 5512">y</a>'
    respx.get("https://olimpo.com.ar").mock(
        return_value=httpx.Response(200, html=_web_sin_contacto_con(links))
    )
    r = await auditor.auditar("https://olimpo.com.ar", "+54 3329 42-1021")
    assert r.detalle["telefonos_web"] == ["+54 3329 55-8742", "llamanos al 15 5512"]
    # Google's phone is still the one assigned.
    assert r.telefono_e164 == "+543329421021"


@respx.mock
async def test_si_el_primer_telefono_de_la_web_no_se_entiende_se_usa_el_siguiente(
    auditor: Auditor,
):
    links = '<a href="tel:consultas">x</a><a href="tel:+54 9 3329 55-8742">y</a>'
    respx.get("https://olimpo.com.ar").mock(
        return_value=httpx.Response(200, html=_web_sin_contacto_con(links))
    )
    r = await auditor.auditar("https://olimpo.com.ar", None)
    assert r.telefono_e164 == "+5493329558742"
    assert r.origen_telefono == "html_web"
