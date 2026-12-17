"""Performance dashboard by niche.

The question it answers: *what is worth prospecting?* Not every category or city
performs the same, and intuition is misleading. It has to be measured.

The metric that matters is not how many businesses you find but **what
percentage ends up as a sellable lead**. A category that returns 500 businesses
with their own website is worth less than one that returns 60 with no website and
a phone.

With this you can test concrete hypotheses: do small towns have more businesses
without a website than capitals? Do trade categories perform better than food
ones? The dashboard answers with data from your own runs.
"""

import re
from dataclasses import dataclass

from sqlalchemy import func, select

from .db import sesion
from .logging_setup import get_logger
from .models import Contacto, Diagnostico, EstadoLead, Lead, Visto

log = get_logger(__name__)

# States that mean "this lead is useful".
#
# NO_VENDIBLE is left out on purpose. WEB_OK leads are now kept in `leads`
# instead of going to `vistos`, so they still count in `encontrados` (the
# denominator did not move) but they cannot count as sellable: if they did, the
# conversion rate would rise on its own the day we stopped archiving them,
# without a single real result having changed.
ESTADOS_UTILES = (EstadoLead.AUDITADO,)


@dataclass
class Rendimiento:
    rubro: str
    ciudad: str
    encontrados: int = 0
    vendibles: int = 0
    solo_redes: int = 0
    sin_web: int = 0

    @property
    def tasa(self) -> float:
        """Percentage of businesses found that ended up as leads."""
        return (self.vendibles / self.encontrados * 100) if self.encontrados else 0.0

    @property
    def calidad(self) -> float:
        """Percentage of leads that have the best-converting diagnoses."""
        return ((self.solo_redes + self.sin_web) / self.vendibles * 100) if self.vendibles else 0.0


def tablero(minimo_encontrados: int = 10) -> list[Rendimiento]:
    """Performance of every category+city combination already prospected, best first.

    `minimo_encontrados` filters out runs too small to draw conclusions from: with
    3 businesses, any percentage is noise.

    Mind the denominator: discarded businesses live in `vistos`, not in `leads`.
    Counting only `leads`, the rate always came out 100%, because the denominator
    was exactly the ones that had survived.
    """
    with sesion() as s:
        # Discarded ones were "found" too: they go in the denominator.
        descartados_por_nicho = {
            (rubro, ciudad): n
            for rubro, ciudad, n in s.execute(
                select(Visto.rubro, Visto.ciudad, func.count()).group_by(Visto.rubro, Visto.ciudad)
            ).all()
        }
        filas = s.execute(
            select(
                Lead.rubro,
                Lead.ciudad,
                func.count().label("encontrados"),
                func.count().filter(Lead.estado.in_(ESTADOS_UTILES)).label("vendibles"),
                # Diagnoses are counted only over live leads: counting them over
                # all of them would let the discarded ones in, and "calidad"
                # could exceed 100%.
                func.count()
                .filter(
                    Lead.diagnostico == Diagnostico.SOLO_REDES,
                    Lead.estado.in_(ESTADOS_UTILES),
                )
                .label("solo_redes"),
                func.count()
                .filter(
                    Lead.diagnostico == Diagnostico.SIN_WEB,
                    Lead.estado.in_(ESTADOS_UTILES),
                )
                .label("sin_web"),
            ).group_by(Lead.rubro, Lead.ciudad)
        ).all()

    resultados: list[Rendimiento] = []
    vistos_por_nicho = dict(descartados_por_nicho)

    for f in filas:
        descartados = vistos_por_nicho.pop((f.rubro, f.ciudad), 0)
        resultados.append(
            Rendimiento(
                rubro=f.rubro,
                ciudad=f.ciudad,
                encontrados=f.encontrados + descartados,
                vendibles=f.vendibles,
                solo_redes=f.solo_redes,
                sin_web=f.sin_web,
            )
        )

    # Niches where everything was discarded and not a single lead was left: they
    # perform worst, and that is exactly why they have to be visible.
    for (rubro, ciudad), descartados in vistos_por_nicho.items():
        resultados.append(Rendimiento(rubro=rubro, ciudad=ciudad, encontrados=descartados))

    return sorted(
        (r for r in resultados if r.encontrados >= minimo_encontrados),
        key=lambda r: -r.tasa,
    )


def sugerir_objetivos(cantidad: int = 5) -> list[tuple[str, str, str]]:
    """Suggests what to try next, based on what already performed.

    It is deliberately simple: it takes the categories with the best rate and
    suggests taking them to the cities where they have not been tried yet. No
    machine learning or anything like it — with this volume of data it would be
    smoke and mirrors.
    """
    datos = tablero()
    if not datos:
        return []

    tasa_por_rubro: dict[str, list[float]] = {}
    ciudades: set[str] = set()
    ya_probado: set[tuple[str, str]] = set()

    for r in datos:
        tasa_por_rubro.setdefault(r.rubro, []).append(r.tasa)
        ciudades.add(r.ciudad)
        ya_probado.add((r.rubro, r.ciudad))

    mejores = sorted(tasa_por_rubro, key=lambda k: -sum(tasa_por_rubro[k]) / len(tasa_por_rubro[k]))

    sugerencias: list[tuple[str, str, str]] = []
    for rubro in mejores:
        promedio = sum(tasa_por_rubro[rubro]) / len(tasa_por_rubro[rubro])
        for ciudad in sorted(ciudades):
            if (rubro, ciudad) not in ya_probado:
                sugerencias.append(
                    (rubro, ciudad, f"{rubro} rinde {promedio:.0f}% donde ya se probó")
                )
                if len(sugerencias) >= cantidad:
                    return sugerencias
    return sugerencias


# --------------------------------------------------- owner signals per rubro
#
# Which rubros are more likely to answer with the owner's own number? Nothing
# here proves it: these are signals measured on stored data (no Google
# request). A landline is never an owner signal: it rings at the counter.

# Fewer reviews than this reads as a small business, usually run by its owner.
POCAS_RESENAS = 20

_TITULO = re.compile(r"^(dr|dra|lic|arq|ing|cdor|cdora|prof)(\.\s*|\s+)\w", re.IGNORECASE)
_PALABRA = re.compile(r"[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü]+")

# Capitalised words that name the business, not a person. Two consecutive
# capitalised words outside this list ("María Gómez") look like a person.
_GENERICAS = frozenset(
    """
    la el los las de del y en san santa don doña mi tu su
    club gym gimnasio centro estudio taller almacen almacén kiosco kiosko
    panaderia panadería farmacia ferreteria ferretería pizzeria pizzería
    peluqueria peluquería barberia barbería veterinaria optica óptica
    libreria librería carniceria carnicería verduleria verdulería
    heladeria heladería cafe café bar resto restaurante parrilla hotel
    tienda casa local box crossfit fitness spa estetica estética
    consultorio clinica clínica instituto escuela academia jardin jardín
    agencia inmobiliaria seguros servicio servicios lavadero
    gomeria gomería mecanica mecánica electricidad plomeria plomería
    ingenieria ingeniería arquitectura juridico jurídico contable
    total central industrial general nuevo nueva gran grande super súper
    norte sur este oeste plaza mundo
""".split()
)


def parece_nombre_de_persona(nombre: str | None) -> bool:
    """Does the business name look like a person's? ("Dr. Pérez", "María Gómez").

    A heuristic, not a fact: it errs on the side of saying no.
    """
    if not nombre:
        return False
    texto = nombre.strip()
    if _TITULO.match(texto):
        return True
    palabras = texto.split()
    for a, b in zip(palabras, palabras[1:], strict=False):
        if (
            _PALABRA.fullmatch(a)
            and _PALABRA.fullmatch(b)
            and a.lower() not in _GENERICAS
            and b.lower() not in _GENERICAS
        ):
            return True
    return False


@dataclass
class SenalesRubro:
    rubro: str
    leads: int = 0
    sin_local: int = 0
    celular: int = 0
    pocas_resenas: int = 0
    resenas_sin_dato: int = 0
    sin_web: int = 0
    nombre_persona: int = 0

    SENALES = ("sin_local", "celular", "pocas_resenas", "sin_web", "nombre_persona")

    def pct(self, senal: str) -> float:
        return round(getattr(self, senal) / self.leads * 100, 1) if self.leads else 0.0

    @property
    def senales_promedio(self) -> float:
        """Average number of signals per lead: the ranking key."""
        if not self.leads:
            return 0.0
        return round(sum(getattr(self, x) for x in self.SENALES) / self.leads, 2)


def senales_de_duenio(minimo_leads: int = 10) -> list[SenalesRubro]:
    """Owner-operated signals per rubro, from stored leads, best first.

    Rubros with fewer than `minimo_leads` leads are left out: with three leads
    any percentage is noise. Names are classified in Python (the heuristic
    does not fit in SQL), so only the columns it needs are read.
    """
    with sesion() as s:
        filas = s.execute(
            select(
                Lead.rubro,
                Lead.nombre,
                Lead.sin_local,
                Lead.cantidad_resenas,
                Lead.sitio_web,
                Contacto.es_movil,
            ).outerjoin(Contacto, Lead.contacto_id == Contacto.id)
        ).all()

    por_rubro: dict[str, SenalesRubro] = {}
    for rubro, nombre, sin_local, resenas, web, es_movil in filas:
        r = por_rubro.setdefault(rubro, SenalesRubro(rubro=rubro))
        r.leads += 1
        r.sin_local += sin_local is True
        # Only a known mobile counts; a landline or no phone never does.
        r.celular += es_movil is True
        if resenas is None:
            r.resenas_sin_dato += 1
        elif resenas < POCAS_RESENAS:
            r.pocas_resenas += 1
        r.sin_web += not (web or "").strip()
        r.nombre_persona += parece_nombre_de_persona(nombre)

    return sorted(
        (r for r in por_rubro.values() if r.leads >= minimo_leads),
        key=lambda r: (-r.senales_promedio, -r.leads, r.rubro),
    )
