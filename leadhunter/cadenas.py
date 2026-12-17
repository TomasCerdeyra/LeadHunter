"""Chain and franchise detection.

A Starbucks branch is not going to buy a website from you: digital decisions are
made by a head office that already has a vendor. They are flagged with
`es_cadena` so they can be filtered out of the database, but they are not deleted.

They are detected two ways, because neither is enough on its own:

1. **Known list.** Covers the franchise that shows up only once in your search
   area, which repetition would not catch.
2. **Name repeated in the database.** Covers the local chain that is on no list:
   if "Tea Connection" shows up on three different corners, it is a chain even
   if you have never heard of it.
"""

import re
import unicodedata
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .logging_setup import get_logger
from .models import Lead

log = get_logger(__name__)

# How many branches make a chain. Two can be a shop that moved or a duplicate
# record; three is already a pattern.
MINIMO_SUCURSALES = 3

# Argentine franchises and chains that show up often in these categories.
CADENAS_CONOCIDAS = {
    # Food and drink
    "cafe martinez",
    "starbucks",
    "havanna",
    "bonafide",
    "the coffee store",
    "tostado cafe club",
    "le pain quotidien",
    "tea connection",
    "green eat",
    "mcdonalds",
    "burger king",
    "subway",
    "mostaza",
    "wendys",
    "kentucky",
    "grido",
    "freddo",
    "persicco",
    "un momento",
    "pani",
    "birkin",
    "almacen de pizzas",
    "pizza hut",
    "dean & dennys",
    "kansas",
    # Other categories
    "megatlon",
    "sportclub",
    "always",
    "just fit",
    "smart fit",
    "farmacity",
    "dr ahorro",
    "farmacias del pueblo",
    "pet shop garden",
    "puppis",
    "opticas lutz ferrando",
    "optica avenida",
    "remax",
    "century 21",
    "tizado",
}


def normalizar_nombre(nombre: str) -> str:
    """Lowercases, strips accents and punctuation, collapses whitespace.

    'Café Martínez - Palermo' and 'CAFE MARTINEZ' must come out the same.
    """
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFD", nombre) if unicodedata.category(c) != "Mn"
    )
    limpio = re.sub(r"[^\w\s]", " ", sin_acentos.lower())
    # Branch suffixes that are not part of the brand name.
    limpio = re.sub(
        r"\b(sucursal|suc|local|filial|palermo|belgrano|recoleta|centro|shopping|"
        r"\d+)\b",
        " ",
        limpio,
    )
    return " ".join(limpio.split())


def es_cadena_conocida(nombre: str) -> bool:
    """True if the name matches a franchise on the list.

    Matching is by **whole words**, not by bare substring. The previous version
    checked `c in normalizado`, which made "pani" (the chain) match "valido
    galletitas y panificados": an independent bakery got discarded as if it were
    a franchise. A false positive here costs a real client, so it is better to
    err the other way.
    """
    normalizado = normalizar_nombre(nombre)
    if not normalizado:
        return False
    palabras = normalizado.split()
    for cadena in CADENAS_CONOCIDAS:
        objetivo = cadena.split()
        # The brand has to appear as a sequence of whole words.
        if any(
            palabras[i : i + len(objetivo)] == objetivo
            for i in range(len(palabras) - len(objetivo) + 1)
        ):
            return True
    return False


def detectar_cadenas(s: Session) -> int:
    """Flags every lead that is a chain. Returns how many it flagged.

    It runs over the whole database and not just the latest batch, because
    branches of the same chain show up in different runs: the second branch of
    something can arrive weeks after the first.
    """
    leads = list(s.scalars(select(Lead).where(Lead.nombre.is_not(None))))

    # Branches are counted WITHIN each city, not across the whole database.
    # Generic names repeat between towns with no chain behind them: three
    # "Farmacia San Juan" in three different cities are three independent
    # businesses, and flagging them as a franchise throws away three good leads.
    # Three shops with the same name in the SAME city is a pattern.
    sucursales_por_ciudad: dict[tuple[str, str], set[str]] = defaultdict(set)
    por_nombre: dict[str, list[Lead]] = defaultdict(list)
    for lead in leads:
        normalizado = normalizar_nombre(lead.nombre or "")
        por_nombre[normalizado].append(lead)
        sucursales_por_ciudad[(normalizado, lead.ciudad)].add(lead.place_id)

    marcados = 0
    for normalizado, grupo in por_nombre.items():
        if not normalizado:
            continue
        conocida = es_cadena_conocida(normalizado)
        for lead in grupo:
            # Distinct place_ids are counted, not rows: the same shop brought in
            # by two providers does not make it a chain.
            sucursales = len(sucursales_por_ciudad[(normalizado, lead.ciudad)])
            es_cadena = conocida or sucursales >= MINIMO_SUCURSALES
            if lead.es_cadena != es_cadena:
                lead.es_cadena = es_cadena
                if es_cadena:
                    marcados += 1

    if marcados:
        log.info("Marcados %d leads como cadena o franquicia", marcados)
    return marcados
