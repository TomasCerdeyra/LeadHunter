"""Decides, from the Overture category, whether a business is a lead and which rubro.

**Why this file exists.** The first version searched by rubro: one query for
each of the 15 in the catalog. Measured in La Plata, that turned out to be the
opposite of what pays off:

    1 rubro (gyms)               223 results
    all 15 rubros together     3,709 results
    EVERYTHING, unfiltered    12,744 results   ← at the same cost

What is expensive in Overture is downloading the piece of map; once it is
downloaded, filtering by category costs nothing. Searching 15 rubros separately
meant downloading the same city 15 times. Worse: of the businesses that are
actually useful (with a phone and no website), the 15 rubros saw **38%** in La
Plata, 32% in Baradero, 30% in San Pedro.

Among what was being missed were the best categories in the listing: butchers
(79% without a website), grocery stores (84%), barbershops (72%), bars (72%).

So now the whole zone is swept and the rubro is **assigned** afterwards. What
filters is not a whitelist of rubros but this blacklist: whatever will never
buy a website from a freelance developer.
"""

import re
import unicodedata

from .rubros import RUBROS

# Things Overture calls "places" that are not possible clients. They are filtered
# in the SQL query itself so they never even reach the database: they are ~8,000
# of La Plata's 12,744 places, and storing them would fill Supabase with noise.
#
# The criterion is not "it is not a business" but "it doesn't buy a website from
# a freelancer": a public hospital and a school exist and have money, but they
# don't hire that way. A bank branch doesn't decide anything locally either.
NO_SON_LEADS = [
    # Institutions and government
    "school",
    "college",
    "university",
    "hospital",
    "government",
    "public_and",
    "non_profit",
    "embassy",
    "courthouse",
    "police",
    "fire_station",
    "post_office",
    "library",
    "prison",
    # Religion and community
    "church",
    "cathedral",
    "mosque",
    "synagogue",
    "temple",
    "cemetery",
    "funeral",
    # Infrastructure and places with no owner
    "atm",
    "bank",
    "parking",
    "airport",
    "bus_",
    "train_",
    "subway",
    "gas_station",
    "toll",
    "bridge",
    "monument",
    "landmark",
    "park",
    "plaza",
    "beach",
    "lake",
    "river",
    "mountain",
    "forest",
    "island",
    "neighborhood",
    "region",
    "utility",
    "power_",
    "water_",
    "waste_",
    # Chains and formats where the website is never the branch's decision
    "shopping_center",
    "department_store",
    "chain",
    "franchise",
]


def clausula_sql_excluir(columna: str = "categories.primary") -> str:
    """The `NOT (...)` that drops the junk before it reaches the database.

    It goes in the query and not in Python on purpose: filtering here means not
    fetching or storing ~8,000 rows per city that would be discarded anyway.
    """
    condiciones = " OR ".join(f"lower({columna}) LIKE '%{p}%'" for p in NO_SON_LEADS)
    return f"NOT ({condiciones})"


def _indice_inverso() -> dict[str, str]:
    """Overture category → rubro key.

    Built by inverting the catalog instead of maintaining a second table by
    hand: adding a new rubro with its `cats_overture` is enough for the
    classifier to recognize it.
    """
    indice: dict[str, str] = {}
    for rubro in RUBROS.values():
        for cat in rubro.cats_overture:
            indice.setdefault(cat.lower(), rubro.clave)
    return indice


_INDICE = _indice_inverso()


def es_lead(categoria: str | None) -> bool:
    """False if the category is on the blacklist.

    No category is accepted: Overture leaves the field empty quite often and
    discarding on that basis would throw away real businesses. The audit will
    filter it later if it has no way to be contacted.
    """
    if not categoria:
        return True
    cat = categoria.lower()
    return not any(p in cat for p in NO_SON_LEADS)


# Google types that say nothing about the business. Measured in San Pedro
# (2026-12-03): 285 of 972 leads had one of these as primary type, and 236 of
# them had no specific type in `types` either; only the name tells what they are.
TIPOS_GENERICOS = frozenset(
    {
        "store",
        "service",
        "point_of_interest",
        "establishment",
        "food_store",
        "food",
        "health",
    }
)

# Name stem -> rubro, for leads whose Google type is generic. A stem matches at
# the start of a word of the name (lowercase, no accents). First match wins, so
# the more specific stems go first ("restaurante de pastas" is a restaurant,
# "Kine-Estetic" a physiotherapist). Values are catalog rubro keys or Google
# Table A types (a test checks it), so they group with leads typed by Google.
RUBROS_POR_NOMBRE: tuple[tuple[str, str], ...] = (
    # Not clients: found by name only, kept visible so they can be filtered.
    ("escuela", "school"),
    ("jardin n", "school"),
    ("instituto", "school"),
    ("ministerio", "government_office"),
    ("secretaria de", "government_office"),
    ("prefectura", "government_office"),
    ("jefatura", "government_office"),
    ("municipalidad", "government_office"),
    ("restaurant", "restaurante"),
    ("kine", "kinesiologia"),
    ("barber", "barberia"),
    ("peluquer", "estetica"),
    ("estetica", "estetica"),
    ("belleza", "estetica"),
    ("optica", "optica"),
    ("panader", "panaderia"),
    ("carnicer", "carniceria"),
    ("poller", "carniceria"),
    ("chancher", "carniceria"),
    ("fiambrer", "deli"),
    ("queser", "deli"),
    ("maxikiosco", "almacen"),
    ("kiosco", "almacen"),
    ("almacen", "almacen"),
    ("proveedur", "almacen"),
    ("forrajer", "petshop"),
    ("librer", "libreria"),
    ("imprenta", "imprenta"),
    ("grafica", "imprenta"),
    ("celular", "celulares"),
    ("computacion", "electronics_store"),
    ("compu", "electronics_store"),
    ("informatica", "electronics_store"),
    ("electronica", "electronics_store"),
    ("amoblamiento", "muebleria"),
    ("mueble", "muebleria"),
    ("inmobiliaria", "inmobiliaria"),
    ("escribania", "abogado"),
    ("abogad", "abogado"),
    ("seguros", "insurance_agency"),
    ("cerrajer", "locksmith"),
    ("electricidad", "electrician"),
    ("bicicleter", "bicycle_store"),
    ("laboratorio de analisis", "medical_lab"),
    ("materiales", "building_materials_store"),
    ("sanitarios", "building_materials_store"),
    ("regaleria", "gift_shop"),
    ("deco", "home_goods_store"),
    ("bazar", "home_goods_store"),
    ("marketing", "marketing_consultant"),
    ("catering", "catering_service"),
)


def _sin_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn"
    )


def rubro_por_nombre(nombre: str | None) -> str | None:
    """Rubro guessed from the business name, or None when no stem matches."""
    if not nombre:
        return None
    texto = _sin_acentos(nombre)
    for raiz, rubro in RUBROS_POR_NOMBRE:
        if re.search(r"(?<![a-z])" + re.escape(raiz), texto):
            return rubro
    return None


def rubro_de_tipo_google(
    tipo: str | None, tipos: list[str] | None = None, nombre: str | None = None
) -> str:
    """Rubro key for a Google place (zone sweep).

    Exact matches only: the rubro whose `tipo_google` or one of whose
    `cats_overture` is the type; otherwise the type itself, like `clasificar`
    does with unknown categories. No partial match: Google types are short
    words ("bar") that appear inside others ("barber_shop").

    When the primary type is generic (`TIPOS_GENERICOS`) or missing, the first
    specific type of `tipos` is used instead, and failing that the name
    (`rubro_por_nombre`). Only if both say nothing does the generic type stay.
    """
    if not tipo or tipo in TIPOS_GENERICOS:
        especifico = next((t for t in tipos or [] if t not in TIPOS_GENERICOS), None)
        if especifico:
            return rubro_de_tipo_google(especifico)
        if por_nombre := rubro_por_nombre(nombre):
            return por_nombre
        return tipo or "otro"
    from . import rubros as catalogo  # read at call time: the catalog can change

    for rubro in catalogo.RUBROS.values():
        if tipo == rubro.tipo_google or tipo in rubro.cats_overture:
            return rubro.clave
    return tipo


def clasificar(categoria: str | None) -> str:
    """Returns the rubro key for an Overture category.

    If the category is not in the catalog it is returned **as is**, instead of
    dumping everything into an "other" bucket. That is on purpose: this way the
    performance dashboard compares real categories and tells you which one pays
    off, instead of only comparing the ones someone picked by hand beforehand.
    The one that performs gets promoted to its own rubro in `rubros.py`.
    """
    if not categoria:
        return "otro"
    cat = categoria.lower()
    if cat in _INDICE:
        return _INDICE[cat]
    # Partial match: the taxonomy has variants ('coffee_shop' and 'cafe'), and
    # the catalog lists them one at a time.
    for clave_cat, rubro in _INDICE.items():
        if clave_cat in cat:
            return rubro
    return cat
