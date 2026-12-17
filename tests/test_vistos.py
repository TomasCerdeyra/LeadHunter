"""Tests of the split between real leads and businesses already discarded.

The `leads` table has to hold real leads and nothing else. But deleting the
discarded ones would be worse than keeping them: without their `place_id`,
every run rediscovers them, hits their site again to audit them and discards
them again. Forever.
"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from leadhunter import db
from leadhunter.models import (
    Base,
    Contacto,
    Diagnostico,
    EstadoLead,
    Fuente,
    Lead,
    MotivoDescarte,
    Visto,
)


@pytest.fixture
def s(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(db, "_engine", engine)
    monkeypatch.setattr(db, "_Sesion", Sesion)
    with Sesion() as sesion:
        yield sesion


def _lead(place_id: str = "abc123", **kw) -> Lead:
    base = dict(
        fuente=Fuente.OVERTURE,
        place_id=place_id,
        nombre="Gimnasio Olimpo",
        rubro="gimnasio",
        ciudad="La Plata",
        diagnostico=Diagnostico.WEB_OK,
    )
    return Lead(**{**base, **kw})


# --- Archiving ------------------------------------------------------------


def test_archivar_saca_el_lead_y_deja_registro(s):
    lead = _lead()
    s.add(lead)
    s.commit()

    db.archivar_lead(s, lead, MotivoDescarte.WEB_OK)
    s.commit()

    assert s.query(Lead).count() == 0, "la tabla leads queda sólo con leads reales"
    visto = s.scalar(select(Visto))
    assert visto.place_id == "abc123"
    assert visto.motivo is MotivoDescarte.WEB_OK
    assert visto.rubro == "gimnasio"


def test_un_archivado_no_se_vuelve_a_procesar(s):
    """The whole reason they are kept instead of deleted."""
    lead = _lead()
    s.add(lead)
    s.commit()
    db.archivar_lead(s, lead, MotivoDescarte.WEB_OK)
    s.commit()

    assert db.ya_procesado(s, Fuente.OVERTURE, "abc123")
    assert not db.lead_existe(s, Fuente.OVERTURE, "abc123")


def test_ya_procesado_tambien_ve_los_leads_vivos(s):
    s.add(_lead(estado=EstadoLead.AUDITADO))
    s.commit()
    assert db.ya_procesado(s, Fuente.OVERTURE, "abc123")


def test_ya_procesado_es_falso_para_uno_nuevo(s):
    assert not db.ya_procesado(s, Fuente.OVERTURE, "jamas-visto")


def test_archivar_dos_veces_no_duplica(s):
    for motivo in [MotivoDescarte.WEB_OK, MotivoDescarte.MANUAL]:
        lead = _lead()
        s.add(lead)
        s.commit()
        db.archivar_lead(s, lead, motivo)
        s.commit()

    assert s.query(Visto).count() == 1
    assert s.scalar(select(Visto)).motivo is MotivoDescarte.MANUAL, "se actualiza el motivo"


def test_el_mismo_place_id_de_otra_fuente_es_otro_registro(s):
    for fuente in (Fuente.OVERTURE, Fuente.OVERPASS):
        lead = _lead(fuente=fuente)
        s.add(lead)
        s.commit()
        db.archivar_lead(s, lead, MotivoDescarte.WEB_OK)
        s.commit()
    assert s.query(Visto).count() == 2


# --- What must NOT be lost when archiving ---------------------------------


def test_el_contacto_sobrevive_al_archivado(s):
    """Other leads may share the same number: the contact is not deleted."""
    lead = _lead()
    lead.contacto = db.obtener_o_crear_contacto(s, "+5492214774870", False, "overture")
    s.add(lead)
    s.commit()

    db.archivar_lead(s, lead, MotivoDescarte.WEB_OK)
    s.commit()

    contacto = s.scalar(select(Contacto))
    assert contacto is not None, "el contacto no se borra en cascada"
    assert contacto.telefono_e164 == "+5492214774870"


def test_se_conserva_rubro_y_ciudad_para_medir_rendimiento(s):
    """Without this the lead rate over businesses found could not be computed."""
    lead = _lead()
    s.add(lead)
    s.commit()
    db.archivar_lead(s, lead, MotivoDescarte.WEB_OK)
    s.commit()

    visto = s.scalar(select(Visto))
    assert (visto.rubro, visto.ciudad) == ("gimnasio", "La Plata")


@pytest.mark.parametrize("motivo", list(MotivoDescarte))
def test_todos_los_motivos_se_guardan_bien(s, motivo: MotivoDescarte):
    lead = _lead(place_id=f"pid-{motivo}")
    s.add(lead)
    s.commit()
    db.archivar_lead(s, lead, motivo)
    s.commit()
    assert s.scalar(select(Visto)).motivo is motivo


# --- Performance must count the discarded ones in the denominator ---------


def test_la_tasa_cuenta_los_descartados_como_encontrados(s):
    """Moving the discarded ones to `vistos` made the rate always 100%.

    The denominator was the leads that had survived, that is, the numerator.
    """
    from leadhunter.models import EstadoLead
    from leadhunter.rendimiento import tablero

    for i in range(3):
        s.add(_lead(place_id=f"vive-{i}", estado=EstadoLead.AUDITADO))
    s.commit()

    for i in range(7):
        muerto = _lead(place_id=f"muere-{i}")
        s.add(muerto)
        s.commit()
        db.archivar_lead(s, muerto, MotivoDescarte.WEB_OK)
    s.commit()

    fila = tablero(minimo_encontrados=1)[0]
    assert fila.encontrados == 10, "3 vivos + 7 descartados"
    assert fila.vendibles == 3
    assert fila.tasa == 30.0


def test_un_nicho_donde_se_descarto_todo_igual_aparece(s):
    """It is exactly the one to see in order to stop searching there."""
    from leadhunter.rendimiento import tablero

    for i in range(5):
        muerto = _lead(place_id=f"m-{i}", rubro="ferreteria", ciudad="Berisso")
        s.add(muerto)
        s.commit()
        db.archivar_lead(s, muerto, MotivoDescarte.SIN_CONTACTO)
    s.commit()

    filas = [f for f in tablero(minimo_encontrados=1) if f.rubro == "ferreteria"]
    assert len(filas) == 1
    assert filas[0].encontrados == 5
    assert filas[0].tasa == 0.0
