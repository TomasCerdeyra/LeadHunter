"""What the Overture query fetched and dropped: `confidence` and the source date.

Without these two fields nothing can be scored, and both already came in the
Parquet that gets downloaded anyway. The only tricky one is the date: `sources`
is a list of structs and always carries TWO entries, but the second is a
synthetic Overture artifact (`dataset='Overture'`,
`resource='confidence_calculation'`) that documents how `confidence` was
computed. Without filtering it out, every place's "last update" would be the
release's and the stale-source penalty would find no one.

No network: the DuckDB expression runs against a hand-built table with the same
shape as the Parquet.
"""

from datetime import UTC, datetime

import duckdb
import pytest

from leadhunter.prospeccion.base import Zona
from leadhunter.prospeccion.overture import ProveedorOverture, _a_fecha

ZONA = Zona(nombre="La Plata", lat_min=-35.0, lon_min=-58.1, lat_max=-34.8, lon_max=-57.8)

# A place with the real shape of `sources`: the source of truth and the artifact.
FILA_SQL = """
SELECT [
    {'dataset': 'meta', 'update_time': '2024-03-01T00:00:00.000Z',
     'resource': 'places', 'record_id': 'abc', 'confidence': 0.62},
    {'dataset': 'Overture', 'update_time': '2026-08-19T00:00:00.000Z',
     'resource': 'confidence_calculation', 'record_id': NULL, 'confidence': NULL}
] AS sources
"""


@pytest.fixture
def proveedor():
    # Fixed release: `ultimo_release()` goes out to S3 and there is no network here.
    return ProveedorOverture(release="2026-08-19.0")


def test_la_consulta_pide_la_confianza_y_la_fecha_de_la_fuente(proveedor):
    sql = proveedor._consulta(None, ZONA)
    assert "confidence," in sql
    assert "AS fuente_actualizada" in sql
    # And it still filters by the threshold, which cuts the junk at the source.
    assert "confidence >= 0.6" in sql


def test_la_consulta_descarta_el_artefacto_sintetico_de_overture(proveedor):
    """If this line disappears, every place ends up dated at the release."""
    assert "s.dataset != 'Overture'" in proveedor._consulta(None, ZONA)


def test_duckdb_saca_la_fecha_de_la_fuente_real_y_no_la_del_artefacto():
    """The query's expression, run for real against the Parquet's shape."""
    con = duckdb.connect()
    con.execute("SET enable_progress_bar=false;")
    (fecha,) = con.execute(
        f"""
        SELECT list_max(
            list_transform(
                list_filter(sources, s -> s.dataset != 'Overture'),
                s -> s.update_time
            )
        ) FROM ({FILA_SQL})
        """
    ).fetchone()
    con.close()

    assert fecha.startswith("2024-03-01"), "se coló el artefacto de confidence_calculation"


def test_el_negocio_crudo_se_lleva_las_dos_senales(proveedor):
    """The whole trip: from the Parquet row to the `NegocioCrudo` the engine sees."""
    fila = (
        "08f2e5d1",  # id
        "Panadería La Esquina",  # nombre
        "Calle 12 890",  # direccion
        -57.95,  # lon
        -34.92,  # lat
        ["+542211234567"],  # phones
        ["hola@laesquina.com.ar"],  # emails
        ["https://laesquina.com.ar"],  # websites
        ["https://instagram.com/laesquina"],  # socials
        "bakery",  # categoria
        0.7314,  # confidence
        "2024-03-01T00:00:00.000Z",  # fuente_actualizada
    )
    n = proveedor._parsear(fila)

    assert n.confianza == 0.7314
    assert n.fuente_actualizada_en == datetime(2024, 3, 1, tzinfo=UTC)
    assert n.redes["instagram"] == "https://instagram.com/laesquina"


@pytest.mark.parametrize(
    "crudo,esperado",
    [
        ("2024-03-01T00:00:00.000Z", datetime(2024, 3, 1, tzinfo=UTC)),
        ("2024-03-01T00:00:00+00:00", datetime(2024, 3, 1, tzinfo=UTC)),
        # DuckDB may return it already typed as TIMESTAMP, with no time zone.
        (datetime(2024, 3, 1), datetime(2024, 3, 1, tzinfo=UTC)),
        (None, None),
        # Junk: it is ignored instead of breaking the whole prospecting run.
        ("cuando quieras", None),
    ],
)
def test_la_fecha_de_la_fuente_se_normaliza_a_utc(crudo, esperado):
    assert _a_fecha(crudo) == esperado


def test_un_proveedor_sin_estas_senales_las_deja_en_none():
    """Overpass and Google publish nothing equivalent; the score tolerates it."""
    from leadhunter.prospeccion.base import NegocioCrudo

    n = NegocioCrudo(place_id="p1", nombre="Kiosco", telefono="+542211234567")
    assert n.confianza is None
    assert n.fuente_actualizada_en is None
