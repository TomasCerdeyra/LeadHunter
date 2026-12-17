"""Normalizing Argentine phone numbers to E.164, which is trickier than it looks.

The formats you will find in real life for the SAME number:

    0221 15-4123456      (national with 0 and 15)
    221 4123456          (no prefixes)
    +54 221 15 4123456   (international with 15, technically malformed)
    +54 9 221 4123456    (the correct form)
    (0221) 412-3456      (landline)

WhatsApp only accepts the `549` + area + number format, without the 0 and the 15.
Hand-rolling this with regexes is a bug factory, so we use libphonenumber (the
same library Google uses) via `phonenumbers`.
"""

import re

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberType

from ..logging_setup import get_logger

log = get_logger(__name__)

TIPOS_MOVILES = {
    PhoneNumberType.MOBILE,
    PhoneNumberType.FIXED_LINE_OR_MOBILE,
}

# Numbers that show up on websites but don't belong to any particular business:
# 0800/0810 (chains' toll-free lines) and 0600 (premium).
#
# WARNING: do not add "+54911" here. It looks like the 911 emergency number, but
# it is the prefix of EVERY Buenos Aires mobile (+54 9 11 ...), which are most of
# the country's leads. Having it in this list silently discarded almost everything.
PREFIJOS_INUTILES = ("+54800", "+54810", "+54600")


def normalizar_telefono(crudo: str, pais: str = "AR") -> tuple[str, bool] | None:
    """Returns (numero_e164, es_movil), or None if the number is unusable.

    `es_movil` matters because a mobile almost certainly has WhatsApp and a
    landline almost certainly doesn't (except WhatsApp Business, which exists but
    is a minority).
    """
    if not crudo:
        return None

    texto = crudo.strip()
    try:
        numero = phonenumbers.parse(texto, pais)
    except NumberParseException:
        return None

    if not phonenumbers.is_valid_number(numero):
        # Typical Argentine case: "+54 221 15 4123456" with the 15 inside, which
        # libphonenumber rejects. Strip the 15 and retry.
        limpio = re.sub(r"(?<=\d)\s*15\s*(?=\d)", "", texto, count=1)
        if limpio != texto:
            try:
                numero = phonenumbers.parse(limpio, pais)
            except NumberParseException:
                return None
        if not phonenumbers.is_valid_number(numero):
            return None

    e164 = phonenumbers.format_number(numero, phonenumbers.PhoneNumberFormat.E164)
    if any(e164.startswith(p) for p in PREFIJOS_INUTILES):
        return None

    tipo = phonenumbers.number_type(numero)
    es_movil = tipo in TIPOS_MOVILES or _celular_sin_9_en_area_de_4(numero, pais)

    # Argentina: mobiles in E.164 carry a 9 after the +54. If libphonenumber
    # flagged it as mobile but didn't add the 9, we add it; without it the
    # wa.me link doesn't open the chat.
    if es_movil and pais == "AR" and e164.startswith("+54") and not e164.startswith("+549"):
        e164 = "+549" + e164[3:]

    return e164, es_movil


def _celular_sin_9_en_area_de_4(numero: phonenumbers.PhoneNumber, pais: str) -> bool:
    """True for an AR number without the 9 whose 4-digit area leaves a local number not starting with 4.

    Google writes mobiles without the 9, so libphonenumber calls them FIXED_LINE.
    In 4-digit areas (San Pedro and Baradero are 3329) the local number has 6
    digits and landlines start with 4 (San Pedro 43x/44x, Baradero 48x); any
    other first digit is a mobile. Shorter areas are left alone: in La Plata or
    Buenos Aires a mobile can start with 4 or 5 too.
    """
    if pais != "AR" or numero.country_code != 54:
        return False
    nsn = phonenumbers.national_significant_number(numero)
    if nsn.startswith("9"):
        return False
    largo_area = phonenumbers.length_of_geographical_area_code(numero)
    local = nsn[largo_area:]
    return largo_area == 4 and len(local) == 6 and not local.startswith("4")


def extraer_telefonos_de_texto(texto: str, pais: str = "AR", limite: int = 10) -> list[str]:
    """Extracts every valid phone number from a block of text (HTML already cleaned).

    It uses libphonenumber's matcher instead of a home-made regex: it recognizes
    real-world formats without having to enumerate them.
    """
    encontrados: list[str] = []
    vistos: set[str] = set()

    for match in phonenumbers.PhoneNumberMatcher(texto, pais):
        resultado = normalizar_telefono(
            phonenumbers.format_number(match.number, phonenumbers.PhoneNumberFormat.E164),
            pais,
        )
        if resultado is None:
            continue
        e164, _ = resultado
        if e164 not in vistos:
            vistos.add(e164)
            encontrados.append(e164)
        if len(encontrados) >= limite:
            break

    return encontrados


def es_ambiguo_ar(e164: str) -> bool:
    """True if it is an Argentine number for which we CANNOT tell whether it is a mobile.

    In Argentina the only thing that tells a mobile from a landline in E.164 is
    the 9 after the +54. A number stored as `+542214774870` can be either, and
    there is no way to find out: libphonenumber calls it FIXED_LINE because the 9
    is missing, but if you add it you get a valid mobile.

    And this is not a rare case: in Overture Maps, 160 of 190 gym phone numbers
    in La Plata come like this. Treating them as landlines effectively discarded
    84% of the leads.
    """
    return e164.startswith("+54") and not e164.startswith("+549")


def variante_whatsapp(e164: str, pais: str = "AR") -> str:
    """The form of the number worth trying for the WhatsApp link.

    When in doubt, assume mobile: a business that answers on WhatsApp does so
    from a mobile phone. If it wasn't one, WhatsApp says the number doesn't
    exist and the cost was one tap on the screen.
    """
    if pais == "AR" and es_ambiguo_ar(e164):
        return "+549" + e164[3:]
    return e164


def numero_desde_link_whatsapp(url: str, pais: str = "AR") -> str | None:
    """Extracts the number from a wa.me / api.whatsapp.com link.

    It is the most reliable phone source there is for this project: if the
    business published that link, that number has WhatsApp for sure.
    """
    m = re.search(r"(?:wa\.me/|phone=)(\+?\d[\d\s\-]{6,})", url)
    if not m:
        return None
    crudo = re.sub(r"[\s\-]", "", m.group(1))
    if not crudo.startswith("+"):
        crudo = "+" + crudo
    resultado = normalizar_telefono(crudo, pais)
    return resultado[0] if resultado else None


def pais_del_telefono(telefono: str | None) -> str | None:
    """The country of a number written with its +code ("+598 ..." -> "UY").

    Google gives every phone that way, so a business carries its own country
    even when the program was told none. None for a national number.
    """
    if not telefono or not telefono.strip().startswith("+"):
        return None
    try:
        region = phonenumbers.region_code_for_number(phonenumbers.parse(telefono, None))
    except NumberParseException:
        return None
    return region if region and region != "ZZ" else None
