"""The panel's two languages on the server side: Spanish and English.

The panel says which one it wants in `Accept-Language` (`en*` -> English,
anything else or nothing -> Spanish). Server texts are built as `Texto`: a
plain Spanish `str` that also carries its English version. Everything that
treats it as a string (the CLI, the logs, `except ValueError`, the tests that
compare it with Spanish) keeps seeing exactly the Spanish text it saw before;
only the panel's JSON response swaps it for English, at the very end
(`traducir`). So a text built in a background thread (a sweep's progress, the
loop's activity) is shown in whatever language the panel asks with later,
and no thread ever needs to know the language of a request.
"""

from collections.abc import Callable, Iterable
from contextvars import ContextVar

from starlette.responses import JSONResponse

IDIOMAS = ("es", "en")
POR_DEFECTO = "es"

# The language of the request being answered. Only the response renders read
# it: nothing else depends on who asked.
_idioma: ContextVar[str] = ContextVar("idioma", default=POR_DEFECTO)


def idioma_de(accept_language: str | None) -> str:
    """'en' when the header's first language is English, else 'es'."""
    primero = (accept_language or "").split(",")[0].split(";")[0].strip().lower()
    return "en" if primero.startswith("en") else POR_DEFECTO


def idioma_actual() -> str:
    return _idioma.get()


class Texto(str):
    """A Spanish string that also knows how to say itself in English.

    `str(t)` returns the same `Texto`, so it survives `str(error)` and
    `str(resultado)`. Concatenating it yields a plain Spanish `str`: build
    whole sentences with `mensaje` instead.
    """

    clave: str
    params: dict
    en: str

    def __new__(cls, es: str, en: str | None = None, clave: str = "", params: dict | None = None):
        obj = super().__new__(cls, es)
        obj.en = es if en is None else en
        obj.clave = clave
        obj.params = params or {}
        return obj

    def __str__(self) -> str:
        return self

    def __reduce__(self):
        return (Texto, (str.__str__(self), self.en, self.clave, self.params))

    def en_idioma(self, idioma: str) -> str:
        return self.en if idioma == "en" else str.__str__(self)


def _en(valor, idioma: str):
    """A parameter as it goes into the text of `idioma`."""
    return valor.en_idioma(idioma) if isinstance(valor, Texto) else valor


def texto(clave: str, idioma: str = POR_DEFECTO, /, **params) -> str:
    """The catalog message `clave` in `idioma`, with its parameters."""
    plantilla = MENSAJES[clave][idioma if idioma in IDIOMAS else POR_DEFECTO]
    return plantilla.format(**{k: _en(v, idioma) for k, v in params.items()})


def mensaje(clave: str, /, **params) -> Texto:
    """The catalog message `clave`, Spanish as a string and English inside."""
    return Texto(texto(clave, "es", **params), texto(clave, "en", **params), clave, params)


def miles(n: int) -> Texto:
    """A count with its thousands separator: 10.000 / 10,000."""
    return Texto(f"{n:,}".replace(",", "."), f"{n:,}")


def unir(separador: str, partes: Iterable) -> Texto:
    """`separador.join(partes)`, keeping each part's English."""
    partes = list(partes)
    return Texto(
        separador.join(str.__str__(p) if isinstance(p, Texto) else str(p) for p in partes),
        separador.join(p.en if isinstance(p, Texto) else str(p) for p in partes),
    )


def traducir(valor, idioma: str):
    """`valor` with every `Texto` inside swapped for its `idioma` version."""
    if isinstance(valor, Texto):
        return valor.en_idioma(idioma)
    if idioma == POR_DEFECTO:
        # A Texto already is its Spanish: nothing to copy.
        return valor
    if isinstance(valor, dict):
        return {k: traducir(v, idioma) for k, v in valor.items()}
    if isinstance(valor, list | tuple):
        return [traducir(v, idioma) for v in valor]
    return valor


class ErrorConClave(ValueError):
    """A `ValueError` for the owner whose message is a catalog key.

    `str()` is the Spanish text, so every `except ValueError` and the CLI keep
    working; the panel gets the text in its own language.
    """

    def __init__(self, clave: str, /, **params) -> None:
        self.clave = clave
        self.params = params
        self.mensaje = mensaje(clave, **params)
        super().__init__(self.mensaje)


class RespuestaTraducida(JSONResponse):
    """The panel's JSON, with every `Texto` in the language the request asked for."""

    def render(self, content) -> bytes:
        return super().render(traducir(content, idioma_actual()))


class IdiomaDelPedido:
    """ASGI middleware: the request's `Accept-Language` for the response."""

    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cabecera = dict(scope.get("headers") or []).get(b"accept-language", b"")
        token = _idioma.set(idioma_de(cabecera.decode("latin-1")))
        try:
            await self.app(scope, receive, send)
        finally:
            _idioma.reset(token)


# --------------------------------------------------------------------------
# The catalog. One key per meaning, whole sentences with their variables.
# English is product English, not a word-for-word copy: rubro -> category,
# prospecto -> lead, barrido -> sweep, tope/cuota -> limit.
# --------------------------------------------------------------------------

MENSAJES: dict[str, dict[str, str]] = {
    # --- shared -----------------------------------------------------------
    "error.falta_ciudad": {"es": "Falta la ciudad", "en": "The city is missing."},
    "corrida.simulacro": {"es": "simulacro", "en": "dry run"},
    "corrida.en_serio": {"es": "en serio", "en": "for real"},
    "informe.todos": {"es": "TODOS", "en": "ALL"},
    "informe.fuentes": {
        "es": "Datos de: {fuentes}. Diagnóstico web: medición propia.",
        "en": "Data from: {fuentes}. Website diagnosis: our own measurement.",
    },
    "informe.fuente_osm": {
        "es": "OpenStreetMap, © colaboradores de OSM, ODbL",
        "en": "OpenStreetMap, © OpenStreetMap contributors, ODbL",
    },
    "informe.fuente_manual": {"es": "carga manual", "en": "manual entry"},
    # --- database down ----------------------------------------------------
    "base.titulo": {
        "es": "No me puedo conectar a la base de datos",
        "en": "I can't connect to the database",
    },
    "base.que_hacer.pausado": {
        "es": "Entrá a supabase.com y fijate que el proyecto no esté pausado. En el plan "
        "free se pausa solo después de una semana sin uso y el host deja de existir.",
        "en": "Go to supabase.com and check that the project isn't paused. On the free "
        "plan it pauses itself after a week without use, and its host stops existing.",
    },
    "base.que_hacer.url": {
        "es": "Revisá DATABASE_URL en el .env. Tiene que ser la del pooler "
        "(…pooler.supabase.com): la directa sólo resuelve por IPv6 y desde una "
        "conexión hogareña argentina no anda.",
        "en": "Check DATABASE_URL in .env. It must be the pooler's "
        "(…pooler.supabase.com): the direct one only resolves over IPv6 and doesn't "
        "work from most home connections.",
    },
    "base.que_hacer.esperar": {
        "es": "Si recién restauraste el proyecto, esperá un par de minutos y recargá: el "
        "host tarda en volver a resolver.",
        "en": "If you just restored the project, wait a couple of minutes and reload: "
        "the host takes a while to resolve again.",
    },
    # --- loop stages and activity -------------------------------------------
    "etapa.auditoria.nombre": {"es": "Revisar sus webs", "en": "Review their websites"},
    "etapa.auditoria.que_hace": {
        "es": "Entra al sitio de cada negocio y le busca el contacto.",
        "en": "Visits each business's website and looks for its contact details.",
    },
    "bucle.etapa_inexistente": {
        "es": "{etapa} no es una etapa del bucle",
        "en": "{etapa} is not a stage of the loop",
    },
    "actividad.revisando_webs": {"es": "Revisando sus webs", "en": "Reviewing their websites"},
    "actividad.ciclo_a_mano": {"es": "ciclo a mano", "en": "manual run"},
    "actividad.en_cola": {"es": "{n} en cola", "en": "{n} in the queue"},
    "ciclo.auditoria": {"es": "auditoría", "en": "audit"},
    "ciclo.agente_apagado": {"es": "(agente apagado)", "en": "(agent off)"},
    "ciclo.resultado": {
        "es": "{objetivo}: {nuevos} leads nuevos de {encontrados} encontrados, "
        "{auditados} auditados ({vendibles} vendibles)",
        "en": "{objetivo}: {nuevos} new leads out of {encontrados} found, "
        "{auditados} audited ({vendibles} sellable)",
    },
    "ciclo.error": {
        "es": "Ciclo con error en {objetivo}: {error}",
        "en": "Run failed in {objetivo}: {error}",
    },
    "auditoria.resumen": {
        "es": "Auditados {procesados}: {vendibles} vendibles ({solo_email} sólo por mail, "
        "{solo_perfil} sólo por perfil), {sin_contacto} sin contacto, {web_ok} con web OK "
        "(conservados), {web_viejas} con web vieja (remodelación), {cadenas} cadenas, "
        "{errores} errores{desglose}",
        "en": "Audited {procesados}: {vendibles} sellable ({solo_email} by email only, "
        "{solo_perfil} by profile only), {sin_contacto} with no contact, {web_ok} with a "
        "working website (kept), {web_viejas} with an outdated website (redesign market), "
        "{cadenas} chains, {errores} errors{desglose}",
    },
    # --- targets (cities) -----------------------------------------------------
    "objetivos.ya_cargada": {
        "es": "Esa ciudad ya está cargada",
        "en": "That city is already on the list.",
    },
    "objetivos.no_existe": {
        "es": "No existe esa ciudad en los objetivos",
        "en": "That city is not on the target list.",
    },
    "objetivos.es_rubro": {
        "es": "{ciudad} es un rubro, no una ciudad. Los objetivos son ciudades: se barren "
        "enteras y el rubro se asigna solo.",
        "en": "{ciudad} is a business category, not a city. Targets are cities: they are "
        "swept whole and each business gets its category automatically.",
    },
    "objetivos.no_encontrado": {
        "es": "No se encontró {ciudad} como lugar. Revisá cómo está escrito.",
        "en": "Couldn't find {ciudad} as a place. Check the spelling.",
    },
    "objetivos.no_barrida": {
        "es": "No existe {ciudad} entre las ciudades barridas",
        "en": "{ciudad} is not among the swept cities",
    },
    "pais.no_existe": {
        "es": "No existe el país «{pais}». Va el código de dos letras, como AR o UY.",
        "en": "There is no country “{pais}”. Use the two-letter code, like AR or UY.",
    },
    # --- leads and export -------------------------------------------------------
    "leads.no_existe": {"es": "No existe ese lead", "en": "That lead doesn't exist."},
    "exportar.formato": {
        "es": "Formato {formato} desconocido. Son csv o json.",
        "en": "Unknown format {formato}. It's csv or json.",
    },
    "exportar.diagnostico": {
        "es": "Diagnóstico {diagnostico} desconocido",
        "en": "Unknown diagnosis {diagnostico}",
    },
    "exportar.vacio": {
        "es": "Ningún lead de Overture pasa esos filtros",
        "en": "No Overture lead matches those filters",
    },
    # --- Google limits ------------------------------------------------------------
    "cuota.unidades.pedidos": {"es": "pedidos", "en": "requests"},
    "cuota.unidades.mapa": {"es": "cargas del mapa", "en": "map loads"},
    "cuota.cada_una.pedidos": {"es": "cada pedido", "en": "each request"},
    "cuota.cada_una.mapa": {"es": "cada carga", "en": "each load"},
    "cuota.topes_positivos": {
        "es": "Los topes tienen que ser números mayores que cero.",
        "en": "Both limits must be numbers greater than zero.",
    },
    "cuota.diario_mayor": {
        "es": "El tope por día no puede ser mayor que el del mes.",
        "en": "The daily limit can't be higher than the monthly one.",
    },
    "cuota.tope_maximo": {
        "es": "El tope máximo es {maximo} {unidades} por mes.",
        "en": "The highest limit allowed is {maximo} {unidades} a month.",
    },
    "cuota.acepto_cobro": {
        "es": "Google da {gratis} {unidades} gratis por mes; pasado eso, {cada_una} se "
        "cobra en tu cuenta de Google. Confirmá que lo aceptás para guardar un tope de "
        "{mensual} por mes.",
        "en": "Google gives {gratis} free {unidades} a month; past that, {cada_una} is "
        "billed to your Google account. Confirm that you accept this to save a limit of "
        "{mensual} a month.",
    },
    "cuota.mapa_sin_clave": {
        "es": "Falta la clave de Google en el .env (GOOGLE_MAPS_API_KEY, o GOOGLE_MAPS_JS_KEY "
        "para el mapa): sin clave no hay mapa de Google.",
        "en": "The Google key is missing from .env (GOOGLE_MAPS_API_KEY, or GOOGLE_MAPS_JS_KEY "
        "for the map): without a key there is no Google map.",
    },
    "cuota.mapa_tope_mes": {
        "es": "Se llegó al tope de cargas del mapa de Google del mes ({tope}). "
        "Se vuelve a ver el mes que viene, o subí el tope en Configuración.",
        "en": "This month's Google map load limit ({tope}) has been reached. The map comes "
        "back next month, or raise the limit in Settings.",
    },
    "cuota.mapa_tope_dia": {
        "es": "Se llegó al tope de cargas del mapa de Google por día ({tope}). "
        "Se vuelve a ver mañana, o subí el tope en Configuración.",
        "en": "Today's Google map load limit ({tope}) has been reached. The map comes back "
        "tomorrow, or raise the limit in Settings.",
    },
    "cuota.mapa_misma_clave": {
        "es": "El mapa usa la misma clave que Places (GOOGLE_MAPS_API_KEY). En Google "
        "Cloud, agregá Maps JavaScript API a las restricciones de API de esa clave, "
        "o poné una clave aparte para el mapa en GOOGLE_MAPS_JS_KEY.",
        "en": "The map uses the same key as Places (GOOGLE_MAPS_API_KEY). In Google Cloud, "
        "add Maps JavaScript API to that key's API restrictions, or set a separate key "
        "for the map in GOOGLE_MAPS_JS_KEY.",
    },
    "cuota.subi_variable": {"es": " o subí {variable}", "en": " or raise {variable}"},
    "cuota.agotada_corrida": {
        "es": "Alcanzado el tope de esta corrida ({limite} pedidos).",
        "en": "This run's limit ({limite} requests) has been reached.",
    },
    "cuota.agotada_dia": {
        "es": "Cuota diaria de {proveedor} agotada ({usados}/{cuota}). "
        "Se retoma mañana{sugerencia}.",
        "en": "Daily {proveedor} limit used up ({usados}/{cuota}). "
        "It resumes tomorrow{sugerencia}.",
    },
    "cuota.agotada_mes": {
        "es": "Cuota mensual de {proveedor} agotada ({usados}/{cuota}). "
        "Se retoma el mes que viene{sugerencia}.",
        "en": "Monthly {proveedor} limit used up ({usados}/{cuota}). "
        "It resumes next month{sugerencia}.",
    },
    # --- sweeps -------------------------------------------------------------------
    "barrido.nombre": {"es": "Barrido de {ciudad}", "en": "Sweep of {ciudad}"},
    "barrido.falta_google": {
        "es": "Falta GOOGLE_MAPS_API_KEY en el .env: sin key no se puede barrer. Se crea en "
        "console.cloud.google.com con billing habilitado, y después se reinicia el servicio.",
        "en": "GOOGLE_MAPS_API_KEY is missing from .env: without a key there is no sweep. "
        "Create one at console.cloud.google.com with billing enabled, then restart the "
        "service.",
    },
    "barrido.presupuesto_minimo": {
        "es": "El presupuesto tiene que ser de al menos un pedido.",
        "en": "The budget must be at least one request.",
    },
    "barrido.modo_inexistente": {
        "es": "No existe el modo de barrido «{modo}».",
        "en": "There is no “{modo}” sweep mode.",
    },
    "barrido.modo_desconocido": {
        "es": "No existe el modo de barrido {modo}",
        "en": "There is no {modo} sweep mode",
    },
    "barrido.ya_corriendo": {
        "es": "Ya hay un barrido corriendo. Esperá a que termine.",
        "en": "A sweep is already running. Wait for it to finish.",
    },
    "barrido.ciudad_en_curso": {
        "es": "Esa ciudad se está barriendo ahora. Esperá a que termine.",
        "en": "That city is being swept right now. Wait for it to finish.",
    },
    "barrido.sin_pedidos": {
        "es": "No quedan pedidos de Google.",
        "en": "There are no Google requests left.",
    },
    "barrido.lugar_no_disponible": {
        "es": "No se pudo buscar el lugar. Probá de nuevo en un rato.",
        "en": "Couldn't look up the place. Try again in a little while.",
    },
    "barrido.rubro_inexistente": {
        "es": "No existe el rubro {rubros} en el catálogo",
        "en": "The category {rubros} is not in the catalog",
    },
    "barrido.calificacion": {
        "es": "La calificación mínima tiene que ir de 0 a 5, de a medio punto (llegó {valor}).",
        "en": "The minimum rating must be between 0 and 5, in half-point steps (got {valor}).",
    },
    "barrido.nivel_precio_inexistente": {
        "es": "No existe el nivel de precio {niveles}",
        "en": "There is no price level {niveles}",
    },
    "barrido.zona_sin_filtros": {
        "es": "El barrido por zona trae todo y se filtra después en la base: no lleva rubros "
        "ni filtros de búsqueda. Para elegirlos, usá el barrido por rubros.",
        "en": "An area sweep brings in everything and you filter it later in the database: "
        "it takes no categories or search filters. To choose them, use the "
        "sweep by category.",
    },
    "barrido.sin_pedidos_mes": {
        "es": "Ya se usaron los {tope} pedidos de Google de este mes. "
        "Se puede volver a barrer el mes que viene.",
        "en": "This month's {tope} Google requests are used up. You can sweep again next month.",
    },
    "barrido.sin_pedidos_hoy": {
        "es": "Ya se usaron los {tope} pedidos de Google de hoy. Se puede seguir mañana.",
        "en": "Today's {tope} Google requests are used up. You can continue tomorrow.",
    },
    "barrido.rubros_ya_barridos": {
        "es": "Los rubros elegidos ya están barridos en {ciudad}: no se mandó ningún pedido. "
        "Para barrerla otra vez de cero, usá «reiniciar».",
        "en": "The chosen categories are already swept in {ciudad}: no request was sent. "
        "To sweep it again from scratch, use “reset”.",
    },
    "barrido.zona_ya_barrida": {
        "es": "La zona de {ciudad} ya está barrida entera: no se mandó ningún pedido. "
        "Para barrerla otra vez de cero, usá «reiniciar».",
        "en": "The whole area of {ciudad} is already swept: no request was sent. "
        "To sweep it again from scratch, use “reset”.",
    },
    "barrido.base_llena": {
        "es": "La base está al {porcentaje}%: no se barre para no llenarla. "
        "Liberá espacio en tu base de datos y probá de nuevo.",
        "en": "The database is {porcentaje}% full: the sweep won't run so it doesn't fill "
        "up. Free up space in your database and try again.",
    },
    "barrido.terminado": {
        "es": "{ciudad}: barrido terminado con {pedidos} pedidos, {nuevos} negocios nuevos.",
        "en": "{ciudad}: sweep finished with {pedidos} requests, {nuevos} new businesses.",
    },
    "barrido.parcial": {
        "es": "{ciudad}: se usaron {pedidos} pedidos y entraron {nuevos} negocios "
        "nuevos{motivo}.{donde} Faltan {faltan} rubros; se puede retomar cuando quieras.",
        "en": "{ciudad}: {pedidos} requests used and {nuevos} new businesses "
        "added{motivo}.{donde} {faltan} categories left; you can resume whenever you like.",
    },
    "barrido.parcial_motivo": {"es": " ({corte})", "en": " ({corte})"},
    "barrido.parcial_donde": {
        "es": " Quedó en {rubro}, celda {celda}/{celdas}.",
        "en": " It stopped at {rubro}, cell {celda}/{celdas}.",
    },
    "barrido.zona_terminada": {
        "es": "{ciudad}: zona barrida entera con {pedidos} pedidos, {nuevos} negocios nuevos.",
        "en": "{ciudad}: whole area swept with {pedidos} requests, {nuevos} new businesses.",
    },
    "barrido.zona_parcial": {
        "es": "{ciudad}: se usaron {pedidos} pedidos y entraron {nuevos} negocios "
        "nuevos.{motivo} Quedan {zonas} zonas por barrer; se puede retomar cuando quieras.",
        "en": "{ciudad}: {pedidos} requests used and {nuevos} new businesses "
        "added.{motivo} {zonas} areas left to sweep; you can resume whenever you like.",
    },
    "barrido.progreso_rubro": {
        "es": "{rubro} · celda {celda}/{celdas} · {pedidos} pedidos",
        "en": "{rubro} · cell {celda}/{celdas} · {pedidos} requests",
    },
    "barrido.progreso_zona": {
        "es": "Toda la zona · {negocios} negocios · {celdas} celdas por mirar · {pedidos} pedidos",
        "en": "Whole area · {negocios} businesses · {celdas} cells to go · {pedidos} requests",
    },
    "barrido.google_no_respondio": {
        "es": "Google no respondió: {error}",
        "en": "Google didn't respond: {error}",
    },
    "barrido.revisando_webs": {
        "es": "Revisando las webs de {nuevos} negocios nuevos",
        "en": "Reviewing the websites of {nuevos} new businesses",
    },
    "barrido.webs_revisadas": {
        "es": "Webs revisadas: {procesados} ({vendibles} para contactar)",
        "en": "Websites reviewed: {procesados} ({vendibles} to contact)",
    },
    "barrido.webs_no_revisadas": {
        "es": "No se pudieron revisar las webs ({error}); se puede correr «leadhunter auditar».",
        "en": "The websites couldn't be reviewed ({error}); you can run “leadhunter auditar”.",
    },
    "barrido.rubros_terminados": {
        "es": "Rubros terminados: {rubros}",
        "en": "Categories finished: {rubros}",
    },
    "barrido.rubros_faltan": {"es": "Rubros que faltan: {n}", "en": "Categories left: {n}"},
    # --- the Actions page -------------------------------------------------------------
    "acciones.sin_base": {
        "es": "La base no responde y esta acción la necesita.",
        "en": "The database isn't responding and this action needs it.",
    },
    "acciones.resultado_solo_redes": {
        "es": "Revisados {revisados} leads SOLO_REDES: {pasaron} pasaron a SIN_WEB, "
        "{siguen} tenían un perfil real.",
        "en": "Checked {revisados} “social media only” leads: {pasaron} moved to no website, "
        "{siguen} had a real profile.",
    },
    "acciones.resultado_web_vieja": {
        "es": "Revisados {revisados} leads con web sana: {vieja} pasaron a WEB_VIEJA, "
        "{ok} siguen WEB_OK, {otra} hoy dan otro diagnóstico (se dejaron como estaban), "
        "{errores} no se pudieron revisar",
        "en": "Checked {revisados} leads with a working website: {vieja} moved to outdated "
        "website, {ok} still have a working website, {otra} now get another diagnosis "
        "(left as they were), {errores} could not be checked",
    },
    "acciones.resultado_web_vieja_interrumpido": {
        "es": "{resultado} (interrumpido: lo que falta se retoma en la próxima corrida)",
        "en": "{resultado} (interrupted: the rest is picked up on the next run)",
    },
    "acciones.nota_simulacro": {
        "es": "Esto fue un simulacro: no se tocó ningún diagnóstico.",
        "en": "This was a dry run: no diagnosis was changed.",
    },
    "acciones.nota_web_vieja": {
        "es": "Los WEB_VIEJA siguen en NO_VENDIBLE: son el mercado de remodelación, "
        "no el de hacer una web de cero.",
        "en": "Outdated websites stay out of the main list: they are a redesign market, "
        "not one for building a website from scratch.",
    },
    "acciones.progreso_solo_redes": {
        "es": "revisando los SOLO_REDES uno por uno",
        "en": "checking the “social media only” leads one by one",
    },
    "acciones.progreso_web_vieja": {
        "es": "bajando el HTML de hasta {limite} sitios",
        "en": "downloading the HTML of up to {limite} sites",
    },
    "acciones.progreso_web_vieja_todos": {
        "es": "bajando el HTML de hasta todos los sitios",
        "en": "downloading the HTML of every site",
    },
    "acciones.no_existe": {"es": "No existe la acción {clave}", "en": "There is no {clave} action"},
    "acciones.ocupado": {
        "es": "Ya hay una acción corriendo. Esperá a que termine: dos a la vez "
        "se pisan entre ellas.",
        "en": "Another action is already running. Wait for it to finish: two at once "
        "would get in each other's way.",
    },
    "acciones.falta_google": {
        "es": "Falta GOOGLE_MAPS_API_KEY en el .env: sin key no hay a quién preguntarle.",
        "en": "GOOGLE_MAPS_API_KEY is missing from .env: without a key there is no one to ask.",
    },
    "acciones.costo_comparar": {
        "es": "Gasta requests de Google: las que digas de presupuesto, y ni una más.",
        "en": "Spends Google requests: as many as your budget says, and not one more.",
    },
    "acciones.tarda.segundos": {"es": "segundos", "en": "seconds"},
    "acciones.tarda.par_de_minutos": {"es": "un par de minutos", "en": "a couple of minutes"},
    "acciones.tarda.minutos_con_red": {
        "es": "minutos, y usa red: baja un sitio por lead",
        "en": "minutes, and it uses the network: it downloads one site per lead",
    },
    "acciones.tarda.menos_de_un_minuto": {"es": "menos de un minuto", "en": "under a minute"},
    "acciones.rediagnosticar.nombre": {
        "es": "Recalcular los «sólo redes»",
        "en": "Recheck the “social media only” leads",
    },
    "acciones.rediagnosticar.que_hace": {
        "es": "Vuelve a mirar los leads marcados SOLO_REDES con el criterio "
        "nuevo: un Facebook numérico que nadie verificó ya no cuenta como red.",
        "en": "Looks again at the leads marked SOLO_REDES with the new rule: a numeric "
        "Facebook page nobody verified no longer counts as a social profile.",
    },
    "acciones.rediagnosticar.consecuencia": {
        "es": "Los que no tenían un perfil de verdad pasan a SIN_WEB.",
        "en": "Those without a real profile move to SIN_WEB.",
    },
    "acciones.web_vieja.nombre": {
        "es": "Buscar webs viejas entre las que dimos por buenas",
        "en": "Find outdated websites among the ones we marked as fine",
    },
    "acciones.web_vieja.que_hace": {
        "es": "Vuelve a bajar el HTML de cada lead con web sana y busca señales "
        "de que la página es de hace diez años.",
        "en": "Downloads the HTML of every lead with a working website again and looks for "
        "signs that the page is ten years old.",
    },
    "acciones.web_vieja.consecuencia": {
        "es": "Los que dan viejo pasan a WEB_VIEJA y quedan en la base como "
        "NO_VENDIBLE: son el mercado de remodelación.",
        "en": "The outdated ones move to WEB_VIEJA and stay in the database as "
        "NO_VENDIBLE: they are the redesign market.",
    },
    "acciones.web_vieja.limite": {"es": "Cuántos sitios revisar", "en": "How many sites to check"},
    "acciones.web_vieja.limite_ayuda": {"es": "0 = todos.", "en": "0 = all of them."},
    "acciones.comparar.nombre": {
        "es": "Probar qué proveedor trae más negocios",
        "en": "Test which provider finds the most businesses",
    },
    "acciones.comparar.que_hace": {
        "es": "Busca lo mismo en cada proveedor y cuenta cuántos negocios "
        "CONTACTABLES devuelve cada uno.",
        "en": "Runs the same search on every provider and counts how many REACHABLE "
        "businesses each one returns.",
    },
    "acciones.comparar.consecuencia": {
        "es": "No guarda nada: es una medición para decidir con qué proveedor conviene barrer.",
        "en": "Saves nothing: it's a measurement to decide which provider to sweep with.",
    },
    "acciones.campo.rubro": {"es": "Rubro", "en": "Category"},
    "acciones.campo.rubro_ayuda": {
        "es": "Del catálogo del agente.",
        "en": "From the agent's catalog.",
    },
    "acciones.campo.ciudad": {"es": "Ciudad", "en": "City"},
    "acciones.campo.ciudad_ayuda": {
        "es": "Como figura en los objetivos.",
        "en": "As it appears in the target list.",
    },
    "acciones.comparar.presupuesto": {
        "es": "Tope de requests a Google",
        "en": "Google request limit",
    },
    "acciones.comparar.presupuesto_ayuda": {
        "es": "Es el gasto máximo de esta prueba.",
        "en": "It's the most this test will spend.",
    },
    "acciones.censo.nombre": {
        "es": "La lista de una ciudad para salir a caminar",
        "en": "A city's list to check on foot",
    },
    "acciones.censo.que_hace": {
        "es": "Todo lo que la base tiene de una ciudad, ordenado por dirección.",
        "en": "Everything the database has for a city, sorted by address.",
    },
    "acciones.censo.consecuencia": {
        "es": "No toca nada. Sirve para medir el agujero de cobertura: los "
        "negocios que ves caminando y no están en la lista no están en ningún dataset.",
        "en": "Changes nothing. It measures the coverage gap: the businesses you see on "
        "the street that aren't on the list aren't in any dataset.",
    },
    "acciones.censo.calle": {"es": "Filtrar por calle", "en": "Filter by street"},
    "acciones.censo.calle_ayuda": {
        "es": "Un pedazo de la dirección. Conviene: una ciudad entera no se camina.",
        "en": "Part of the address. Worth it: nobody walks a whole city.",
    },
    "acciones.salud.nombre": {"es": "Cuánto pesa la base", "en": "How big the database is"},
    "acciones.salud.que_hace": {
        "es": "El tamaño de cada tabla y cuánto margen queda del plan free de Supabase.",
        "en": "The size of each table and how much room is left on Supabase's free plan.",
    },
    "acciones.salud.consecuencia": {
        "es": "No toca nada. El plan free son 500 MB y el agente deja de "
        "prospectar antes de llenarlo.",
        "en": "Changes nothing. The free plan is 500 MB and the agent stops looking for "
        "leads before it fills up.",
    },
    "acciones.bucle.auditar.nombre": {"es": "Revisar sus webs", "en": "Review their websites"},
    "acciones.bucle.auditar.por_que": {
        "es": "El bucle audita todo lo que encuentra, sin parar, mientras haya cola.",
        "en": "The loop audits everything it finds, nonstop, while there is a queue.",
    },
    "acciones.bucle.ciclo.nombre": {"es": "Una vuelta completa", "en": "One full round"},
    "acciones.bucle.ciclo.por_que": {
        "es": "Es una vuelta de auditoría, lo que el bucle hace de corrido. "
        "Correrlo aparte le pelea la conexión a Supabase al agente que ya está trabajando.",
        "en": "It's one audit round, which the loop does nonstop. Running it separately "
        "fights the agent that is already working for the Supabase connection.",
    },
    "acciones.terminal.servicio.nombre": {"es": "Arrancar el agente", "en": "Start the agent"},
    "acciones.terminal.servicio.por_que": {
        "es": "Es el proceso que sostiene todo, este panel incluido. Si lo estás "
        "viendo, ya está corriendo.",
        "en": "It's the process that runs everything, this panel included. If you are "
        "seeing this, it's already running.",
    },
    "acciones.terminal.panel.nombre": {
        "es": "Arrancar sólo el panel",
        "en": "Start only the panel",
    },
    "acciones.terminal.panel.por_que": {"es": "Es esta pantalla.", "en": "It's this screen."},
    "acciones.pagina.informe": {
        "es": "El informe de brecha digital",
        "en": "The digital gap report",
    },
    "acciones.pagina.exportar": {"es": "Bajar el dataset", "en": "Download the dataset"},
    "acciones.pagina.leads": {"es": "Ver los leads", "en": "See the leads"},
    "acciones.pagina.ver": {"es": "La ficha de un lead", "en": "A lead's details"},
    "acciones.pagina.rendimiento": {
        "es": "Qué rubro rinde",
        "en": "Which category pays off",
    },
    "acciones.pagina.estado": {"es": "El embudo", "en": "The funnel"},
    "acciones.pagina.prospectar": {
        "es": "Buscar negocios en una ciudad",
        "en": "Find businesses in a city",
    },
    "acciones.pagina.objetivos": {"es": "Las ciudades barridas", "en": "The swept cities"},
    "acciones.pagina.config": {"es": "Cómo está armado", "en": "How it's set up"},
    "acciones.pagina.rubros": {
        "es": "Los rubros del catálogo",
        "en": "The catalog's categories",
    },
    # --- Google price levels ---------------------------------------------------------
    "precio.inexpensive": {"es": "Económico", "en": "Inexpensive"},
    "precio.moderate": {"es": "Moderado", "en": "Moderate"},
    "precio.expensive": {"es": "Caro", "en": "Expensive"},
    "precio.very_expensive": {"es": "Muy caro", "en": "Very expensive"},
}
