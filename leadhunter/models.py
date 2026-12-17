"""Data model.

Two decisions worth explaining:

1. `estado` and `diagnostico` are separate columns. `estado` is where the lead
   is in the pipeline; `diagnostico` is what we found. Putting them in a single
   enum (NUEVO -> SIN_WEB -> AUDITADO) means that moving the state forward loses
   the finding, and then you cannot answer "how many audited no-website leads
   are there?".

2. The phone number lives in its own table. A chain with 5 branches is 5
   different place_ids and ONE single number: all five leads stay in the database
   and point to the same `Contacto`, which shows they have the same owner.
"""

from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def ahora() -> datetime:
    return datetime.now(UTC)


# JSONB on Postgres, plain JSON on SQLite (so tests can run without a network).
JSONFlexible = JSON().with_variant(JSONB, "postgresql")
# Same, but None is SQL NULL instead of the JSON value 'null'. The Google data
# uses it so "emptied" is a plain IS NULL in both engines.
JSONNulable = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class Base(DeclarativeBase):
    pass


class Fuente(StrEnum):
    """Where the prospect came from."""

    GOOGLE = "google"
    OVERPASS = "overpass"
    OVERTURE = "overture"
    MANUAL = "manual"


class EstadoLead(StrEnum):
    """Where the lead is in the pipeline. Orthogonal to the diagnosis."""

    NUEVO = "NUEVO"  # discovered, not audited
    AUDITADO = "AUDITADO"  # we already know what is going on
    ERROR_AUDITORIA = "ERROR_AUDITORIA"  # the audit failed, retryable
    SIN_CONTACTO = "SIN_CONTACTO"  # no phone, email or profile: useless
    # Has a website and it works: there is nothing of today's product to sell
    # them. It is not archived in `vistos` —which keeps six fields and drops name,
    # phone, address and URL— for two reasons: it is the market for the old-site
    # redesign product, and it is the only funnel segment with positive proof
    # that the business exists (the server answered, someone pays for hosting).
    # Getting them back later means sweeping the whole city again; keeping them
    # costs a few KB.
    NO_VENDIBLE = "NO_VENDIBLE"


# States in which the lead is no longer touched.
ESTADOS_TERMINALES = {
    EstadoLead.SIN_CONTACTO,
    EstadoLead.NO_VENDIBLE,
}


class Diagnostico(StrEnum):
    """What we found. Ordered from best to worst sales opportunity."""

    SOLO_REDES = "SOLO_REDES"  # its "website" is an Instagram/Facebook: the best lead
    SIN_WEB = "SIN_WEB"  # has nothing
    WEB_CAIDA = "WEB_CAIDA"  # has a domain but does not respond / 4xx / 5xx
    WEB_DEFICIENTE = "WEB_DEFICIENTE"  # works, but with measurable problems
    # Works fine and nothing is broken, but it was built more than a decade ago:
    # Flash, layout tables, jQuery 1, a footer that says © 2011. It is not a lead
    # for today's product —it already has a website— but for the redesign one.
    # The signals and the threshold are in `auditoria/antiguedad.py`.
    WEB_VIEJA = "WEB_VIEJA"
    WEB_OK = "WEB_OK"  # not a lead


# The lower the number, the better the opportunity. Used to prioritize the queue.
PRIORIDAD_DIAGNOSTICO: dict[Diagnostico, int] = {
    Diagnostico.SOLO_REDES: 0,
    Diagnostico.SIN_WEB: 1,
    Diagnostico.WEB_CAIDA: 2,
    Diagnostico.WEB_DEFICIENTE: 3,
    # Below all the sellable ones and above WEB_OK. Not because it is a worse
    # deal, but because it is a DIFFERENT deal: for the product sold today
    # —building a website for someone who has none— a WEB_VIEJA is the worst
    # possible lead, because it already has one and it works.
    #
    # What puts it above WEB_OK is that it is the only funnel segment with
    # proven life: the server answered and someone is paying for hosting.
    # SOLO_REDES and SIN_WEB, which go first, prove absolutely nothing about
    # whether the business is still open (see the `Vitalidad` enum).
    #
    # When the redesign product's queue exists, this number will not work for
    # ordering it: there WEB_VIEJA is 0 and the rest does not get in. They are
    # two different queues over the same database, not one with another order.
    Diagnostico.WEB_VIEJA: 4,
    Diagnostico.WEB_OK: 99,
}


class Vitalidad(StrEnum):
    """How much proof we have that the business still exists.

    It is a separate axis from `Diagnostico`, and inversely correlated with it as
    well: the two diagnoses the system puts first (SOLO_REDES, SIN_WEB) are exactly
    the ones that prove nothing, and WEB_DEFICIENTE —the lowest ranked of the
    sellable ones— is the only one where the server answered.

    A single ordered column, and not two booleans, for two reasons:

    1. The consumer asks a single question: "do I already know this one is alive?".
       With booleans that question is an OR to repeat in every query.
    2. Google's `businessStatus` is not a third boolean: its answer can be
       *negative* (CLOSED_PERMANENTLY), and an OR of booleans cannot express
       "we know it is closed". An enum can.

    Ordered from less to more evidence. The two Google values come from the
    `businessStatus` that Places returns while prospecting.
    """

    DESCONOCIDA = "DESCONOCIDA"  # not audited yet: we have not looked at anything
    SIN_SENIAL = "SIN_SENIAL"  # audited, and there was no sign of life
    # The server answered, so someone is paying for hosting. It is positive
    # proof, but the weaker of the two: a parked or auto-renewing domain answers
    # too.
    WEB_RESPONDE = "WEB_RESPONDE"
    # There is a wa.me link published on the website. It proves both things at
    # once —the site answered *and* the channel we will write through is
    # published—, which is why it ranks above WEB_RESPONDE.
    WHATSAPP_PUBLICADO = "WHATSAPP_PUBLICADO"
    # --- Business status according to Google Places (`businessStatus`) ---
    # Open, but nothing recent proves it: Google marks OPERATIONAL anything not
    # reported closed (1,422 of 1,496 leads in San Pedro), so on its own it is
    # weaker than a website that answers.
    GOOGLE_ABIERTO = "GOOGLE_ABIERTO"
    GOOGLE_CERRADO = "GOOGLE_CERRADO"
    # Open and with a Google review published in the last `DIAS_ACTIVO` days:
    # a customer was there recently. The strongest evidence we have (571 of
    # 1,496 in San Pedro).
    GOOGLE_ACTIVO = "GOOGLE_ACTIVO"


# Days since the latest Google review for a lead to count as GOOGLE_ACTIVO.
DIAS_ACTIVO = 365

# From less to more evidence that the business is alive. The panel filter means
# "this value or better", and the audit keeps the better of what it finds and
# what Google said. GOOGLE_CERRADO is outside the scale: it is evidence of the
# opposite.
ESCALA_VITALIDAD = [
    Vitalidad.DESCONOCIDA,
    Vitalidad.SIN_SENIAL,
    Vitalidad.GOOGLE_ABIERTO,
    Vitalidad.WEB_RESPONDE,
    Vitalidad.WHATSAPP_PUBLICADO,
    Vitalidad.GOOGLE_ACTIVO,
]


# Vitality that already counts as "proven": there is positive evidence that the
# business is still open.
VITALIDAD_PROBADA = {
    Vitalidad.WEB_RESPONDE,
    Vitalidad.WHATSAPP_PUBLICADO,
    Vitalidad.GOOGLE_ABIERTO,
    Vitalidad.GOOGLE_ACTIVO,
}


# The diagnoses that are an opportunity for today's product (building a website
# for someone who has none or has a broken one). Everything left out is kept
# whole in `leads` with state NO_VENDIBLE. See `auditoria/proceso.py`.
#
# WEB_VIEJA is left OUT on purpose, and not for being a bad lead: it is the only
# one with proven life, but it is the market for another product (redesign). It
# is an identified, queryable segment (`leadhunter leads --diagnostico
# WEB_VIEJA`, and the panel filter).
DIAGNOSTICOS_VENDIBLES = {
    Diagnostico.SOLO_REDES,
    Diagnostico.SIN_WEB,
    Diagnostico.WEB_CAIDA,
    Diagnostico.WEB_DEFICIENTE,
}


def _enum_col(enum_cls: type[StrEnum]):
    """Enum stored as VARCHAR with no CHECK constraint.

    Gives the ergonomics of a Python enum without adding a new state requiring a
    constraint migration. In a project that is just starting, states change
    often.
    """
    return SAEnum(
        enum_cls,
        native_enum=False,
        create_constraint=False,
        values_callable=lambda e: [m.value for m in e],
        length=30,
    )


class Contacto(Base):
    """A phone number. Just one, even if several shops share it.

    Several leads with the same number point to the same row: that shows they
    have the same owner without losing any of the shops.
    """

    __tablename__ = "contactos"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Normalized E.164: +5491123456789
    telefono_e164: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    es_movil: Mapped[bool] = mapped_column(Boolean, default=False)

    # Where we got the number from: "google", "wa_link_web", "html_web", "osm"
    origen: Mapped[str] = mapped_column(String(30), default="desconocido")

    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    leads: Mapped[list["Lead"]] = relationship(back_populates="contacto")

    @property
    def ambiguo(self) -> bool:
        """We do not know whether it is a mobile or a landline. See `telefono.es_ambiguo_ar`."""
        from .auditoria.telefono import es_ambiguo_ar

        return not self.es_movil and es_ambiguo_ar(self.telefono_e164)

    @property
    def telefono_para_whatsapp(self) -> str:
        """When in doubt, the mobile variant: it is the one that has a chance of working."""
        from .auditoria.telefono import variante_whatsapp

        return variante_whatsapp(self.telefono_e164)

    @property
    def link_whatsapp_base(self) -> str:
        """wa.me wants the number without the '+'."""
        return f"https://wa.me/{self.telefono_para_whatsapp.lstrip('+')}"

    def __repr__(self) -> str:
        return f"<Contacto {self.telefono_e164} movil={self.es_movil}>"


class ContactoEmail(Base):
    """An email address. Same as `Contacto` but for email.

    A single row per address, even if several shops publish it.
    """

    __tablename__ = "contactos_email"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    origen: Mapped[str] = mapped_column(String(30), default="desconocido")

    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    leads: Mapped[list["Lead"]] = relationship(back_populates="contacto_email")

    def __repr__(self) -> str:
        return f"<ContactoEmail {self.email}>"


class Lead(Base):
    """A prospected business.

    Mind retention: the fields marked as "provider data" come from Google, and
    its terms only allow caching lat/lng for up to 30 days (place_id is the
    explicit exception; it can be kept forever). `datos_refrescados_en` says when
    they arrived. Deleting them in time is up to each user: `leadhunter
    purgar-google` (`retencion.py`) deletes them when run. A Google lead with that
    date and a NULL name is one already purged (see
    `retencion.condicion_purgado`). Our diagnosis and the lead's state are our
    own data.
    """

    __tablename__ = "leads"
    __table_args__ = (
        # The real duplicate guard. place_id is stable; the name is not
        # ("Gimnasio Olimpo" / "Gym Olimpo" / "Olimpo Fitness" are the same shop).
        UniqueConstraint("fuente", "place_id", name="uq_lead_fuente_place"),
        Index("ix_lead_estado_prioridad", "estado", "prioridad"),
        Index("ix_lead_rubro_ciudad", "rubro", "ciudad"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # --- Identity (permanent, does not expire) ---
    fuente: Mapped[Fuente] = mapped_column(_enum_col(Fuente))
    place_id: Mapped[str] = mapped_column(String(255), index=True)

    # --- Provider data (if fuente=google, its terms limit storing it) ---
    nombre: Mapped[str | None] = mapped_column(String(300))
    direccion: Mapped[str | None] = mapped_column(String(500))
    telefono_original: Mapped[str | None] = mapped_column(String(50))
    sitio_web: Mapped[str | None] = mapped_column(String(500))
    datos_refrescados_en: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=ahora
    )

    # --- Full Google Places listing (provider data: expires after 30 days like
    # the rest). One column per response value; see `FICHA` in
    # `prospeccion/google_places.py`, which says where each one comes from, and
    # `COLUMNAS_FICHA_GOOGLE` below. Booleans are NULL when Google does not
    # report them: "we do not know" is not "no".
    # Pro
    direccion_corta: Mapped[str | None] = mapped_column(Text, default=None)
    codigo_postal: Mapped[str | None] = mapped_column(String(20), default=None)
    localidad: Mapped[str | None] = mapped_column(Text, default=None)
    provincia: Mapped[str | None] = mapped_column(Text, default=None)
    plus_code: Mapped[str | None] = mapped_column(Text, default=None)
    estado_negocio: Mapped[str | None] = mapped_column(String(30), default=None)
    tipo_principal: Mapped[str | None] = mapped_column(String(80), default=None)
    tipo_principal_nombre: Mapped[str | None] = mapped_column(Text, default=None)
    tipos: Mapped[list | None] = mapped_column(JSONNulable, default=None)
    sin_local: Mapped[bool | None] = mapped_column(Boolean, default=None)
    fecha_apertura: Mapped[date | None] = mapped_column(Date, default=None)
    zona_horaria: Mapped[str | None] = mapped_column(String(60), default=None)
    google_maps_uri: Mapped[str | None] = mapped_column(Text, default=None)
    cantidad_fotos: Mapped[int | None] = mapped_column(Integer, default=None)
    acceso_silla_entrada: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acceso_silla_estacionamiento: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acceso_silla_banio: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acceso_silla_asientos: Mapped[bool | None] = mapped_column(Boolean, default=None)
    # Enterprise
    telefono_nacional: Mapped[str | None] = mapped_column(String(50), default=None)
    calificacion: Mapped[float | None] = mapped_column(Float, default=None)
    cantidad_resenas: Mapped[int | None] = mapped_column(Integer, default=None)
    nivel_precio: Mapped[str | None] = mapped_column(String(40), default=None)
    precio_desde: Mapped[float | None] = mapped_column(Float, default=None)
    precio_hasta: Mapped[float | None] = mapped_column(Float, default=None)
    precio_moneda: Mapped[str | None] = mapped_column(String(3), default=None)
    # {"regulares": regularOpeningHours, "actuales": currentOpeningHours}
    horarios: Mapped[dict | None] = mapped_column(JSONNulable, default=None)
    # Enterprise + Atmosphere
    resumen_editorial: Mapped[str | None] = mapped_column(Text, default=None)
    resumen_generativo: Mapped[str | None] = mapped_column(Text, default=None)
    resumen_resenas: Mapped[str | None] = mapped_column(Text, default=None)
    admite_perros: Mapped[bool | None] = mapped_column(Boolean, default=None)
    retiro_en_vereda: Mapped[bool | None] = mapped_column(Boolean, default=None)
    delivery: Mapped[bool | None] = mapped_column(Boolean, default=None)
    consumo_en_local: Mapped[bool | None] = mapped_column(Boolean, default=None)
    apto_ninos: Mapped[bool | None] = mapped_column(Boolean, default=None)
    apto_grupos: Mapped[bool | None] = mapped_column(Boolean, default=None)
    musica_en_vivo: Mapped[bool | None] = mapped_column(Boolean, default=None)
    mesas_afuera: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acepta_reservas: Mapped[bool | None] = mapped_column(Boolean, default=None)
    tiene_banio: Mapped[bool | None] = mapped_column(Boolean, default=None)
    para_llevar: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_desayuno: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_almuerzo: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_cena: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_brunch: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_cafe: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_postres: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_cerveza: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_vino: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_cocteles: Mapped[bool | None] = mapped_column(Boolean, default=None)
    sirve_vegetariano: Mapped[bool | None] = mapped_column(Boolean, default=None)
    menu_infantil: Mapped[bool | None] = mapped_column(Boolean, default=None)
    para_ver_deportes: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acepta_tarjeta_credito: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acepta_tarjeta_debito: Mapped[bool | None] = mapped_column(Boolean, default=None)
    solo_efectivo: Mapped[bool | None] = mapped_column(Boolean, default=None)
    acepta_pago_nfc: Mapped[bool | None] = mapped_column(Boolean, default=None)
    estacionamiento_gratis: Mapped[bool | None] = mapped_column(Boolean, default=None)
    estacionamiento_pago: Mapped[bool | None] = mapped_column(Boolean, default=None)
    estacionamiento_calle_gratis: Mapped[bool | None] = mapped_column(Boolean, default=None)
    estacionamiento_calle_pago: Mapped[bool | None] = mapped_column(Boolean, default=None)
    estacionamiento_valet: Mapped[bool | None] = mapped_column(Boolean, default=None)
    cochera_gratis: Mapped[bool | None] = mapped_column(Boolean, default=None)
    cochera_paga: Mapped[bool | None] = mapped_column(Boolean, default=None)
    # Google's whole response for this place, as is: the backup for whatever
    # has no column today.
    datos_google: Mapped[dict | None] = mapped_column(JSONNulable, default=None)

    # One row per review. They are replaced wholesale on every sweep and deleted
    # with the lead.
    resenas: Mapped[list["Resena"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )

    # --- Our classification (permanent) ---
    rubro: Mapped[str] = mapped_column(String(100), index=True)
    ciudad: Mapped[str] = mapped_column(String(120), index=True)
    # The location comes from the provider: on a Google lead, `purgar-google`
    # deletes it along with the rest of the listing (see `retencion.py`).
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)

    estado: Mapped[EstadoLead] = mapped_column(
        _enum_col(EstadoLead), default=EstadoLead.NUEVO, index=True
    )
    diagnostico: Mapped[Diagnostico | None] = mapped_column(_enum_col(Diagnostico), default=None)

    # Measurable signals that justify the diagnosis.
    # E.g.: {"sin_viewport": true, "segundos_carga": 12.4, "https": false}
    detalle_diagnostico: Mapped[dict | None] = mapped_column(JSONFlexible, default=None)

    # `prioridad` is the "opportunity" axis: how sellable what we found is. It
    # was the only thing ordering the queue until now.
    prioridad: Mapped[int] = mapped_column(Integer, default=99, index=True)

    # --- "Listing quality" axis: how complete and reliable the entry is ---
    #
    # Kept apart from `prioridad` on purpose, not blended into a single number.
    # They are two different questions ("can I sell them something?" and "is the
    # listing reliable?") and collapsing them makes it impossible to explain why a
    # lead is where it is. Queue order is `prioridad ASC, puntaje_ficha DESC`: the
    # diagnosis rules, the score breaks ties.

    # Overture's `confidence`, as it comes. Measured over 14,266 places in La
    # Plata: always populated, range 0.0156-0.9994, median 0.604. The other
    # providers (Overpass, Google) do not have it and it stays None.
    confianza: Mapped[float | None] = mapped_column(Float, default=None)

    # The most recent date among Overture's REAL sources. Careful: `sources`
    # always has two entries and the second is a synthetic artifact
    # (dataset='Overture', resource='confidence_calculation') documenting how
    # `confidence` was computed — it is not a source and is filtered in the query.
    fuente_actualizada_en: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )

    # 0-100. See `leadhunter/puntaje.py`: it measures listing quality, NOT vitality.
    # It starts at 0 and not NULL so leads older than this column sink to the
    # bottom of their priority instead of the top (in Postgres NULLs come first
    # in an ORDER BY ... DESC).
    puntaje_ficha: Mapped[int] = mapped_column(Integer, default=0, index=True)

    # Its own column and not a key inside `detalle_diagnostico` because it is used
    # in the audit queue's ORDER BY, and ordering by a JSON key has to be written
    # differently in SQLite and in Postgres. See `auditoria/proceso.py`.
    tiene_instagram: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # --- "Vitality" axis: proof that the business still exists ---
    vitalidad: Mapped[Vitalidad] = mapped_column(
        _enum_col(Vitalidad), default=Vitalidad.DESCONOCIDA, index=True
    )

    # Branch of a franchise or chain. It is a flag, not a discard: the lead stays
    # in the database and can be filtered.
    es_cadena: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # --- Contact (permanent) ---
    contacto_id: Mapped[int | None] = mapped_column(ForeignKey("contactos.id"), default=None)
    contacto: Mapped[Contacto | None] = relationship(back_populates="leads")

    # --- Email published by the business ---
    contacto_email_id: Mapped[int | None] = mapped_column(
        ForeignKey("contactos_email.id"), default=None
    )
    contacto_email: Mapped[ContactoEmail | None] = relationship(back_populates="leads")
    # --- What the owner did with the lead (set from the panel, never by the agent) ---
    # CONTACTADO or DESCARTADO (see `web.app.CambioMarca`), None while untouched.
    # The panel hides marked leads by default so the list stops repeating the
    # ones already handled.
    marca: Mapped[str | None] = mapped_column(String(20), default=None, index=True)
    nota: Mapped[str | None] = mapped_column(Text, default=None)
    marcado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # --- Bookkeeping for the pipeline itself ---
    intentos_auditoria: Mapped[int] = mapped_column(Integer, default=0)
    ultimo_error: Mapped[str | None] = mapped_column(Text, default=None)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ahora, onupdate=ahora
    )

    def __repr__(self) -> str:
        return f"<Lead {self.id} {self.nombre!r} {self.estado} {self.diagnostico}>"


# The `Lead` columns that come from the Google Places listing, besides the usual
# ones (name, address, phone, website). Every sweep writes them again.
# `datos_google` (the raw response) goes here too.
COLUMNAS_FICHA_GOOGLE = (
    "direccion_corta",
    "codigo_postal",
    "localidad",
    "provincia",
    "plus_code",
    "estado_negocio",
    "tipo_principal",
    "tipo_principal_nombre",
    "tipos",
    "sin_local",
    "fecha_apertura",
    "zona_horaria",
    "google_maps_uri",
    "cantidad_fotos",
    "acceso_silla_entrada",
    "acceso_silla_estacionamiento",
    "acceso_silla_banio",
    "acceso_silla_asientos",
    "telefono_nacional",
    "calificacion",
    "cantidad_resenas",
    "nivel_precio",
    "precio_desde",
    "precio_hasta",
    "precio_moneda",
    "horarios",
    "resumen_editorial",
    "resumen_generativo",
    "resumen_resenas",
    "admite_perros",
    "retiro_en_vereda",
    "delivery",
    "consumo_en_local",
    "apto_ninos",
    "apto_grupos",
    "musica_en_vivo",
    "mesas_afuera",
    "acepta_reservas",
    "tiene_banio",
    "para_llevar",
    "sirve_desayuno",
    "sirve_almuerzo",
    "sirve_cena",
    "sirve_brunch",
    "sirve_cafe",
    "sirve_postres",
    "sirve_cerveza",
    "sirve_vino",
    "sirve_cocteles",
    "sirve_vegetariano",
    "menu_infantil",
    "para_ver_deportes",
    "acepta_tarjeta_credito",
    "acepta_tarjeta_debito",
    "solo_efectivo",
    "acepta_pago_nfc",
    "estacionamiento_gratis",
    "estacionamiento_pago",
    "estacionamiento_calle_gratis",
    "estacionamiento_calle_pago",
    "estacionamiento_valet",
    "cochera_gratis",
    "cochera_paga",
    "datos_google",
)


class Resena(Base):
    """A Google review of a lead (up to 5 per place, the ones Google picks).

    Provider data: it expires after 30 days with the rest of the listing.
    """

    __tablename__ = "resenas"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    lead: Mapped[Lead] = relationship(back_populates="resenas")

    autor: Mapped[str | None] = mapped_column(Text, default=None)
    calificacion: Mapped[int | None] = mapped_column(Integer, default=None)
    # Google's `text` (may come translated into the requested language) and the original.
    texto: Mapped[str | None] = mapped_column(Text, default=None)
    texto_original: Mapped[str | None] = mapped_column(Text, default=None)
    idioma_original: Mapped[str | None] = mapped_column(String(10), default=None)
    publicada_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # "hace un mes" ("a month ago"), just as Google writes it.
    hace_cuanto: Mapped[str | None] = mapped_column(Text, default=None)

    def __repr__(self) -> str:
        return f"<Resena {self.lead_id} {self.autor!r} {self.calificacion}>"


class MotivoDescarte(StrEnum):
    """Why a business stopped being a candidate."""

    WEB_OK = "WEB_OK"  # has a working website: nothing to sell them
    SIN_CONTACTO = "SIN_CONTACTO"  # no phone, email or verifiable profile
    ERROR = "ERROR"  # the audit failed too many times
    # No longer written, but old rows in `vistos` still have these reasons and
    # the column is read with this enum: removing them would break reading those rows.
    CADENA = "CADENA"
    NUMERO_YA_USADO = "NUMERO_YA_USADO"
    SIN_WHATSAPP = "SIN_WHATSAPP"
    CERRADO = "CERRADO"
    MANUAL = "MANUAL"


class Visto(Base):
    """Lightweight record of businesses we already looked at that are NOT leads.

    That way the `leads` table holds real leads and nothing else.

    The natural question is why keep them if they are useless. The answer is that
    the `place_id` is the only thing that avoids processing them again: without
    this record, every run rediscovers them, hits their site again to audit them
    and discards them again. Forever, every time.

    That is why only the bare minimum is kept — about 60 bytes per row against the
    ~2KB of a full lead. A million discarded businesses fit in 60MB.
    """

    __tablename__ = "vistos"
    __table_args__ = (
        UniqueConstraint("fuente", "place_id", name="uq_visto_fuente_place"),
        Index("ix_visto_rubro_ciudad", "rubro", "ciudad"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fuente: Mapped[Fuente] = mapped_column(_enum_col(Fuente))
    place_id: Mapped[str] = mapped_column(String(255), index=True)
    motivo: Mapped[MotivoDescarte] = mapped_column(_enum_col(MotivoDescarte), index=True)

    # Kept only so performance can be measured per niche.
    rubro: Mapped[str] = mapped_column(String(100))
    ciudad: Mapped[str] = mapped_column(String(120))

    visto_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)

    def __repr__(self) -> str:
        return f"<Visto {self.fuente}/{self.place_id} {self.motivo}>"


class Ajuste(Base):
    """Configuration changed live from the panel.

    Kept apart from `.env` on purpose: `.env` holds credentials and deployment
    decisions, while these are operating knobs (is the agent on?) that must be
    changeable without a restart and survive one.
    """

    __tablename__ = "ajustes"

    clave: Mapped[str] = mapped_column(String(60), primary_key=True)
    valor: Mapped[str] = mapped_column(String(500))
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ahora, onupdate=ahora
    )

    def __repr__(self) -> str:
        return f"<Ajuste {self.clave}={self.valor}>"


class UsoApi(Base):
    """Daily request counter per provider.

    It is the firewall against a surprise Google bill: before every request the
    engine checks here, and if the quota is reached, it stops.
    """

    __tablename__ = "uso_api"
    __table_args__ = (UniqueConstraint("fecha", "proveedor", name="uq_uso_fecha_proveedor"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD
    proveedor: Mapped[str] = mapped_column(String(30))
    requests: Mapped[int] = mapped_column(Integer, default=0)

    def __repr__(self) -> str:
        return f"<UsoApi {self.fecha} {self.proveedor}={self.requests}>"
