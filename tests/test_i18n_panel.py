"""The panel speaks Spanish and English through i18next (S1-S3).

The translations live in `static/locales/{es,en}.json`; the panel only holds
keys. These tests keep both files in step with each other and with the panel,
so a key added in one place and forgotten in another fails here instead of
showing a raw key on screen.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter.config import RAIZ
from leadhunter.models import Base
from leadhunter.web import crear_app

WEB = RAIZ / "leadhunter" / "web"
LOCALES = WEB / "static" / "locales"
SUFIJOS_PLURAL = ("_zero", "_one", "_two", "_few", "_many", "_other")


def _locale(idioma: str) -> dict:
    return json.loads((LOCALES / f"{idioma}.json").read_text(encoding="utf-8"))


def _aplanar(d: dict, prefijo: str = "") -> dict[str, str]:
    plano = {}
    for clave, valor in d.items():
        ruta = f"{prefijo}{clave}"
        if isinstance(valor, dict):
            plano.update(_aplanar(valor, f"{ruta}."))
        else:
            plano[ruta] = valor
    return plano


def _html() -> str:
    return (WEB / "panel.html").read_text(encoding="utf-8")


def _claves_usadas(html: str, espacios: list[str]) -> set[str]:
    """Every key the panel asks for: `t('...')`, `data-i18n*="..."`, and the
    single-quoted literals that start with a namespace (`'leads.x'`), which is
    how the code tables (diagnoses, signals, marks) name their keys."""
    usadas = set(re.findall(r"\bt\(\s*'([^']+)'", html))
    usadas |= set(re.findall(r'data-i18n(?:-[a-z-]+)?="([^"]+)"', html))
    if espacios:
        ns = "|".join(map(re.escape, espacios))
        usadas |= set(re.findall(rf"'((?:{ns})\.[A-Za-z0-9_.]+)'", html))
    return usadas


def _existe(clave: str, plano: dict[str, str]) -> bool:
    return clave in plano or any(f"{clave}{s}" in plano for s in SUFIJOS_PLURAL)


@pytest.fixture
def cliente(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    return TestClient(crear_app())


def test_los_dos_idiomas_tienen_exactamente_las_mismas_claves():
    es, en = _aplanar(_locale("es")), _aplanar(_locale("en"))
    assert set(es) - set(en) == set(), "keys missing in en.json"
    assert set(en) - set(es) == set(), "keys missing in es.json"


def test_ninguna_traduccion_esta_vacia():
    for idioma in ("es", "en"):
        for clave, valor in _aplanar(_locale(idioma)).items():
            assert isinstance(valor, str) and valor.strip(), f"{idioma}.json: {clave} is empty"


def test_cada_clave_que_usa_el_panel_existe_en_los_dos_idiomas():
    es, en = _aplanar(_locale("es")), _aplanar(_locale("en"))
    usadas = _claves_usadas(_html(), list(_locale("es")))

    assert len(usadas) > 100, "the panel's texts go through i18next keys"
    for clave in sorted(usadas):
        assert _existe(clave, es), f"es.json has no {clave}"
        assert _existe(clave, en), f"en.json has no {clave}"


def test_los_plurales_tienen_singular_y_plural():
    for idioma in ("es", "en"):
        plano = _aplanar(_locale(idioma))
        for clave in plano:
            if clave.endswith("_one"):
                assert f"{clave[:-4]}_other" in plano, f"{idioma}: {clave} without _other"
            if clave.endswith("_other"):
                assert f"{clave[:-6]}_one" in plano, f"{idioma}: {clave} without _one"


def test_el_panel_no_arma_plurales_a_mano():
    """S2: plurals go through i18next (`_one`/`_other`), not `n === 1 ? '' : 's'`."""
    html = _html()
    assert "=== 1 ? ''" not in html
    assert "=== 1 ? 'reseña'" not in html


@pytest.mark.parametrize(
    "texto",
    [
        "Barrer una ciudad",
        "Ocultar contactados",
        "Se terminaron las cargas gratuitas del mapa",
        "Reseña en el último año",
        "Marcado como contactado",
        "Volver a lo recomendado",
    ],
)
def test_los_textos_del_panel_viven_en_los_archivos_de_idioma(texto):
    """The Spanish copy moved to es.json; the panel keeps only keys."""
    assert texto not in _html()
    assert texto in set(_aplanar(_locale("es")).values())


def test_el_ingles_dice_lead_y_no_prospecto():
    """S3: natural product English, not a word-for-word copy."""
    # Without the markup: links point at the pages' ids (`#barrido`).
    en = re.sub(r"<[^>]+>", "", " ".join(_aplanar(_locale("en")).values())).lower()
    for calco in ("prospect ", "prospects", "rubro", "barrid"):
        assert calco not in en
    assert "lead" in en and "sweep" in en and "categor" in en


def test_el_panel_carga_i18next_de_la_carpeta_static():
    html = _html()
    assert '<script src="/static/vendor/i18next.min.js"></script>' in html
    assert "/static/locales/" in html
    assert "fallbackLng: 'es'" in html


def test_los_archivos_de_idioma_se_sirven(cliente):
    for idioma in ("es", "en"):
        r = cliente.get(f"/static/locales/{idioma}.json")
        assert r.status_code == 200
        assert r.json() == _locale(idioma)
    assert cliente.get("/static/vendor/i18next.min.js").status_code == 200


def test_api_manda_el_idioma_elegido_en_cada_pedido():
    """S4: the server answers in the panel's language."""
    html = _html()
    cuerpo = re.search(r"async function api\([^)]*\) \{(.*?)\n\}\n", html, re.S).group(1)
    assert "'Accept-Language': idioma()" in cuerpo


def test_el_idioma_se_elige_en_la_cabecera_y_se_recuerda():
    html = _html()
    cabecera = html[html.index("<header>") : html.index("</header>")]
    assert 'id="botonIdioma"' in cabecera
    assert "localStorage.setItem('idioma'" in html
    assert "navigator.language" in html
    assert "document.documentElement.lang" in html


def test_los_numeros_y_nombres_siguen_el_idioma():
    """Formatting follows the language; the weekday matching stays en-US logic."""
    html = _html()
    assert "toLocaleString('es-AR'" not in html
    assert "localeCompare(b.etiqueta, 'es')" not in html
    assert "Intl.DisplayNames(['es']" not in html
    assert "new Intl.DateTimeFormat('en-US'" in html
