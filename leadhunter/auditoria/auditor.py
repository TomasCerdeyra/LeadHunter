"""Technical audit of a business's website.

Design rule: **every finding has to be measurable**. The original roadmap talked
about detecting "outdated design", but that is an aesthetic judgment a script
cannot make and nobody can defend in front of the client. Here every problem is
a binary signal or a number: the meta viewport is missing, the certificate has
expired, it took 12.4 seconds. Something concrete and verifiable.

Only ONE request is made per site (the home page), with an identifiable
User-Agent. Instagram and Facebook are not scraped: they block bots aggressively
and the data they would give is not worth the fragility.
"""

import asyncio
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..emails import es_email_util, normalizar_email
from ..logging_setup import get_logger
from ..models import DIAGNOSTICOS_VENDIBLES, PRIORIDAD_DIAGNOSTICO, Diagnostico, Vitalidad
from ..prospeccion.urls import (
    clasificar_url,
    es_hosting_gratuito,
    es_plataforma_ajena,
    filtrar_redes_verificables,
    normalizar_url,
)
from .antiguedad import es_web_vieja, senales_de_antiguedad
from .telefono import (
    extraer_telefonos_de_texto,
    normalizar_telefono,
    numero_desde_link_whatsapp,
    pais_del_telefono,
)

log = get_logger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 LeadHunter/0.1"
)

SEGUNDOS_LENTO = 8.0
TAMANIO_MINIMO_HTML = 1500  # less than this is a placeholder, not a site
# Words, not characters: below this an under-construction phrase anywhere on
# the page counts. Above it, only in the title or an h1/h2/h3.
PALABRAS_PAGINA_FLACA = 300

FRASES_EN_CONSTRUCCION = (
    "en construcción",
    "en construccion",
    "próximamente",
    "proximamente",
    "under construction",
    "coming soon",
    "sitio en mantenimiento",
    "página en construcción",
)

# An online store the platform switched off: the domain still answers, but
# there is nothing to buy. Commercially it is the same as having no website.
FRASES_TIENDA_CERRADA = (
    "tienda fue momentáneamente suspendida",
    "tienda fue momentaneamente suspendida",
    "tienda fue dada de baja",
    "tienda se encuentra momentáneamente desactivada",
    "tienda se encuentra momentaneamente desactivada",
)

# Pages a host puts in front of the site to keep bots out. The site is alive
# and someone pays for it, but what we downloaded is the check, not the site:
# judging it ("minimal content", "no viewport") would be judging the wall.
MARCAS_DESAFIO_ANTI_BOT = (
    "checking your browser before accessing",
    "/hcdn-cgi/jschallenge",  # Hostinger
    "cf-browser-verification",
    "/cdn-cgi/challenge-platform",
    "attention required! | cloudflare",
)

# Containers where a JavaScript framework mounts the whole page. Without
# running JavaScript the page looks empty, but it is not.
MONTAJES_DE_JS = ("root", "app", "__next", "__nuxt", "___gatsby", "svelte")
# Site builders whose pages are rendered in the browser.
GENERADORES_CON_JS = ("wix", "hostinger horizons", "v0.app", "framer", "webflow")

MARCAS_DOMINIO_PARKEADO = (
    "this domain is for sale",
    "dominio en venta",
    "buy this domain",
    "domain parking",
    "sedoparking",
    "godaddy.com/domainfind",
    "hugedomains",
    "parkingcrew",
)

# WhatsApp links are almost never in a clean <a href>: they live inside an
# onclick, a floating widget that builds the URL in JS, a JSON-LD block or a
# plugin's config. Searching the raw HTML finds quite a few more than parsing
# only the <a> tags.
PATRON_WHATSAPP = re.compile(
    r"""(?:wa\.me/|api\.whatsapp\.com/send[^"'\s]*?phone=|web\.whatsapp\.com/send[^"'\s]*?phone=)"""
    r"""(\+?\d[\d\s\-]{7,17})""",
    re.IGNORECASE,
)

# Link texts that usually lead to the page with the contact details.
PALABRAS_CONTACTO = ("contacto", "contactanos", "contactenos", "contact", "donde estamos")


# What OpenSSL says, translated into why it matters to the business owner.
# Order matters: the list is walked top to bottom and `CERTIFICATE_VERIFY_FAILED`
# appears in EVERY message, so it goes last or it hides the specific ones.
MOTIVOS_DE_CERTIFICADO = {
    "certificate has expired": "el certificado está vencido",
    "self-signed certificate": "el certificado es casero, no lo firmó nadie",
    "self signed certificate": "el certificado es casero, no lo firmó nadie",
    "Hostname mismatch": "el certificado es de otro dominio",
    "hostname mismatch": "el certificado es de otro dominio",
    "unable to get local issuer": "falta parte de la cadena del certificado",
    "CERTIFICATE_VERIFY_FAILED": "el certificado no es válido",
}


def _es_error_de_certificado(e: BaseException) -> bool:
    """True if what failed was TLS validation and not the connection itself.

    httpx wraps the OpenSSL error in a ConnectError, so we have to walk the
    chain of causes and not just look at the outer type.
    """
    import ssl

    visto: BaseException | None = e
    for _ in range(5):  # the chain is short; the cap prevents an infinite loop
        if visto is None:
            break
        if isinstance(visto, ssl.SSLError):
            return True
        if "SSL" in type(visto).__name__ or "CERTIFICATE_VERIFY_FAILED" in str(visto):
            return True
        visto = visto.__cause__ or visto.__context__
    return False


def _motivo_de_certificado(e: BaseException) -> str:
    """What is wrong with the certificate, in plain words.

    It gathers the text of the WHOLE exception chain: httpx wraps the OpenSSL
    error once or twice, and the useful detail ("certificate has expired")
    lives in the innermost link, not the outermost one.
    """
    partes: list[str] = []
    visto: BaseException | None = e
    for _ in range(5):
        if visto is None:
            break
        partes.append(str(visto))
        visto = visto.__cause__ or visto.__context__
    texto = " ".join(partes)

    for marca, explicacion in MOTIVOS_DE_CERTIFICADO.items():
        if marca in texto:
            return explicacion
    return "el certificado no es válido"


# An address inside visible text. `emails.normalizar_email` validates it after.
PATRON_EMAIL_EN_TEXTO = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# "logo@2x.png" looks like an address: retina image names are the usual culprit.
EXTENSIONES_DE_ARCHIVO = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")


@dataclass
class ResultadoAuditoria:
    diagnostico: Diagnostico
    detalle: dict = field(default_factory=dict)
    telefono_e164: str | None = None
    telefono_es_movil: bool = False
    origen_telefono: str = "ninguno"
    redes: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def redes_verificadas(self) -> dict[str, str]:
        """The social networks that prove a real profile. See `urls.perfil_verificable`."""
        return filtrar_redes_verificables(self.redes)

    @property
    def prioridad(self) -> int:
        """Lower is better. A confirmed WhatsApp lifts the lead above the rest."""
        base = PRIORIDAD_DIAGNOSTICO[self.diagnostico] * 10
        if self.origen_telefono == "link_whatsapp":
            base -= 5  # the published wa.me link proves the number has WhatsApp
        elif not self.telefono_es_movil and self.telefono_e164:
            from .telefono import es_ambiguo_ar

            # A landline is only penalized when we *know* it is one. An
            # Argentine number without the 9 is ambiguous, not a landline, and
            # penalizing it sank the vast majority of the country's leads to the
            # bottom of the queue.
            if not es_ambiguo_ar(self.telefono_e164):
                base += 3
            else:
                base += 1
        return base

    @property
    def vitalidad(self) -> Vitalidad:
        """What proof of existence this audit left behind.

        Both signals were already collected, but they ended up buried: the
        `wa.me` only added −5 to the priority and "responded" sat inside the
        `detalle` JSON, where it cannot be filtered or sorted without writing
        different SQL for SQLite and for Postgres. Made explicit, they can be
        filtered and sorted from the panel.

        The `wa.me` implies the site responded (it is read from the downloaded
        HTML), so the scale is cumulative and nothing needs to be combined.
        """
        if self.origen_telefono == "link_whatsapp":
            return Vitalidad.WHATSAPP_PUBLICADO
        if self.detalle.get("responde"):
            # It counts even with a 4xx/5xx: what it proves is that a host is
            # up and someone is paying for it, not that the page works.
            return Vitalidad.WEB_RESPONDE
        return Vitalidad.SIN_SENIAL

    @property
    def es_vendible(self) -> bool:
        """Whether there is something to sell them TODAY and a way to reach them.

        It checks the set in `models.py` instead of comparing against WEB_OK
        because WEB_OK is no longer the only diagnosis left out of the queue:
        WEB_VIEJA leads are also kept without being contacted, waiting for a
        prompt that talks about remodeling rather than building a site from scratch.
        """
        return self.diagnostico in DIAGNOSTICOS_VENDIBLES and self.telefono_e164 is not None


def _es_desafio_anti_bot(r: httpx.Response) -> bool:
    # The whole page: Hostinger's challenge script comes after 40 KB of markup.
    html = r.text.lower()
    return any(m in html for m in MARCAS_DESAFIO_ANTI_BOT)


def _armada_con_js(sopa: BeautifulSoup, html_bajo: str, generador: str | None) -> bool:
    if any(sopa.find(id=m) is not None for m in MONTAJES_DE_JS):
        return True
    if "/_next/" in html_bajo or "/_nuxt/" in html_bajo:
        return True
    if any("javascript" in n.get_text(" ").lower() for n in sopa.find_all("noscript")):
        return True
    return any(g in (generador or "").lower() for g in GENERADORES_CON_JS)


class Auditor:
    def __init__(
        self,
        concurrencia: int = 8,
        timeout: float = 15.0,
        pais: str = "AR",
    ) -> None:
        # Last resort, for a business whose country nothing says.
        self._pais = pais or "AR"
        self._timeout = timeout
        self._semaforo = asyncio.Semaphore(concurrencia)
        cabeceras = {"User-Agent": USER_AGENT, "Accept-Language": "es-AR,es;q=0.9"}

        # Two clients, and the order matters. Many small Argentine sites have
        # an expired or misconfigured certificate, and that is a FINDING, one of
        # the best there is to sell, because Chrome shows the visitor a red
        # "not secure" warning before letting them in.
        #
        # The previous version went straight to verify=False: it could read the
        # site but learned nothing. Sites with a broken certificate came out
        # WEB_OK and were discarded as if they were perfect.
        #
        # Now the request is made with verification first; if it fails because
        # of the certificate, it is retried without verification and the reason
        # is recorded.
        self._cliente = httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=cabeceras)
        self._cliente_inseguro = httpx.AsyncClient(
            timeout=timeout, follow_redirects=True, headers=cabeceras, verify=False
        )

    async def cerrar(self) -> None:
        await self._cliente.aclose()
        await self._cliente_inseguro.aclose()

    async def auditar(
        self,
        sitio_web: str | None,
        telefono_original: str | None = None,
        redes_conocidas: dict[str, str] | None = None,
        pais: str | None = None,
    ) -> ResultadoAuditoria:
        """`pais` is the business's country when known (its city's). The phone
        Google gave, written with its +code, says it best and wins."""
        redes = dict(redes_conocidas or {})
        pais = pais_del_telefono(telefono_original) or pais or self._pais

        # Starting phone: the one the provider gave. It can be improved later
        # if the site publishes a WhatsApp link.
        telefono, es_movil, origen = None, False, "ninguno"
        if telefono_original and (norm := normalizar_telefono(telefono_original, pais)):
            telefono, es_movil = norm
            origen = "proveedor"

        # --- No website ---
        if not sitio_web:
            # SOLO_REDES only if the profile can be named. A
            # `facebook.com/<numeric id>` is generated by Meta and doesn't prove
            # the owner set anything up: telling them "I saw you have Facebook"
            # claims something we didn't verify. That business is SIN_WEB.
            verificadas = filtrar_redes_verificables(redes)
            diagnostico = Diagnostico.SOLO_REDES if verificadas else Diagnostico.SIN_WEB
            return ResultadoAuditoria(
                diagnostico=diagnostico,
                detalle={
                    "tiene_web": False,
                    "redes": list(redes),
                    "redes_verificadas": list(verificadas),
                },
                telefono_e164=telefono,
                telefono_es_movil=es_movil,
                origen_telefono=origen,
                redes=redes,
            )

        # --- With a website: take a look at it ---
        async with self._semaforo:
            analisis = await self._analizar_sitio(sitio_web, pais)

        detalle = analisis["detalle"]
        redes.update(analisis["redes"])
        # Every phone the website publishes, exactly as written and even when
        # it cannot be parsed: it may be the owner's mobile in an odd format.
        detalle["telefonos_web"] = list(dict.fromkeys(analisis["telefonos_html"]))

        # A wa.me published on the website is the best phone source there is:
        # it proves that number has an active WhatsApp.
        if analisis["telefono_whatsapp"]:
            telefono, es_movil, origen = analisis["telefono_whatsapp"], True, "link_whatsapp"
        elif telefono is None:
            # The first one that parses: an unreadable first one must not hide
            # a good second one.
            for crudo in analisis["telefonos_html"]:
                if norm := normalizar_telefono(crudo, pais):
                    telefono, es_movil = norm
                    origen = "html_web"
                    break

        diagnostico = self._diagnosticar(detalle)
        # Same rule as a lead with no website at all: a profile that can be
        # named makes it SOLO_REDES.
        if detalle.get("plataforma_ajena") and filtrar_redes_verificables(redes):
            diagnostico = Diagnostico.SOLO_REDES

        return ResultadoAuditoria(
            diagnostico=diagnostico,
            detalle=detalle,
            telefono_e164=telefono,
            telefono_es_movil=es_movil,
            origen_telefono=origen,
            redes=redes,
            error=analisis.get("error"),
        )

    # ------------------------------------------------------------------ web

    async def _analizar_sitio(self, url: str, pais: str | None = None) -> dict:
        pais = pais or self._pais
        url = normalizar_url(url)
        detalle: dict = {"tiene_web": True, "url": url}
        salida = {
            "detalle": detalle,
            "redes": {},
            "telefono_whatsapp": None,
            "telefonos_html": [],
            "emails": [],
        }

        # A directory listing or a booking page is not worth a request: it is
        # not the business's website, whatever it shows.
        if es_plataforma_ajena(url):
            detalle["plataforma_ajena"] = True
            return salida

        inicio = time.monotonic()
        try:
            r = await self._cliente.get(url)
        except httpx.TimeoutException:
            detalle.update(responde=False, motivo="timeout", segundos_carga=self._timeout)
            salida["error"] = "timeout"
            return salida
        except Exception as e:  # noqa: BLE001 - DNS, SSL, connection refused, etc.
            if not _es_error_de_certificado(e):
                detalle.update(responde=False, motivo=type(e).__name__)
                salida["error"] = f"{type(e).__name__}: {e}"[:200]
                return salida
            # The certificate doesn't validate. The site is still inspected
            # (otherwise nothing else could be diagnosed), but it is recorded,
            # because for the visitor this is a red warning before getting in.
            detalle["cert_invalido"] = True
            detalle["cert_motivo"] = _motivo_de_certificado(e)
            try:
                r = await self._cliente_inseguro.get(url)
            except httpx.TimeoutException:
                detalle.update(responde=False, motivo="timeout", segundos_carga=self._timeout)
                salida["error"] = "timeout"
                return salida
            except Exception as e2:  # noqa: BLE001 - nothing left to do here
                detalle.update(responde=False, motivo=type(e2).__name__)
                salida["error"] = f"{type(e2).__name__}: {e2}"[:200]
                return salida

        segundos = time.monotonic() - inicio

        # The domain only redirects somewhere else: to an Instagram profile or
        # to a page on a platform. Checked before `responde`, because what
        # answered is that platform, not a host the business pays for.
        url_final = str(r.url)
        tipo_final, limpia = clasificar_url(url_final)
        if es_plataforma_ajena(url_final) or (tipo_final and tipo_final != "web"):
            detalle.update(plataforma_ajena=True, url_final=url_final)
            if tipo_final == "whatsapp":
                # A wa.link that lands on WhatsApp: the number it opens is the
                # best phone there is, the owner published it for chatting.
                salida["telefono_whatsapp"] = numero_desde_link_whatsapp(limpia, pais)
            elif tipo_final and tipo_final != "web":
                salida["redes"][tipo_final] = limpia
            return salida

        detalle.update(
            responde=True,
            status=r.status_code,
            segundos_carga=round(segundos, 2),
            url_final=str(r.url),
            https=str(r.url).startswith("https://"),
            lenta=segundos > SEGUNDOS_LENTO,
        )

        if _es_desafio_anti_bot(r):
            detalle.update(bloqueo_anti_bot=True, motivo="bloqueo anti-bot")
            return salida

        if r.status_code >= 400:
            detalle["motivo"] = f"HTTP {r.status_code}"
            return salida

        html = r.text
        detalle["tamanio_html"] = len(html)
        sopa = BeautifulSoup(html, "lxml")
        texto_plano = sopa.get_text(" ", strip=True)
        texto_bajo = texto_plano.lower()
        html_bajo = html.lower()

        # --- Measurable signals ---
        detalle["sin_viewport"] = sopa.find("meta", attrs={"name": "viewport"}) is None
        titulo = sopa.title.string.strip() if sopa.title and sopa.title.string else ""
        detalle["titulo"] = titulo[:120]
        detalle["sin_titulo"] = not titulo
        detalle["sin_descripcion"] = sopa.find("meta", attrs={"name": "description"}) is None
        detalle["palabras"] = len(texto_plano.split())
        frases_construccion = [f for f in FRASES_EN_CONSTRUCCION if f in texto_bajo]
        if frases_construccion:
            # "Coming soon" in the footer newsletter is not an under-construction
            # page. The signal counts when the page is thin or when the phrase is
            # in the title/headings; otherwise a long, real website ended up as
            # SIN_WEB because of a stray word in the footer.
            encabezados = " ".join(
                h.get_text(" ", strip=True).lower() for h in sopa.find_all(["h1", "h2", "h3"])
            )
            detalle["en_construccion"] = detalle["palabras"] < PALABRAS_PAGINA_FLACA or any(
                f in titulo.lower() or f in encabezados for f in frases_construccion
            )
        else:
            detalle["en_construccion"] = False
        detalle["dominio_parkeado"] = any(m in html_bajo for m in MARCAS_DOMINIO_PARKEADO)
        detalle["hosting_gratuito"] = es_hosting_gratuito(str(r.url))
        detalle["tienda_cerrada"] = any(f in texto_bajo for f in FRASES_TIENDA_CERRADA) or (
            # Shopify sends every visitor of a store that is not open to /password.
            urlparse(url_final).path.rstrip("/").endswith("/password")
        )

        # --- Age signals ---
        #
        # They run on the SAME html already downloaded: they cost no extra
        # request. This is what separates a 2011 website that technically works
        # fine (the client for the remodeling product) from a modern one. See
        # `antiguedad.py`, including why the threshold is not calibrated.
        detalle.update(senales_de_antiguedad(sopa, html, texto_plano))

        # Little text means a thin page only when the text is all there is. A
        # page built with JavaScript arrives empty and fills itself in the
        # browser; measured on the real base, those were half of the sites
        # reported as "minimal content", including brand new ones.
        detalle["armada_con_js"] = _armada_con_js(sopa, html_bajo, detalle.get("generador"))
        detalle["contenido_minimo"] = len(texto_plano) < 300 and not detalle["armada_con_js"]

        # --- Contact ---
        self._extraer_contacto(sopa, html, texto_plano, salida, pais)

        # If the home page gave no phone or no email, a second request to the
        # contact page is worth it: that is where the real details usually are.
        sin_telefono = not salida["telefono_whatsapp"] and not salida["telefonos_html"]
        if sin_telefono or not salida["emails"]:
            if url_contacto := self._buscar_pagina_contacto(sopa, str(r.url)):
                detalle["visito_pagina_contacto"] = url_contacto
                await self._raspar_pagina_contacto(url_contacto, salida, pais)

        detalle["tiene_whatsapp_en_web"] = salida["telefono_whatsapp"] is not None
        detalle["redes_en_web"] = list(salida["redes"])
        detalle["emails_en_web"] = salida["emails"]
        # The one the lead keeps: the first found, `mailto:` links before text.
        detalle["email_web"] = salida["emails"][0] if salida["emails"] else None
        return salida

    def _extraer_contacto(
        self, sopa: BeautifulSoup, html: str, texto_plano: str, salida: dict, pais: str
    ) -> None:
        """Collects phones, WhatsApp and social networks from an already downloaded page."""
        for a in sopa.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("tel:"):
                salida["telefonos_html"].append(href[4:])
                continue
            tipo, limpia = clasificar_url(href)
            if tipo == "whatsapp":
                if numero := numero_desde_link_whatsapp(limpia, pais):
                    salida["telefono_whatsapp"] = salida["telefono_whatsapp"] or numero
            elif tipo and tipo != "web":
                salida["redes"].setdefault(tipo, limpia)

        # Sweep of the raw HTML: catches wa.me links hidden in JS and JSON-LD.
        if not salida["telefono_whatsapp"]:
            for crudo in PATRON_WHATSAPP.findall(html):
                numero = numero_desde_link_whatsapp(f"wa.me/{crudo}", pais)
                if numero:
                    salida["telefono_whatsapp"] = numero
                    break

        if not salida["telefonos_html"]:
            salida["telefonos_html"] = extraer_telefonos_de_texto(texto_plano, pais)

        # Emails: `mailto:` links first (the owner chose to publish them), then
        # addresses written in the visible text.
        candidatos = [
            a["href"]
            for a in sopa.find_all("a", href=True)
            if a["href"].strip().lower().startswith("mailto:")
        ]
        candidatos += PATRON_EMAIL_EN_TEXTO.findall(texto_plano)
        for crudo in candidatos:
            email = normalizar_email(crudo)
            if (
                email
                and es_email_util(email)
                and not email.endswith(EXTENSIONES_DE_ARCHIVO)
                and email not in salida["emails"]
            ):
                salida["emails"].append(email)

    @staticmethod
    def _buscar_pagina_contacto(sopa: BeautifulSoup, url_base: str) -> str | None:
        for a in sopa.find_all("a", href=True):
            texto = a.get_text(" ", strip=True).lower()
            href = a["href"].lower()
            if any(p in texto or p in href for p in PALABRAS_CONTACTO):
                destino = urljoin(url_base, a["href"])
                if destino.startswith(("http://", "https://")) and destino != url_base:
                    return destino
        return None

    async def _raspar_pagina_contacto(self, url: str, salida: dict, pais: str) -> None:
        try:
            try:
                r = await self._cliente.get(url)
            except Exception as e:  # noqa: BLE001 - same broken certificate as the home page
                if not _es_error_de_certificado(e):
                    raise
                r = await self._cliente_inseguro.get(url)
            if r.status_code >= 400:
                return
            sopa = BeautifulSoup(r.text, "lxml")
            self._extraer_contacto(sopa, r.text, sopa.get_text(" ", strip=True), salida, pais)
        except Exception as e:  # noqa: BLE001 - the contact page is optional
            log.debug("No se pudo leer la página de contacto %s: %s", url, e)

    @staticmethod
    def _diagnosticar(detalle: dict) -> Diagnostico:
        if not detalle.get("tiene_web") or detalle.get("plataforma_ajena"):
            return Diagnostico.SIN_WEB
        if not detalle.get("responde"):
            return Diagnostico.WEB_CAIDA
        # Alive but unreadable: nothing measurable to sell, so it is kept like
        # a sound website instead of being reported as down.
        if detalle.get("bloqueo_anti_bot"):
            return Diagnostico.WEB_OK
        if detalle.get("status", 200) >= 400:
            return Diagnostico.WEB_CAIDA
        # A parked domain, an "under construction" page or a shut-down store
        # is, commercially, exactly the same as having no website.
        if (
            detalle.get("dominio_parkeado")
            or detalle.get("en_construccion")
            or detalle.get("tienda_cerrada")
        ):
            return Diagnostico.SIN_WEB

        problemas = [
            detalle.get("sin_viewport"),  # doesn't work well on mobile
            not detalle.get("https"),  # no padlock: Chrome marks it as not secure
            # Worse than not having HTTPS: having it broken. Chrome puts up a
            # warning screen that has to be skipped on purpose.
            detalle.get("cert_invalido"),
            detalle.get("lenta"),
            detalle.get("contenido_minimo"),
            detalle.get("sin_titulo"),
        ]
        if any(problemas):
            # Technical issues always win, and not for tidiness: an expired
            # certificate or a website that doesn't work on mobile is a problem
            # the owner can check alone in two seconds, while "it's old" is a
            # debatable argument. If both apply, sell the one nobody can dispute.
            return Diagnostico.WEB_DEFICIENTE
        # This is where what used to come out WEB_OK and be written off lands.
        if es_web_vieja(detalle):
            return Diagnostico.WEB_VIEJA
        return Diagnostico.WEB_OK


# The technical reasons are stored raw in the diagnosis (they help debugging),
# but they are translated for people: a "(timeout)" or an
# "(SSLCertVerificationError)" means nothing to a business owner.
MOTIVOS_EN_CRIOLLO = {
    "timeout": "tarda tanto que el navegador se rinde",
    "ConnectError": "el servidor no responde",
    "ConnectTimeout": "el servidor no responde",
    "ReadTimeout": "se queda colgado a mitad de camino",
    "SSLError": "tiene el certificado de seguridad roto",
    "SSLCertVerificationError": "tiene el certificado de seguridad vencido",
    "RemoteProtocolError": "el servidor contesta cualquier cosa",
    "TooManyRedirects": "queda dando vueltas entre redirecciones",
    "UnsupportedProtocol": "la dirección está mal cargada",
}


def redes_verificadas_de(detalle: dict) -> dict[str, str]:
    """A lead's verifiable social networks, taken from the stored detail.

    Leads audited before `redes_verificadas` existed are filtered on the fly,
    so the column doesn't need a migration.
    """
    verificadas = detalle.get("redes_verificadas")
    if isinstance(verificadas, dict):
        return verificadas
    redes = detalle.get("redes")
    if not isinstance(redes, dict):
        return {}
    return filtrar_redes_verificables(redes)


def resumir_problemas(detalle: dict) -> list[str]:
    """Translates the technical detail into sentences a business owner understands.

    `leadhunter ver` shows these instead of the raw JSON.
    """
    problemas: list[str] = []
    if not detalle.get("tiene_web"):
        return problemas
    if not detalle.get("responde"):
        motivo = detalle.get("motivo", "")
        explicacion = MOTIVOS_EN_CRIOLLO.get(motivo)
        problemas.append(f"el sitio no abre: {explicacion}" if explicacion else "el sitio no abre")
        return problemas
    if (status := detalle.get("status", 200)) >= 400:
        problemas.append(f"el sitio devuelve un error {status}")
        return problemas
    if detalle.get("dominio_parkeado"):
        problemas.append("el dominio está parkeado, no hay sitio real")
    if detalle.get("en_construccion"):
        problemas.append("el sitio dice que está en construcción")
    if detalle.get("cert_invalido"):
        problemas.append(
            f"{detalle.get('cert_motivo', 'el certificado no es válido')}, "
            "así que Chrome muestra una pantalla roja de advertencia antes de dejar entrar"
        )
    if detalle.get("sin_viewport"):
        problemas.append("el sitio no está adaptado para celulares")
    if not detalle.get("https") and not detalle.get("cert_invalido"):
        problemas.append("el sitio no tiene HTTPS y el navegador lo marca como no seguro")
    if detalle.get("lenta"):
        problemas.append(f"el sitio tarda {detalle.get('segundos_carga')} segundos en cargar")
    if detalle.get("contenido_minimo"):
        problemas.append("el sitio casi no tiene contenido")
    if detalle.get("sin_titulo"):
        problemas.append("el sitio no tiene título, así que en Google aparece mal")
    elif detalle.get("sin_descripcion"):
        problemas.append("el sitio no tiene descripción para los resultados de Google")
    return problemas
