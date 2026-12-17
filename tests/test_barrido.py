"""Zone sweep: the whole city is walked and the rubro is assigned afterwards.

The change came from measuring, not from opinion. In La Plata:

    1 rubro (gimnasios)       223 results
    all 15 rubros together  3,709 results
    EVERYTHING, unfiltered 12,744 results   ← at the same cost

And of the businesses that really matter —with a phone and no website— the 15
hand-picked rubros saw 38%. Among what they missed were butcher shops (79%
without a website), grocery stores (84%) and barbershops (72%).
"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from leadhunter import db
from leadhunter import objetivos as objetivos_mod
from leadhunter.models import Base, Lead
from leadhunter.objetivos import Objetivo
from leadhunter.prospeccion import motor
from leadhunter.prospeccion.base import NegocioCrudo, Zona
from leadhunter.prospeccion.clasificador import (
    NO_SON_LEADS,
    clasificar,
    clausula_sql_excluir,
    es_lead,
)


@pytest.fixture
def base(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", sessionmaker(bind=engine, expire_on_commit=False))
    return engine


# -------------------------------------------------------------- classifier


@pytest.mark.parametrize(
    "categoria,rubro",
    [
        ("gym", "gimnasio"),
        ("coffee_shop", "cafeteria"),
        # The ones that showed up when sweeping: they used to be invisible.
        ("butcher_shop", "carniceria"),
        ("grocery_store", "almacen"),
        ("barber", "barberia"),
        ("bar", "bar"),
        ("ice_cream_shop", "heladeria"),
        ("health_food_store", "dietetica"),
    ],
)
def test_la_categoria_de_overture_se_traduce_a_rubro(categoria, rubro):
    assert clasificar(categoria) == rubro


def test_una_categoria_desconocida_se_queda_con_su_nombre():
    """They do not all go into an "otros" bin: that way the performance board can
    compare real categories and say which one pays off, instead of only comparing
    the ones someone picked beforehand."""
    assert clasificar("tattoo_parlor") == "tattoo_parlor"


def test_sin_categoria_no_se_inventa_un_rubro():
    assert clasificar(None) == "otro"
    assert clasificar("") == "otro"


@pytest.mark.parametrize(
    "categoria",
    [
        "school",
        "public_school",
        "hospital",
        "church_cathedral",
        "central_government_office",
        "atm",
        "bus_station",
        "parking_lot",
    ],
)
def test_lo_que_nunca_compra_una_web_se_descarta(categoria):
    assert not es_lead(categoria)


@pytest.mark.parametrize(
    "categoria",
    ["butcher_shop", "barber", "restaurant", "gym", "bookstore", "tattoo_parlor"],
)
def test_los_negocios_de_verdad_pasan(categoria):
    assert es_lead(categoria)


def test_sin_categoria_se_acepta():
    """Overture leaves the field empty quite often; discarding for that would drop
    real businesses. If it has no contact, the audit will filter it anyway."""
    assert es_lead(None)


def test_la_clausula_sql_excluye_y_no_incluye():
    """A badly built `NOT (...)` would invert the filter and keep ONLY junk."""
    sql = clausula_sql_excluir()

    assert sql.startswith("NOT (")
    assert "'%school%'" in sql
    assert sql.count(" OR ") == len(NO_SON_LEADS) - 1


# ------------------------------------------------------------- the sweep


class _ProveedorFalso:
    nombre = "overture"

    def __init__(self, negocios):
        self._negocios = negocios

    async def buscar(self, rubro, zona):
        assert rubro is None, "el barrido no puede filtrar por rubro"
        return self._negocios

    async def cerrar(self):
        pass


def _negocio(pid, categoria, tel="+5492211234567"):
    return NegocioCrudo(place_id=pid, nombre=f"Negocio {pid}", telefono=tel, categoria=categoria)


@pytest.fixture
def sin_geocoding(monkeypatch):
    async def falsa(ciudad, pais="AR"):
        return Zona(ciudad, -34.95, -58.0, -34.88, -57.91)

    monkeypatch.setattr(motor, "geocodificar", falsa)


@pytest.mark.asyncio
async def test_un_barrido_guarda_cada_negocio_con_su_rubro(base, sin_geocoding):
    proveedor = _ProveedorFalso(
        [
            _negocio("p1", "butcher_shop"),
            _negocio("p2", "gym"),
            _negocio("p3", "barber"),
        ]
    )

    resultado = await motor.barrer_zona("La Plata", proveedor=proveedor)

    assert resultado.nuevos == 3
    with db.sesion() as s:
        rubros = {l.place_id: l.rubro for l in s.scalars(select(Lead))}
    assert rubros == {"p1": "carniceria", "p2": "gimnasio", "p3": "barberia"}


@pytest.mark.asyncio
async def test_el_barrido_no_guarda_escuelas_ni_hospitales(base, sin_geocoding):
    """The query already filters them, but the other providers do not apply the
    blocklist. This is the safety net."""
    proveedor = _ProveedorFalso(
        [
            _negocio("p1", "restaurant"),
            _negocio("p2", "school"),
            _negocio("p3", "hospital"),
        ]
    )

    resultado = await motor.barrer_zona("La Plata", proveedor=proveedor)

    assert resultado.nuevos == 1
    assert resultado.descartados_por_categoria == 2
    with db.sesion() as s:
        assert s.scalar(select(Lead.rubro)) == "restaurante"


@pytest.mark.asyncio
async def test_el_barrido_cuenta_cuantos_hay_de_cada_rubro(base, sin_geocoding):
    """It is the figure that says what the city has without querying it again."""
    proveedor = _ProveedorFalso(
        [
            _negocio("p1", "butcher_shop"),
            _negocio("p2", "butcher_shop"),
            _negocio("p3", "gym"),
        ]
    )

    resultado = await motor.barrer_zona("La Plata", proveedor=proveedor)

    assert resultado.por_rubro == {"carniceria": 2, "gimnasio": 1}


@pytest.mark.asyncio
async def test_buscar_un_rubro_suelto_sigue_andando(base, sin_geocoding):
    """For testing one thing from the terminal without sweeping the city."""

    class _ConRubro(_ProveedorFalso):
        async def buscar(self, rubro, zona):
            assert rubro is not None and rubro.clave == "gimnasio"
            return self._negocios

    resultado = await motor.prospectar(
        "gimnasio", "La Plata", proveedor=_ConRubro([_negocio("p1", "gym")])
    )

    assert resultado.nuevos == 1


# ----------------------------------------------------------- JSON migration


def test_los_objetivos_viejos_con_rubro_se_migran_solos(tmp_path, monkeypatch):
    """Without this, loading an old file would blow up with TypeError and the agent
    would never start again."""
    import json

    archivo = tmp_path / "objetivos.json"
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", archivo)
    archivo.write_text(
        json.dumps(
            [
                {"rubro": "gimnasio", "ciudad": "La Plata", "leads_totales": 175},
                {"rubro": "cafeteria", "ciudad": "La Plata", "leads_totales": 23},
                {"rubro": "dentista", "ciudad": "Baradero", "leads_totales": 5},
            ]
        ),
        encoding="utf-8",
    )

    objetivos = objetivos_mod.cargar()

    assert {o.ciudad for o in objetivos} == {"La Plata", "Baradero"}
    la_plata = next(o for o in objetivos if o.ciudad == "La Plata")
    assert la_plata.leads_totales == 198, "se suman los leads de los rubros colapsados"


def test_la_migracion_conserva_el_cooldown_mas_estricto(tmp_path, monkeypatch):
    """If a rubro was run recently, the city is not ready yet: keeping the newest
    date would skip the cooldown and re-sweep it right away."""
    import json
    from datetime import datetime, timedelta

    archivo = tmp_path / "objetivos.json"
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", archivo)
    viejo = (datetime.now() - timedelta(days=300)).isoformat(timespec="seconds")
    reciente = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    archivo.write_text(
        json.dumps(
            [
                {"rubro": "gimnasio", "ciudad": "La Plata", "ultima_corrida": viejo},
                {"rubro": "cafeteria", "ciudad": "La Plata", "ultima_corrida": reciente},
            ]
        ),
        encoding="utf-8",
    )

    objetivos = objetivos_mod.cargar()

    assert len(objetivos) == 1
    assert objetivos[0].ultima_corrida == viejo


def test_la_migracion_se_escribe_al_archivo(tmp_path, monkeypatch):
    """If it were only migrated in memory, every start would redo the work."""
    import json

    archivo = tmp_path / "objetivos.json"
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", archivo)
    archivo.write_text(json.dumps([{"rubro": "gimnasio", "ciudad": "La Plata"}]), encoding="utf-8")

    objetivos_mod.cargar()

    assert all("rubro" not in fila for fila in json.loads(archivo.read_text()))


def test_un_archivo_ya_migrado_no_se_toca(tmp_path, monkeypatch):

    archivo = tmp_path / "objetivos.json"
    monkeypatch.setattr(objetivos_mod, "ARCHIVO", archivo)
    objetivos_mod.guardar([Objetivo(ciudad="Baradero")])
    antes = archivo.read_text()

    objetivos_mod.cargar()

    assert archivo.read_text() == antes
