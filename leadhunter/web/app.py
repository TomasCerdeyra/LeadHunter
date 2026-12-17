"""The control panel's API.

It runs in the same process as the work loop, so "turning the agent off" from
the browser stops it on the next round, without restarting anything.

It listens only on 127.0.0.1 by default: the panel asks for no password because
it is not exposed to the network. If you ever want to get in from your phone,
the right way is to come in through Tailscale, not to open the port.
"""

import io
import tempfile
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StrictInt
from sqlalchemy import String, cast, func, literal, or_, select
from sqlalchemy.orm import defer, joinedload
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import objetivos as objetivos_mod
from ..actividad import ACTIVIDAD
from ..config import get_config
from ..db import (
    ETAPAS_EN_PAUSA,
    agente_encendido,
    encender_agente,
    pausas_desde_texto,
    tamanio_base_mb,
)
from ..i18n import IdiomaDelPedido, RespuestaTraducida, mensaje
from ..logging_setup import get_logger
from ..models import ESCALA_VITALIDAD, Ajuste, Contacto, Diagnostico, EstadoLead, Lead, Visto
from ..prospeccion.etiquetas import dolor_rubro, etiqueta_rubro
from ..retencion import condicion_purgado
from .estado_base import BaseCaida, base, como_dict

log = get_logger(__name__)

DIRECTORIO = Path(__file__).parent
LIMITE_SUPABASE_MB = 500
# Most markers the map draws at once. A city swept whole is a few thousand
# businesses; past this the browser slows down and the dots hide each other.
TOPE_MAPA = 5000

# The loop's `RachaDeFallos`, injected by the orchestrator at startup. If the
# panel runs on its own (`leadhunter panel`) it stays None and nothing is shown.
RACHA = None


class CambioAgente(BaseModel):
    encendido: bool


class NuevoObjetivo(BaseModel):
    # An objetivo is a city: it is swept whole and the rubro comes from each
    # business's category.
    ciudad: str


class CambioObjetivo(BaseModel):
    ciudad: str
    activo: bool


class CambioMarca(BaseModel):
    """A partial change: only the fields sent are touched. `marca: null` unmarks."""

    marca: Literal["CONTACTADO", "DESCARTADO"] | None = None
    nota: str | None = Field(default=None, max_length=500)


class CambioEtapa(BaseModel):
    etapa: str
    pausada: bool


class TopesGoogle(BaseModel):
    # Strict: `true` is not 1, and "yes" is not an acceptance of a charge.
    diario: StrictInt
    mensual: StrictInt
    # Required to go past Google's free tier: see `cuota.guardar_topes_google`.
    acepto_cobro: StrictBool = False


class PedidoDeCarga(BaseModel):
    """Empty on purpose: see `reservar_carga_mapa`."""


class PaisElegido(BaseModel):
    # A two-letter code, or "" for every country (see `pais.guardar_pais`).
    pais: str = Field(max_length=2)


class LargarAccion(BaseModel):
    # Dry run by default: if the browser sends an incomplete body or an old
    # version of the panel forgets the field, what happens is nothing, not a
    # deletion. The safe default lives here, not only on the screen.
    simulacro: bool = True
    parametros: dict[str, str | int | None] = {}


def _usuario_de_red(url: str) -> str:
    """The profile handle of an Instagram/Facebook URL, without the query string.

    "https://www.instagram.com/clubgym?igsh=x" -> "clubgym";
    "https://www.facebook.com/profile.php?id=123" -> "123" (numeric profile).
    """
    partes = urlsplit(url if "://" in url else f"https://{url}")
    segmentos = [x for x in partes.path.split("/") if x]
    if segmentos and segmentos[0] == "profile.php":
        return parse_qs(partes.query).get("id", ["profile.php"])[0]
    # facebook.com/pages/<name>/<id> and /people/<name>/<id>: the name says more.
    if len(segmentos) > 1 and segmentos[0] in ("pages", "people", "p"):
        segmentos = segmentos[1:]
    return segmentos[0].lstrip("@") if segmentos else partes.netloc


def _red(detalle: dict | None, tipo: str) -> dict | None:
    """One social profile of a lead, the verified one first, or None."""
    detalle = detalle or {}
    for clave, verificada in (("redes_verificadas", True), ("redes", False)):
        redes = detalle.get(clave)
        url = redes.get(tipo) if isinstance(redes, dict) else None
        if isinstance(url, str) and url.strip():
            return {"url": url, "usuario": _usuario_de_red(url.strip()), "verificada": verificada}
    return None


def _con_zona(momento: datetime | None) -> str | None:
    """ISO with offset. SQLite gives back naive datetimes, stored in UTC."""
    if momento is None:
        return None
    return (momento if momento.tzinfo else momento.replace(tzinfo=UTC)).isoformat()


def _horario(horarios: dict | None) -> dict | None:
    """The regular weekly hours, the part the card needs to say "open now"."""
    regulares = (horarios or {}).get("regulares")
    if not isinstance(regulares, dict):
        return None
    return {
        "periodos": regulares.get("periods") or [],
        "semana": regulares.get("weekdayDescriptions") or [],
    }


def _fila_lead(l: Lead) -> dict:
    """One lead as the panel shows it: a row of the list or a dot of the map."""
    return {
        "id": l.id,
        # Google's terms: its businesses go on a Google map, never on another.
        "fuente": str(l.fuente),
        "nombre": l.nombre,
        "direccion": l.direccion,
        "rubro": l.rubro,
        "rubro_etiqueta": etiqueta_rubro(l.rubro),
        "ciudad": l.ciudad,
        "lat": l.lat,
        "lon": l.lon,
        "estado": str(l.estado),
        "diagnostico": str(l.diagnostico) if l.diagnostico else None,
        "prioridad": l.prioridad,
        # The other axis of the queue order: `prioridad` says how
        # sellable it is, `puntaje_ficha` how reliable the card
        # is. See `leadhunter/puntaje.py`.
        "puntaje": l.puntaje_ficha,
        # The signals the diagnosis label does not show:
        # whether we know it is still alive (Google included),
        # whether the SOLO_REDES has a real Instagram (and not a
        # numeric Facebook URL nobody verified) and whether it is
        # a branch of a chain.
        "vitalidad": str(l.vitalidad),
        "instagram": l.tiene_instagram,
        "cadena": l.es_cadena,
        "sitio_web": l.sitio_web,
        # The audit links a Contacto only to sellable leads;
        # the rest still show the number Google gave, landline
        # or mobile, so no phone stays hidden.
        "telefono": (l.contacto.telefono_e164 if l.contacto else l.telefono_original),
        "ambiguo": l.contacto.ambiguo if l.contacto else False,
        "whatsapp": l.contacto.link_whatsapp_base if l.contacto else None,
        # Like the phone: a lead the audit did not mark for
        # contact still shows the address it found.
        "email": (
            l.contacto_email.email
            if l.contacto_email
            else (l.detalle_diagnostico or {}).get("email")
            or (l.detalle_diagnostico or {}).get("email_web")
        ),
        "advertencia": l.ultimo_error,
        # The profiles themselves, for the Instagram and
        # Facebook columns of the grid (S1).
        "red_instagram": _red(l.detalle_diagnostico, "instagram"),
        "red_facebook": _red(l.detalle_diagnostico, "facebook"),
    }


def _ficha_lead(l: Lead) -> dict:
    """A row of the Prospectos list: the map row plus what only its card shows.

    Kept out of `_fila_lead` on purpose: the map sends hundreds of dots at
    once, and the weekly hours of each one made its payload 2.6x bigger.
    """
    return {
        **_fila_lead(l),
        # What the owner did with it (see `CambioMarca`).
        "marca": l.marca,
        "nota": l.nota,
        "marcado_en": _con_zona(l.marcado_en),
        # For the "nuevo" chip: the browser compares it with the last visit.
        "creado_en": _con_zona(l.creado_en),
        # The Google card data the sweep already paid for. None on leads
        # from other sources, and the panel then skips the row.
        "calificacion": l.calificacion,
        "cantidad_resenas": l.cantidad_resenas,
        "horario": _horario(l.horarios),
        "zona_horaria": l.zona_horaria,
        "resumen": l.resumen_resenas or l.resumen_generativo or l.resumen_editorial,
        "google_maps": l.google_maps_uri,
    }


# What each loop stage is called when it has to be shown.
ETAPAS = {
    "auditoria": (mensaje("etapa.auditoria.nombre"), mensaje("etapa.auditoria.que_hace")),
}


def crear_app() -> FastAPI:
    from .seguridad import AutenticacionBasica, verificar_configuracion

    c_inicial = get_config()
    # Before starting anything: if the panel would be reachable from outside
    # without a password, better not to start than to start open.
    verificar_configuracion(c_inicial)

    # Every JSON answer goes out in the panel's language (see `i18n.py`).
    app = FastAPI(
        title="LeadHunter", docs_url="/api/docs", default_response_class=RespuestaTraducida
    )
    app.add_middleware(IdiomaDelPedido)

    from .barrido import router as rutas_de_barrido

    app.include_router(rutas_de_barrido)

    if c_inicial.panel_password:
        app.add_middleware(
            AutenticacionBasica,
            usuario=c_inicial.panel_usuario,
            password=c_inicial.panel_password,
        )
        log.info("Panel protegido con contraseña (usuario %r)", c_inicial.panel_usuario)

    # ------------------------------------------ the database is not answering

    @app.exception_handler(BaseCaida)
    async def base_caida(request, exc: BaseCaida):
        """503 with a JSON body, not the 500 that left the screen blank.

        503 and not 500 because the panel is not broken: what the panel queries
        is down, and that difference is exactly what the owner needs to know
        whether to call a developer or go into Supabase. And with a body (the
        same format as `base` in the summary) because a bare status code cannot
        be drawn: the front end needs the detail and the steps to build the
        banner.

        It is a global handler and not a try/except in every endpoint so that
        whoever writes one tomorrow cannot forget it: touching the database
        inside `base()` is enough.
        """
        return RespuestaTraducida(status_code=503, content=como_dict(exc))

    @app.exception_handler(StarletteHTTPException)
    async def error_http(request, exc: StarletteHTTPException):
        """FastAPI's own answer, with `detail` in the panel's language."""
        if exc.status_code in (204, 304):
            return Response(status_code=exc.status_code, headers=exc.headers)
        return RespuestaTraducida(
            {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )

    # ------------------------------------------------------------- panel

    @app.get("/", include_in_schema=False)
    def panel():
        return FileResponse(DIRECTORIO / "panel.html")

    # Files the panel loads next to itself: the translations (static/locales)
    # and third-party scripts kept in the repo (static/vendor), so the panel
    # works without reaching a CDN.
    app.mount("/static", StaticFiles(directory=DIRECTORIO / "static"), name="static")

    # -------------------------------------------------------------- status

    @app.get("/api/resumen")
    def resumen():
        """Everything the panel needs to draw itself in one go.

        It is the only endpoint that does NOT answer 503 with the database down,
        on purpose: it draws the header, the provider and the objetivos, and
        none of that comes from the database. If it answered 503 like the rest,
        the screen would be as empty as the day Supabase paused the project.

        What does come from the database travels as `null` when it could not be
        read. `null` and 0 are different things: 0 is "the database answered
        and there is nothing". `base.disponible` says which of the two it is.
        """
        from .barrido import BARRIDO

        c = get_config()
        objetivos = objetivos_mod.cargar()

        # Everything that does not need the database is built first and returned
        # no matter what: it is exactly what the owner needs to know whether the
        # agent is configured right, and it is what the 500 used to lose.
        salida = {
            "agente": {
                # None = could not be read. The switch lives in the `ajustes`
                # table, so with the database down nobody knows whether it is
                # on or can flip it, and the panel has to say so.
                "encendido": None,
                "proveedor": str(c.proveedor),
            },
            "actividad": ACTIVIDAD.como_dict(),
            "cola": None,
            "trabajo": {
                "objetivos_totales": len(objetivos),
                # The sweep launched from the «Barrido» section, if any.
                "barrido": BARRIDO.como_dict(),
            },
            # None = could not be read (it lives in the `ajustes` table). Empty
            # list = no stage paused, which is the normal case.
            "etapas_en_pausa": None,
            # The stages with several failures in a row. Empty list = all good;
            # it is a list and not a boolean so it can say which one.
            "estancado": RACHA.estancadas() if RACHA is not None else [],
            "embudo": None,
            "descartados": None,
            # How many leads have a published email, and how many ONLY an email
            # (no phone). None = could not be read.
            "datos": None,
            "base": {"disponible": True},
        }

        try:
            # Eight separate queries were eight round trips to Supabase (~300ms
            # each from Argentina): the panel took almost 3 seconds to draw.
            # They are grouped into two.
            with base() as s:
                # `agente_encendido` opens its own session, but it goes inside
                # the block anyway: `base()` classifies everything that happens
                # in here, not just what uses this session.
                encendido = agente_encendido()

                agrupados = s.execute(
                    # The cast to text is required: in a UNION, SQLAlchemy applies
                    # the first query's type to every row, and would try to
                    # convert 'CERRADO' into an EstadoLead and blow up.
                    select(
                        literal("estado").label("tipo"),
                        cast(Lead.estado, String).label("clave"),
                        func.count().label("n"),
                    )
                    .group_by(Lead.estado)
                    .union_all(
                        select(
                            literal("descartado"), cast(Visto.motivo, String), func.count()
                        ).group_by(Visto.motivo),
                    )
                ).all()

                embudo, descartados = {}, {}
                destino = {"estado": embudo, "descartado": descartados}
                for tipo, clave, n in agrupados:
                    destino[tipo][str(clave)] = n

                totales = s.execute(
                    select(
                        select(func.count(Lead.id))
                        .where(Lead.contacto_email_id.is_not(None))
                        .scalar_subquery()
                        .label("con_email"),
                        select(func.count(Lead.id)).scalar_subquery().label("n_leads"),
                        select(func.count(Visto.id)).scalar_subquery().label("n_vistos"),
                        # The loop's queue goes in here and not in its own
                        # query: this endpoint refreshes every 3 seconds while
                        # the agent works, and each separate trip to Supabase
                        # from Argentina is ~300ms that shows on the screen.
                        select(func.count(Lead.id))
                        .where(
                            or_(
                                Lead.estado == EstadoLead.NUEVO,
                                Lead.estado == EstadoLead.ERROR_AUDITORIA,
                            ),
                            Lead.intentos_auditoria < 3,
                        )
                        .scalar_subquery()
                        .label("por_auditar"),
                        select(func.count(Lead.id))
                        .where(
                            Lead.contacto_email_id.is_not(None),
                            Lead.contacto_id.is_(None),
                        )
                        .scalar_subquery()
                        .label("solo_email"),
                        # The stages paused by hand travel in the same query:
                        # it is a row of `ajustes`, and reading it separately
                        # would be another trip to the pooler on every refresh.
                        # It shows on every page because a paused stage explains
                        # a funnel that does not move.
                        select(Ajuste.valor)
                        .where(Ajuste.clave == ETAPAS_EN_PAUSA)
                        .scalar_subquery()
                        .label("pausas_crudas"),
                    )
                ).one()

                procesados = (totales.n_leads or 0) + (totales.n_vistos or 0)
                mb = tamanio_base_mb(s)
        except BaseCaida as e:
            salida["base"] = como_dict(e)
            return salida

        salida["agente"]["encendido"] = encendido
        salida["etapas_en_pausa"] = sorted(pausas_desde_texto(totales.pausas_crudas or ""))
        salida["cola"] = {"por_auditar": totales.por_auditar or 0}
        salida["datos"] = {
            "con_email": totales.con_email or 0,
            "solo_email": totales.solo_email or 0,
        }
        salida["embudo"] = {str(k): v for k, v in embudo.items()}
        salida["descartados"] = {str(k): v for k, v in descartados.items()}
        salida["base"] = {
            "disponible": True,
            "mb": round(mb, 1),
            # Only a base that can tell its size is Supabase's, with its 500 MB:
            # a local file has no such limit, and nothing to show.
            "limite_mb": LIMITE_SUPABASE_MB if mb > 0 else None,
            "porcentaje": round(mb / LIMITE_SUPABASE_MB * 100, 1),
            "negocios_procesados": procesados,
        }
        return salida

    @app.post("/api/agente")
    def cambiar_agente(cambio: CambioAgente):
        # The switch is a row of `ajustes`: without a database there is nowhere
        # to save it, and answering "ok" without writing anything would be a lie.
        with base():
            encender_agente(cambio.encendido)
            return {"encendido": agente_encendido()}

    # --------------------------------------------------------- objetivos

    @app.get("/api/objetivos")
    def listar_objetivos():
        salida = []
        for o in objetivos_mod.cargar():
            salida.append(
                {
                    "ciudad": o.ciudad,
                    "activo": o.activo,
                    "origen": o.origen,
                    "leads_totales": o.leads_totales,
                    "ultima_corrida": o.ultima_corrida,
                    "dias_desde_ultima": o.dias_desde_ultima(),
                    "rubros_completos": len(o.rubros_completos),
                }
            )
        # Most recent sweeps first.
        return sorted(salida, key=lambda o: o["ultima_corrida"] or "", reverse=True)

    @app.post("/api/objetivos")
    async def agregar_objetivo(nuevo: NuevoObjetivo):
        """Adds a city, checking first that it is a city.

        The check is not paranoia: the panel once saved "veterinaria" as an
        objetivo (a rubro, through a bug in the suggestions button), and the
        agent geocoded it and went out to sweep it. A junk objetivo does not
        fail loudly: it sits taking up a slot in the rotation and returning 0.
        """
        ciudad = nuevo.ciudad.strip()
        if not ciudad:
            raise HTTPException(400, mensaje("error.falta_ciudad"))

        objetivos = objetivos_mod.cargar()
        if any(o.ciudad.lower() == ciudad.lower() for o in objetivos):
            raise HTTPException(409, mensaje("objetivos.ya_cargada"))

        motivo = await objetivos_mod.motivo_por_el_que_no_sirve(ciudad)
        if motivo:
            raise HTTPException(400, motivo)

        objetivos.append(objetivos_mod.Objetivo(ciudad=ciudad))
        objetivos_mod.guardar(objetivos)
        return {"ok": True, "total": len(objetivos)}

    @app.patch("/api/objetivos")
    def cambiar_objetivo(cambio: CambioObjetivo):
        objetivos = objetivos_mod.cargar()
        for o in objetivos:
            if o.ciudad == cambio.ciudad:
                o.activo = cambio.activo
                objetivos_mod.guardar(objetivos)
                return {"ok": True}
        raise HTTPException(404, mensaje("objetivos.no_existe"))

    @app.delete("/api/objetivos")
    def borrar_objetivo(ciudad: str):
        objetivos = objetivos_mod.cargar()
        quedan = [o for o in objetivos if o.ciudad != ciudad]
        if len(quedan) == len(objetivos):
            raise HTTPException(404, mensaje("objetivos.no_existe"))
        objetivos_mod.guardar(quedan)
        return {"ok": True}

    # ------------------------------------------------------- performance

    @app.get("/api/rendimiento")
    def rendimiento(minimo: int = 10):
        from ..rendimiento import senales_de_duenio, tablero

        # `tablero` opens its own session; `base()` wraps the whole block, so it
        # still comes out classified as "the database is not answering".
        with base():
            filas = [
                {
                    "rubro": r.rubro,
                    "ciudad": r.ciudad,
                    "encontrados": r.encontrados,
                    "vendibles": r.vendibles,
                    "tasa": round(r.tasa, 1),
                    "calidad": round(r.calidad, 1),
                }
                for r in tablero(minimo)
            ]
            # Owner signals per rubro (S5): stored data only, no Google request.
            senales = [
                {
                    "rubro": r.rubro,
                    "leads": r.leads,
                    **{x: r.pct(x) for x in r.SENALES},
                    "resenas_sin_dato": r.resenas_sin_dato,
                    "senales_promedio": r.senales_promedio,
                }
                for r in senales_de_duenio(minimo)
            ]

        return {"tablero": filas, "senales_por_rubro": senales}

    @app.get("/api/rubros")
    def rubros():
        """The catalog the agent knows how to recognize. Does not touch the database.

        It had been removed for having no screen: the explorer's dropdown is
        filled from `/api/facetas`, that is, with the rubros that EXIST in the
        database. It came back for Configuración, the screen that has to keep
        answering "what can the agent do?" with the database down.
        """
        from ..prospeccion.rubros import RUBROS

        return [
            {"clave": r.clave, "etiqueta": etiqueta_rubro(r.clave), "dolor": dolor_rubro(r.clave)}
            for r in sorted(RUBROS.values(), key=lambda r: r.etiqueta)
        ]

    # ------------------------------------------------------------- leads

    ORDENES = {
        # "Mejores" uses both axes: diagnosis first, then the quality of the
        # card. See `leadhunter/puntaje.py`.
        "mejores": (Lead.prioridad.asc(), Lead.puntaje_ficha.desc(), Lead.creado_en.desc()),
        # Score only, ignoring the diagnosis. It is the order for the other
        # question: not "who do I sell to?" but "which cards are reliable?",
        # the one to answer before exporting a dataset.
        "puntaje": (Lead.puntaje_ficha.desc(), Lead.creado_en.desc()),
        "nuevos": (Lead.creado_en.desc(),),
        "nombre": (Lead.nombre.asc(),),
    }

    # Vitality filter: `models.ESCALA_VITALIDAD` orders it, since SQL cannot
    # order a VARCHAR by it; `>= X` becomes "any of these values".

    def _filtros(
        ciudad: str | None,
        rubro: str | None,
        estado: str | None,
        diagnostico: str | None,
        busca: str | None,
        contacto: str | None,
        puntaje_minimo: int = 0,
        vitalidad: str | None = None,
        ocultar_marcados: bool = False,
    ) -> list:
        """The explorer's conditions, shared by the list and the facets.

        In one place so the numbers in the dropdowns cannot contradict the
        table: if it says "Baradero (665)" there have to be 665.
        """
        # A Google lead whose data was purged after 30 days is an empty row
        # until the city is swept again (see `retencion.py`).
        w = [~condicion_purgado()]
        if ciudad:
            w.append(Lead.ciudad == ciudad)
        if rubro:
            w.append(Lead.rubro == rubro)
        if estado:
            w.append(Lead.estado == estado.upper())
        if diagnostico:
            w.append(Lead.diagnostico == diagnostico.upper())
        if busca:
            w.append(Lead.nombre.ilike(f"%{busca.strip()}%"))
        if contacto == "whatsapp":
            w.append(Lead.contacto_id.is_not(None))
        elif contacto == "celular":
            # A number we know is a mobile: WhatsApp works on it.
            w.append(Lead.contacto_id.in_(select(Contacto.id).where(Contacto.es_movil.is_(True))))
        elif contacto == "email":
            w.append(Lead.contacto_email_id.is_not(None))
        elif contacto == "solo_email":
            # Those with an email but no phone.
            w.append(Lead.contacto_email_id.is_not(None))
            w.append(Lead.contacto_id.is_(None))
        if puntaje_minimo:
            w.append(Lead.puntaje_ficha >= puntaje_minimo)
        if vitalidad and vitalidad.upper() in ESCALA_VITALIDAD:
            # "From here up", not equality: the question you ask is "do I
            # already know this one is alive?", and several enum values answer
            # it at once.
            desde = ESCALA_VITALIDAD.index(vitalidad.upper())
            w.append(Lead.vitalidad.in_(ESCALA_VITALIDAD[desde:]))
        if ocultar_marcados:
            w.append(Lead.marca.is_(None))
        return w

    @app.get("/api/leads")
    def leads(
        ciudad: str | None = None,
        rubro: str | None = None,
        estado: str | None = None,
        diagnostico: str | None = None,
        busca: str | None = None,
        contacto: str | None = None,
        puntaje_minimo: int = 0,
        vitalidad: str | None = None,
        orden: str = "mejores",
        pagina: int = 1,
        por_pagina: int = 20,
        ocultar_marcados: bool = False,
    ):
        """The lead explorer, paginated.

        With thousands of leads per city, returning them all made the browser
        draw a table several screens long and Supabase send megabytes for a
        screen that shows twenty rows.
        """
        por_pagina = max(1, min(por_pagina, 100))
        pagina = max(1, pagina)
        w = _filtros(
            ciudad,
            rubro,
            estado,
            diagnostico,
            busca,
            contacto,
            puntaje_minimo,
            vitalidad,
            ocultar_marcados,
        )

        with base() as s:
            # `count() OVER ()` gives the total WITHOUT a second query. With the
            # Supabase pooler from Argentina, each trip saved is ~300ms less on
            # every page change.
            q = (
                select(Lead, func.count().over().label("total"))
                # Without this, reading `l.contacto` and `l.contacto_email` of
                # each row fires one query per lead: 20 leads are 40 trips to the
                # Supabase pooler, ~4.5s per page. With the JOIN it is just one.
                # They are many-to-one relationships, so the JOIN neither
                # multiplies rows nor breaks the LIMIT.
                .options(joinedload(Lead.contacto), joinedload(Lead.contacto_email))
                .where(*w)
                .order_by(*ORDENES.get(orden, ORDENES["mejores"]))
                .limit(por_pagina)
                .offset((pagina - 1) * por_pagina)
            )
            filas = s.execute(q).all()
            total = filas[0].total if filas else 0

            return {
                "total": total,
                "pagina": pagina,
                "por_pagina": por_pagina,
                "paginas": max(1, -(-total // por_pagina)),  # ceiling division
                "items": [_ficha_lead(l) for l, _ in filas],
            }

    @app.patch("/api/leads/{lead_id}")
    def marcar_lead(lead_id: int, cambio: CambioMarca):
        """Marks a lead as contacted or discarded, or saves its note."""
        with base() as s:
            lead = s.get(Lead, lead_id)
            if lead is None:
                raise HTTPException(404, mensaje("leads.no_existe"))
            if "marca" in cambio.model_fields_set:
                lead.marca = cambio.marca
                lead.marcado_en = datetime.now(UTC) if cambio.marca else None
            if "nota" in cambio.model_fields_set:
                lead.nota = (cambio.nota or "").strip() or None
            return {
                "marca": lead.marca,
                "nota": lead.nota,
                "marcado_en": _con_zona(lead.marcado_en),
            }

    @app.get("/api/mapa")
    def mapa(
        ciudad: str | None = None,
        rubro: str | None = None,
        estado: str | None = None,
        diagnostico: str | None = None,
        busca: str | None = None,
        contacto: str | None = None,
        puntaje_minimo: int = 0,
        vitalidad: str | None = None,
    ):
        """What the map draws: the filtered leads that have a location, and the
        zone of each city with the cells a zone sweep still has to search.

        Same filters and same fields as `/api/leads`, so the map's list and
        cards show the same as the Prospectos page. Not paginated: the map's
        side list shows what is in view, so every dot must be there.
        """
        w = _filtros(ciudad, rubro, estado, diagnostico, busca, contacto, puntaje_minimo, vitalidad)
        w += [Lead.lat.is_not(None), Lead.lon.is_not(None)]
        with base() as s:
            filas = s.execute(
                select(Lead, func.count().over().label("total"))
                .options(
                    joinedload(Lead.contacto),
                    joinedload(Lead.contacto_email),
                    # Google's raw reply weighs megabytes per city and no
                    # dot shows it: loading it made the map slow.
                    defer(Lead.datos_google),
                    defer(Lead.horarios),
                )
                .where(*w)
                .order_by(*ORDENES["mejores"])
                .limit(TOPE_MAPA)
            ).all()
            puntos = [_fila_lead(l) for l, _ in filas]
        total = filas[0].total if filas else 0

        zonas = []
        for o in objetivos_mod.cargar():
            if ciudad and o.ciudad != ciudad:
                continue
            # Only a zone sweep records which cells it has not searched. A city
            # swept before places were saved has those cells but no box.
            pendientes = o.zona_pendiente if o.ultimo_modo == "zona" else []
            if o.caja or pendientes:
                zonas.append(
                    {
                        "ciudad": o.ciudad,
                        "caja": o.caja,
                        "modo": o.ultimo_modo,
                        "pendientes": pendientes,
                    }
                )
        return {
            "total": total,
            "recortado": total > len(filas),
            "leads": puntos,
            "zonas": zonas,
        }

    @app.get("/api/facetas")
    def facetas(ciudad: str | None = None):
        """Which cities and rubros there are, with how many leads each.

        Rubros are filtered by the chosen city: there are 182 in total, and
        offering another province's in Baradero's dropdown helps nobody.
        """
        with base() as s:
            # Same rule as `_filtros`: a purged lead is not listed, so it is
            # not counted either.
            ciudades = s.execute(
                select(Lead.ciudad, func.count().label("n"))
                .where(~condicion_purgado())
                .group_by(Lead.ciudad)
                .order_by(func.count().desc())
            ).all()
            q_rubros = (
                select(Lead.rubro, func.count().label("n"))
                .where(~condicion_purgado())
                .group_by(Lead.rubro)
            )
            if ciudad:
                q_rubros = q_rubros.where(Lead.ciudad == ciudad)
            rubros = s.execute(q_rubros.order_by(func.count().desc())).all()

        from ..prospeccion.rubros import RUBROS

        return {
            "ciudades": [{"valor": c, "n": n} for c, n in ciudades],
            "rubros": [
                {
                    "valor": r,
                    # Catalog rubros have their own name; Google types go
                    # through a fixed translation table (`etiquetas.py`).
                    "etiqueta": etiqueta_rubro(r),
                    "n": n,
                    "propio": r in RUBROS,
                }
                for r, n in rubros
            ],
        }

    # -------------------------------------------- dataset report and export

    @app.get("/api/informe")
    def informe(ciudad: str, minimo: int = 3):
        """A city's digital gap, by rubro.

        The percentages come from `exportacion.informe_ciudad` and not from a
        query written here: the denominator is the delicate part (leads not yet
        audited do not count) and that rule has to live in one place.
        """
        from ..exportacion import informe_ciudad

        with base():
            inf = informe_ciudad(ciudad, minimo=minimo)

        columnas = (
            "rubro",
            "negocios",
            "auditados",
            "sin_web_propia",
            "solo_redes",
            "web_vieja",
            "web_ok",
            "sin_auditar",
        )

        def fila(f) -> dict:
            d = {c: getattr(f, c) for c in columnas}
            d["etiqueta"] = etiqueta_rubro(f.rubro)
            # None, not 0, when nothing is audited: the panel draws it as "—".
            d["pct"] = None if f.pct_sin_web_propia is None else round(f.pct_sin_web_propia, 1)
            return d

        return {
            "ciudad": inf.ciudad,
            "filas": [fila(f) for f in inf.filas],
            "total": fila(inf.total),
            # The source notice is part of the number: the report is shown to a
            # third party and where it came from matters (ODbL for OSM rows).
            "fuentes": inf.nota_de_fuentes,
        }

    @app.get("/api/exportar")
    def exportar_dataset(
        formato: str = "csv",
        ciudad: str | None = None,
        rubro: str | None = None,
        diagnostico: str | None = None,
        puntaje_minimo: int = 0,
    ):
        """The filtered dataset, to download from the browser.

        **The serialization is NOT written here.** It all goes through
        `leadhunter/exportacion.py`, where the hard filter `FUENTES_EXPORTABLES`
        (Overture only) and the explicit `COLUMNAS` list live. Building it in
        this file would leave the license rule out of the path, precisely in
        the file the owner hands to a third party: one OSM row inside forces
        releasing the whole database (ODbL share-alike) and one Google row
        violates its ToS.

        The CSV downloads in a ZIP with `ATRIBUCION.txt` next to it: Overture's
        licenses require the notice to travel with the data, and a CSV cannot
        take a text header without breaking parsing. The JSON carries it inside.
        """
        from ..exportacion import ARCHIVO_ATRIBUCION, exportar

        if formato not in ("csv", "json"):
            raise HTTPException(400, mensaje("exportar.formato", formato=repr(formato)))
        if diagnostico and diagnostico.upper() not in set(Diagnostico):
            # Validated instead of let through: a misspelled diagnosis does not
            # fail in the query, it returns zero rows, and that reads as "I have
            # no leads like that" instead of "you mistyped the filter".
            raise HTTPException(400, mensaje("exportar.diagnostico", diagnostico=repr(diagnostico)))

        with tempfile.TemporaryDirectory() as tmp:
            nombre = f"leads-{date.today():%Y-%m-%d}"
            with base():
                resultado = exportar(
                    Path(tmp) / f"{nombre}.{formato}",
                    formato=formato,
                    rubro=rubro or None,
                    ciudad=ciudad or None,
                    diagnostico=diagnostico.upper() if diagnostico else None,
                    puntaje_minimo=puntaje_minimo,
                )
            if resultado.cantidad == 0:
                raise HTTPException(404, mensaje("exportar.vacio"))

            if resultado.archivo_atribucion is None:
                cuerpo = resultado.archivo.read_bytes()
                tipo, archivo = "application/json", f"{nombre}.json"
            else:
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(resultado.archivo, f"{nombre}.csv")
                    z.write(resultado.archivo_atribucion, ARCHIVO_ATRIBUCION)
                cuerpo, tipo, archivo = buffer.getvalue(), "application/zip", f"{nombre}.zip"

        # Read whole into memory and only then answered: it is a few thousand
        # rows, and a FileResponse pointing at the temp file would see it
        # deleted before the browser finishes downloading it.
        return Response(
            content=cuerpo,
            media_type=tipo,
            headers={
                "Content-Disposition": f'attachment; filename="{archivo}"',
                "X-Leads-Exportados": str(resultado.cantidad),
            },
        )

    # The panel does not run a round by hand: it would clash with what the
    # continuous loop is already doing. What it can do is pause a stage.
    # Finding new businesses has its own section: see `web/barrido.py`.

    # -------------------------------------------------------- steer the loop

    @app.get("/api/bucle")
    def estado_del_bucle():
        """What it is doing and what is paused.

        The objetivos part comes from `objetivos.json` and the stages part from
        the `ajustes` table: with the database down it still answers 200, with
        `etapas` as `null`. Same rule as `/api/resumen`: the half that can be
        seen is shown, and the half that cannot says so.
        """
        # Both imports go in here: `orquestador` pulls in the prospecting
        # engine, and the panel is started from the orchestrator, so at module
        # level it would be a circular import.
        from ..db import etapas_en_pausa
        from ..orquestador import cola_pendiente

        objetivos = objetivos_mod.cargar()

        salida = {
            "actividad": ACTIVIDAD.como_dict(),
            "estancado": RACHA.estancadas() if RACHA is not None else [],
            "objetivos": [
                {
                    "ciudad": o.ciudad,
                    "activo": o.activo,
                    "dias_desde_ultima": o.dias_desde_ultima(),
                }
                for o in objetivos
            ],
            "etapas": None,
        }

        try:
            with base():
                pausadas = etapas_en_pausa()
                # The same count the loop decides with, not a similar one: if
                # the screen says "12 to review" it has to be what the agent
                # sees.
                por_auditar = cola_pendiente()
        except BaseCaida as e:
            salida["base"] = como_dict(e)
            return salida

        cola = {"auditoria": por_auditar}
        salida["etapas"] = [
            {
                "clave": clave,
                "nombre": nombre,
                "que_hace": que_hace,
                "pausada": clave in pausadas,
                "en_cola": cola[clave],
            }
            for clave, (nombre, que_hace) in ETAPAS.items()
        ]
        return salida

    @app.post("/api/bucle/etapa")
    def pausar_una_etapa(cambio: CambioEtapa):
        """Pauses or resumes a single stage, without turning the whole agent off."""
        from ..db import pausar_etapa

        # The pause lives in the `ajustes` table: without a database there is
        # nowhere to write it, and answering "ok" without saving anything would
        # leave the owner believing the stage is paused while it keeps running.
        with base():
            try:
                pausadas = pausar_etapa(cambio.etapa, cambio.pausada)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
        return {"ok": True, "pausadas": sorted(pausadas)}

    # ------------------------------------------------------------ settings

    def _topes(cuales=None) -> dict:
        from ..cuota import PEDIDOS

        t = cuales or PEDIDOS
        diario, mensual = t.vigentes()
        rec_diario, rec_mensual = t.recomendados()
        return {
            "diario": diario,
            "mensual": mensual,
            "gratis_por_mes": t.gratis_por_mes,
            "paga": mensual > t.gratis_por_mes,
            "propios": t.propios(),
            "recomendado": {"diario": rec_diario, "mensual": rec_mensual},
        }

    @app.get("/api/config/google")
    def ver_topes_google():
        with base():
            return _topes()

    @app.post("/api/config/google")
    def cambiar_topes_google(topes: TopesGoogle):
        from ..cuota import guardar_topes_google

        with base():
            try:
                guardar_topes_google(topes.diario, topes.mensual, topes.acepto_cobro)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            return _topes()

    @app.delete("/api/config/google")
    def recomendar_topes_google():
        from ..cuota import borrar_topes_google

        with base():
            borrar_topes_google()
            return _topes()

    # Google map loads: same caps as the requests above, counted apart.
    def _topes_mapa() -> dict:
        from ..cuota import MAPA

        return {**_topes(MAPA), "uso": MAPA.uso()}

    @app.get("/api/config/mapa")
    def ver_topes_mapa():
        with base():
            return _topes_mapa()

    @app.post("/api/config/mapa")
    def cambiar_topes_mapa(topes: TopesGoogle):
        from ..cuota import MAPA

        with base():
            try:
                MAPA.guardar(topes.diario, topes.mensual, topes.acepto_cobro)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            return _topes_mapa()

    @app.delete("/api/config/mapa")
    def recomendar_topes_mapa():
        from ..cuota import MAPA

        with base():
            MAPA.borrar()
            return _topes_mapa()

    @app.post("/api/mapa/carga")
    def reservar_carga_mapa(_: PedidoDeCarga):
        """One Google map load: counted here, refused when a cap is reached.

        The JSON body is required on purpose: a page from another site can send
        a plain-text POST without asking, not a JSON one, so it cannot drain
        the cap.
        """
        from ..cuota import reservar_carga_del_mapa

        with base():
            return reservar_carga_del_mapa()

    def _pais() -> dict:
        from ..pais import pais_de_busqueda, pais_desde_panel, paises_validos

        return {
            "pais": pais_de_busqueda(),
            "desde_panel": pais_desde_panel(),
            "paises": paises_validos(),
        }

    @app.get("/api/config/pais")
    def ver_pais():
        with base():
            return _pais()

    @app.post("/api/config/pais")
    def cambiar_pais(elegido: PaisElegido):
        from ..pais import guardar_pais

        with base():
            try:
                guardar_pais(elegido.pais)
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            return _pais()

    @app.delete("/api/config/pais")
    def olvidar_pais():
        from ..pais import borrar_pais

        with base():
            borrar_pais()
            return _pais()

    # -------------------------------------------------------------- actions

    def _opciones(fuente: str) -> list[dict]:
        """A field's dropdown. The server builds it because it is the one that knows.

        The cities are the objetivos' and not the whole catalog's: they are the
        ones with data in the database, the only thing these actions can work
        with.
        """
        if fuente == "ciudades":
            return [{"valor": o.ciudad, "etiqueta": o.ciudad} for o in objetivos_mod.cargar()]
        if fuente == "rubros":
            from ..prospeccion.rubros import RUBROS

            return [
                {"valor": r.clave, "etiqueta": etiqueta_rubro(r.clave)}
                for r in sorted(RUBROS.values(), key=lambda r: r.etiqueta)
            ]
        return []

    def _ficha_de_accion(accion, s, hay_base: bool) -> dict:
        """The action as the screen sees it, with the reason it cannot run.

        Sending the reason along with the button is what avoids the worst case:
        pressing it and having it fail. An action without its API key or with
        the database down shows up disabled and saying what it is missing.
        """
        if accion.necesita_base and not hay_base:
            motivo = mensaje("acciones.sin_base")
        else:
            motivo = accion.requisito() if accion.requisito else None

        return {
            "clave": accion.clave,
            "nombre": accion.nombre,
            "que_hace": accion.que_hace,
            "consecuencia": accion.consecuencia,
            "escribe": accion.escribe,
            "simulacro": accion.simulacro,
            "tarda": accion.tarda,
            "costo": accion.costo(s) if accion.costo else "",
            "disponible": motivo is None,
            "motivo": motivo or "",
            "campos": [
                {
                    "clave": c.clave,
                    "etiqueta": c.etiqueta,
                    "tipo": c.tipo,
                    "por_defecto": c.por_defecto,
                    "ayuda": c.ayuda,
                    "opciones": _opciones(c.fuente),
                }
                for c in accion.campos
            ],
        }

    @app.get("/api/acciones")
    def listar_acciones():
        """The whole catalog: what can be done, and what cannot and why.

        It answers 200 with the database down on purpose, like `/api/resumen`:
        what needs saying at that moment is "these four cannot run now, and
        this is why", and a 503 would leave the screen empty.
        """
        from .acciones import ACCIONES, CORRIDAS, EN_OTRA_PAGINA, LO_HACE_EL_BUCLE, SOLO_TERMINAL

        try:
            with base() as s:
                # A trivial, explicit query: opening the session connects to
                # nothing (SQLAlchemy does it on the first query), so without
                # this a dead database would only be discovered inside one
                # action's cost notice, and only that one.
                s.execute(select(literal(1))).scalar()
                acciones = [_ficha_de_accion(a, s, True) for a in ACCIONES.values()]
                estado_base = {"disponible": True}
        except BaseCaida as e:
            acciones = [_ficha_de_accion(a, None, False) for a in ACCIONES.values()]
            estado_base = como_dict(e)

        return {
            "acciones": acciones,
            "corrida": CORRIDAS.como_dict(),
            # Same format as in `/api/resumen`: the front end already knows how
            # to draw the database-down banner from this key, whatever the endpoint.
            "base": estado_base,
            # What has NO button, with the terminal command next to it. Without
            # it the owner cannot tell whether the button is missing or there is
            # a reason.
            "lo_hace_el_bucle": LO_HACE_EL_BUCLE,
            "solo_terminal": SOLO_TERMINAL,
            "en_otra_pagina": EN_OTRA_PAGINA,
        }

    @app.get("/api/acciones/estado")
    def estado_de_la_accion():
        """How the running action is going. The page polls it every couple of
        seconds, so it does not touch the database."""
        from .acciones import CORRIDAS

        return CORRIDAS.como_dict()

    @app.post("/api/acciones/{clave}", status_code=202)
    def largar_accion(clave: str, pedido: LargarAccion):
        """Launches the action and answers right away. Progress is polled apart.

        202 and not 200: what comes back is "got it", not "done". A
        `rediagnosticar` takes several minutes, and holding the request open all
        that time leaves the browser spinning and gets cut off by any proxy in
        between.
        """
        from .acciones import ACCIONES, CORRIDAS, Contexto

        accion = ACCIONES.get(clave)
        if accion is None:
            raise HTTPException(404, mensaje("acciones.no_existe", clave=repr(clave)))

        motivo = accion.requisito() if accion.requisito else None
        if motivo:
            raise HTTPException(400, motivo)
        if accion.necesita_base:
            # Checked BEFORE starting the thread: with the database down, the
            # error would surface inside the run and the panel would show it as
            # "the action failed", when what is happening is that Supabase is
            # not answering.
            with base() as s:
                s.execute(select(literal(1))).scalar()

        simulacro = pedido.simulacro and accion.simulacro
        ctx = Contexto(dict(pedido.parametros), simulacro, CORRIDAS.progreso)
        if not CORRIDAS.largar(accion, ctx):
            raise HTTPException(409, mensaje("acciones.ocupado"))
        log.info("Acción %s largada desde el panel (simulacro=%s)", clave, simulacro)
        return {"ok": True, "clave": clave, "simulacro": simulacro}

    # GET /api/salud used to live here, the size of each Postgres table. No
    # screen showed it, and the decision it supports ("am I running out of
    # database?") is already answered by the card with the MB against the
    # plan limit.

    return app
