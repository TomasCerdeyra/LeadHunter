"""Signals that a site is old, measured on the HTML that was already downloaded.

The same rule as in `auditor.py` applies: **every finding has to be measurable**.
"Outdated design" is an aesthetic judgment a script cannot make and that nobody
can defend in front of the client afterwards. "The footer says © 2011", "it
loads jQuery 1.7", "the layout uses nested tables" and "it serves a .swf" are
facts anyone can check by opening the source code in front of the owner.

None of these signals is enough on its own, which is why this is a score and not
a list of "if this shows up, it's old": a new hand-made site may lack Open Graph,
a modern CMS may spit out a table, and a plugin may drag an old jQuery into a
site built this year.

**The weights are NOT calibrated against data, unlike those in `puntaje.py`.**
Those come from measuring 14,266 real places; these come from reasoning about
when each technology stopped existing. The date of death is a hard fact (Adobe
shut Flash down on 2020-12-31, jQuery 3 came out in June 2016, FrontPage was
discontinued in 2006), but how much each one weighs in making an owner want to
remodel their site is something nobody has measured yet. That is why the
detail records which signal fired and with how many points: without that trail,
recalibrating means downloading the HTML for the whole database again.
"""

import re
from datetime import UTC, datetime

from bs4 import BeautifulSoup

# How much each signal adds. The 3-point ones are technologies you can no longer
# use even if you wanted to; the 2-point ones, things a new site can have by
# accident; the 1-point ones, absences that a simple site also explains.
PESOS_ANTIGUEDAD: dict[str, int] = {
    # Adobe shut Flash down on 2020-12-31 and browsers removed it. A .swf
    # served today is seen by nobody: the page hasn't been touched since then.
    "flash": 3,
    # <frameset> was dropped from the standard in HTML5 (2014) and no tool has
    # generated it in twenty years.
    "frames": 3,
    # The generator declares the tool the site was built with, and these no
    # longer exist: there is no way the site is recent.
    "generador_discontinuado": 3,
    # The CMS still exists, but the installed version is several majors behind.
    "cms_viejo": 2,
    # jQuery 3 came out in June 2016. A 1.x or 2.x predates that.
    "jquery_viejo": 2,
    # The HTML5 doctype (`<!doctype html>`) dates from 2008 and every tool has
    # emitted it since ~2011. An XHTML 1.0 Transitional is older.
    "doctype_viejo": 2,
    # Nested tables or tables with layout attributes: how pages were laid out before CSS.
    "tablas_de_maquetacion": 2,
    # <font>, <center>, bgcolor, <marquee>: presentational HTML, obsolete in
    # HTML5.
    "html_de_presentacion": 2,
    # The footer got stuck five or more years ago. It doesn't prove the site is
    # old (it proves nobody edits it), which for the product is the same thing.
    "copyright_viejo": 2,
    "copyright_desactualizado": 1,
    # Open Graph dates from 2010 and any theme adds it today, but a modern,
    # minimal site may lack it. It is the weakest signal of all.
    "sin_open_graph": 1,
}

# Threshold and minimum number of signals. NOT calibrated: a conservative bet.
#
# Four points is, in practice, "two strong signals" or "one strong plus one
# weak". The minimum of two distinct signals matters more than the number: it
# is what keeps a single false positive (a table that really was data, an old
# jQuery dragged in by a plugin) from sending a client to the wrong
# segment.
#
# It is chosen to err on the side of caution. The cost of a false positive is
# telling someone who rebuilt their site last year "your site is old", which
# burns the contact for good; the cost of a false negative is a lead that stays
# where it already was, losing nothing, because WEB_OK leads have been kept
# whole since Phase 0. The two errors don't cost the same, so the threshold has
# no reason to sit in the middle.
UMBRAL_WEB_VIEJA = 4
MINIMO_DE_SENIALES = 2

# Copyright age, in years, for each of the two tiers. Five years is two
# redesigns away; two is "nobody touched it last year", which happens even on
# maintained sites.
ANIOS_COPYRIGHT_VIEJO = 5
ANIOS_COPYRIGHT_DESACTUALIZADO = 2

# Tools that no longer exist. If the site declares one of these, it cannot have
# been built recently: there is nowhere to buy them and nothing to open them with.
GENERADORES_DISCONTINUADOS = (
    "frontpage",  # Microsoft discontinued it in 2006
    "dreamweaver",  # only signs when the site was hand-built with the tool
    "adobe muse",  # Adobe retired it in 2020
    "golive",  # replaced by Muse, which also died
    "netobjects",
    "namo webeditor",
    "pagemill",
    "homesite",
    "microsoft word",  # "Save as web page": 1998-era HTML
    "microsoft publisher",
    "iweb",  # Apple discontinued it in 2011
    "kompozer",
    "nvu",
    "web page maker",
    "arachnophilia",
)

# CMSs that are still alive: the name is not enough here, the version matters.
# The minimum major is the first one still supported or released in recent
# years; below that, the site has gone without updates for a long time.
#
# Watch out for Joomla: its generator ("Joomla! - Open Source Content Management")
# almost never includes a version, and in that case nothing is flagged. That is
# on purpose: Joomla 5 is from 2023, and penalizing the bare name would fill the
# segment with false positives.
VERSION_MINIMA_DE_CMS: dict[str, int] = {
    "wordpress": 5,  # 5.0 is from December 2018
    "joomla": 4,  # 4.0 is from August 2021
    "drupal": 8,  # 8 is from 2015; 6 and 7 are from 2008 and 2011
    "typo3": 9,
    "prestashop": 8,
    "concrete5": 9,
    "dotnetnuke": 9,
}

# Flash markers in the raw HTML. The CLSID is the one Internet Explorer used to
# instantiate the plugin, and it appears in every <object> generated by Adobe's
# tool.
MARCAS_DE_FLASH = (
    ".swf",
    "application/x-shockwave-flash",
    "d27cdb6e-ae6d-11cf-96b8-444553540000",
    "macromedia.com/go/getflashplayer",
)

# Presentational HTML: what was used for formatting before CSS was universal.
# All of this is obsolete in HTML5.
PATRON_HTML_DE_PRESENTACION = re.compile(
    r"<font[\s>]|<center[\s>]|<marquee[\s>]|<blink[\s>]|\sbgcolor\s*=", re.IGNORECASE
)

# `<frame ` but not `<iframe `: the iframe is still valid and any site uses it to
# embed a map or a video. The `<` right before it is what tells them
# apart.
PATRON_FRAMES = re.compile(r"<frameset[\s>]|<frame[\s>]", re.IGNORECASE)

# The jQuery version shows up in the file name ("jquery-1.7.2.min.js") or in the
# CDN path (".../libs/jquery/1.4.2/jquery.min.js"). Both forms have the number
# attached to the name with a separator in between.
PATRON_JQUERY = re.compile(r"jquery[.\-/_]?v?(\d+)\.(\d+)", re.IGNORECASE)

# jQuery 3.0 came out in June 2016. Everything before it is older.
MAYOR_MINIMA_JQUERY = 3

# The footer year. A range ("© 2008-2012") is accepted and the second number is
# taken, since it says until when the site was touched.
PATRON_COPYRIGHT = re.compile(
    r"(?:©|&copy;|\(c\)|copyright)[^\d]{0,20}(19\d{2}|20\d{2})"
    r"(?:\s*[-–—/a-z]{1,4}\s*(19\d{2}|20\d{2}))?",
    re.IGNORECASE,
)

# Attributes used to lay out a table. None of them has anything to do with data.
ATRIBUTOS_DE_LAYOUT = ("cellpadding", "cellspacing", "border", "bgcolor", "background")


def _generador(sopa: BeautifulSoup) -> str:
    """What `<meta name="generator">` declares, or an empty string.

    The `name` is matched with a regex because parsers keep the case of the
    attribute *value*, and some old sites write `name="Generator"`.
    """
    etiqueta = sopa.find("meta", attrs={"name": re.compile(r"^generator$", re.IGNORECASE)})
    if etiqueta is None:
        return ""
    return str(etiqueta.get("content") or "").strip()


def _cms_desactualizado(generador: str) -> bool:
    """True if the generator names a living CMS at an old major version."""
    bajo = generador.lower()
    for nombre, mayor_minima in VERSION_MINIMA_DE_CMS.items():
        if nombre not in bajo:
            continue
        # `\D{0,3}` covers the space and things like "WordPress v4.9" or "Drupal 7".
        m = re.search(rf"{re.escape(nombre)}\D{{0,3}}(\d+)", bajo)
        if m and int(m.group(1)) < mayor_minima:
            return True
    return False


def _jquery_viejo(html: str) -> str | None:
    """The oldest jQuery version the page loads, if it is older than 3.

    It returns the version rather than a boolean because that is what goes into
    the detail: "loads jQuery 1.7.2" is a verifiable finding, while
    "jquery_viejo: true" is useless to anyone reviewing the criterion later.
    """
    for mayor, menor in PATRON_JQUERY.findall(html):
        if int(mayor) < MAYOR_MINIMA_JQUERY:
            return f"{mayor}.{menor}"
    return None


def _doctype_viejo(html: str) -> bool:
    """True if it declares a doctype other than HTML5's.

    A missing doctype does NOT count: it happens in fragments, in JS-generated
    sites and in badly built new pages. What says something is explicitly
    declaring XHTML 1.0 or HTML 4.01.
    """
    m = re.search(r"<!doctype\s+([^>]*)>", html, re.IGNORECASE)
    if m is None:
        return False
    return " ".join(m.group(1).split()).lower() != "html"


def _tablas_de_maquetacion(sopa: BeautifulSoup) -> bool:
    """True if at least one table is there to lay out the page.

    Two criteria, both conservative:

    1. A table inside another one. Nobody nests data tables; they were nested
       to build columns before CSS could do that.
    2. A table with no `<th>` and with layout attributes. The `<th>` is what
       marks a real data table, and `cellpadding`/`bgcolor` have nothing to do
       with data.
    """
    for tabla in sopa.find_all("table"):
        if tabla.find("table") is not None:
            return True
        if tabla.find("th") is None and any(tabla.has_attr(a) for a in ATRIBUTOS_DE_LAYOUT):
            return True
    return False


def _anio_de_copyright(texto_plano: str) -> int | None:
    """The most recent year attached to a copyright notice.

    The maximum is taken, not the first one: some sites carry a "© 2009" from a
    template and have the real year further down. The newest one best describes
    when the page was last touched, and it is also the criterion that leaves
    the fewest false positives.
    """
    anios: list[int] = []
    for inicio, fin in PATRON_COPYRIGHT.findall(texto_plano):
        anios.extend(int(a) for a in (inicio, fin) if a)
    return max(anios) if anios else None


def _sin_open_graph(sopa: BeautifulSoup) -> bool:
    """True if there is neither `og:title` nor `og:image`.

    Both `property` and `name` are checked because both forms are in the wild:
    the standard uses `property`, but a great many themes write `name` and
    scrapers accept it anyway.
    """
    patron = re.compile(r"^og:(title|image)$", re.IGNORECASE)
    for atributo in ("property", "name"):
        if sopa.find("meta", attrs={atributo: patron}) is not None:
            return False
    return True


def senales_de_antiguedad(sopa: BeautifulSoup, html: str, texto_plano: str) -> dict:
    """Everything the already-downloaded HTML says about the site's age.

    It costs no extra request: it runs on the same response the auditor uses
    for the rest of the diagnosis.

    Returns keys ready to merge into `detalle_diagnostico`, with the signals as a
    `name -> points` dict rather than a list. The weight is recorded next to the
    finding on purpose: when the weights are recalibrated with real data, we
    will need to know which numbers decided each old case in order to compare,
    and that cannot be rebuilt afterwards.
    """
    html_bajo = html.lower()
    senales: dict[str, int] = {}
    extra: dict = {}

    if any(m in html_bajo for m in MARCAS_DE_FLASH):
        senales["flash"] = PESOS_ANTIGUEDAD["flash"]
    if PATRON_FRAMES.search(html):
        senales["frames"] = PESOS_ANTIGUEDAD["frames"]
    if _doctype_viejo(html):
        senales["doctype_viejo"] = PESOS_ANTIGUEDAD["doctype_viejo"]
    if PATRON_HTML_DE_PRESENTACION.search(html):
        senales["html_de_presentacion"] = PESOS_ANTIGUEDAD["html_de_presentacion"]
    if _tablas_de_maquetacion(sopa):
        senales["tablas_de_maquetacion"] = PESOS_ANTIGUEDAD["tablas_de_maquetacion"]
    if _sin_open_graph(sopa):
        senales["sin_open_graph"] = PESOS_ANTIGUEDAD["sin_open_graph"]

    if version := _jquery_viejo(html):
        senales["jquery_viejo"] = PESOS_ANTIGUEDAD["jquery_viejo"]
        extra["jquery_version"] = version

    if generador := _generador(sopa):
        extra["generador"] = generador[:120]
        bajo = generador.lower()
        if any(g in bajo for g in GENERADORES_DISCONTINUADOS):
            senales["generador_discontinuado"] = PESOS_ANTIGUEDAD["generador_discontinuado"]
        elif _cms_desactualizado(generador):
            senales["cms_viejo"] = PESOS_ANTIGUEDAD["cms_viejo"]

    if (anio := _anio_de_copyright(texto_plano)) is not None:
        extra["anio_copyright"] = anio
        atraso = datetime.now(UTC).year - anio
        if atraso >= ANIOS_COPYRIGHT_VIEJO:
            senales["copyright_viejo"] = PESOS_ANTIGUEDAD["copyright_viejo"]
        elif atraso >= ANIOS_COPYRIGHT_DESACTUALIZADO:
            senales["copyright_desactualizado"] = PESOS_ANTIGUEDAD["copyright_desactualizado"]

    return {
        "senales_antiguedad": senales,
        "puntaje_antiguedad": sum(senales.values()),
        **extra,
    }


def es_web_vieja(detalle: dict) -> bool:
    """Verdict computed from the detail already stored.

    It reads from the detail rather than from the BeautifulSoup objects so that
    `reparar.py` can recompute the criterion on what is in the database without
    parsing again, and so that changing the threshold doesn't require touching
    the auditor.
    """
    senales = detalle.get("senales_antiguedad")
    if not isinstance(senales, dict) or len(senales) < MINIMO_DE_SENIALES:
        return False
    puntaje = detalle.get("puntaje_antiguedad")
    if not isinstance(puntaje, int):  # old details, from before this phase
        puntaje = sum(v for v in senales.values() if isinstance(v, int))
    return puntaje >= UMBRAL_WEB_VIEJA
