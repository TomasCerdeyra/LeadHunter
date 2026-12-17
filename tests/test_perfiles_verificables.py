"""Tests of which social profile can be named in a message and which cannot.

The cost of getting it wrong is asymmetric, so the criterion is conservative.
If a real profile is discarded, the lead is still a lead: it is treated as
SIN_WEB and the message says it has no website, which is true anyway. If a fake
one is accepted, the message tells the owner something that did not happen
("vi que tenés Facebook") and that lead is burned.
"""

import pytest

from leadhunter.prospeccion.urls import filtrar_redes_verificables, perfil_verificable

# --- Facebook: the case that started it all -------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/112066291129933",
        "https://facebook.com/957621484428914/",
        "https://www.facebook.com/profile.php?id=100063",
        "https://www.facebook.com/",
        "https://www.facebook.com",
    ],
)
def test_el_facebook_sin_nombre_no_se_puede_nombrar(url: str):
    assert not perfil_verificable("facebook", url)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.facebook.com/EsteticaCorpoBeloLP",
        # Meta appends the id to the end of the name; there is still a name.
        "https://www.facebook.com/Estilo-Urbano-Unisex-101122852445606/",
    ],
)
def test_el_facebook_con_nombre_si(url: str):
    assert perfil_verificable("facebook", url)


# --- The other networks ---------------------------------------------------


def test_instagram_con_usuario_cuenta():
    assert perfil_verificable("instagram", "https://www.instagram.com/pausa.ritualfacial/")


def test_instagram_sin_usuario_no_cuenta():
    assert not perfil_verificable("instagram", "https://instagram.com/")


def test_linktree_cuenta():
    """Nobody ends up with a Linktree without creating it on purpose."""
    assert perfil_verificable("linktree", "https://linktr.ee/EsteticaCorpoBeloLP")


@pytest.mark.parametrize(
    "tipo,url",
    [
        # WhatsApp is a contact channel, not online presence: the auditor already
        # handles it on its own and it is not something "shown" to anyone.
        ("whatsapp", "https://wa.me/5492211234567"),
        ("marketplace", "https://mercadolibre.com.ar/algo"),
        ("web", "https://gimnasioolimpo.com.ar"),
    ],
)
def test_lo_que_no_es_presencia_social_no_cuenta(tipo: str, url: str):
    assert not perfil_verificable(tipo, url)


# --- The full filter ------------------------------------------------------


def test_filtrar_deja_solo_lo_nombrable():
    redes = {
        "facebook": "https://www.facebook.com/112066291129933",
        "instagram": "https://www.instagram.com/griffintraining__/",
    }
    assert filtrar_redes_verificables(redes) == {
        "instagram": "https://www.instagram.com/griffintraining__/"
    }


def test_filtrar_sin_redes_no_explota():
    assert filtrar_redes_verificables({}) == {}
