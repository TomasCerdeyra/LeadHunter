"""Cortafuegos de cuota para las APIs que cobran.

Cuenta cada request a Google Places en la tabla `uso_api`, con un tope diario y
otro mensual. El mensual existe porque teléfono y web caen en el SKU Enterprise,
que tiene 1.000 requests gratis por mes: pasado eso, cada 1.000 se pagan.

Las cargas del mapa de Google (Maps JavaScript API) se cuentan aparte, como
`google_mapa`, con sus propios topes: Google da 10.000 gratis por mes.
"""

import threading
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select

from .config import get_config
from .db import consumo_hoy, get_ajuste, registrar_uso, sesion
from .logging_setup import get_logger
from .models import Ajuste, UsoApi

log = get_logger(__name__)

# Google's free tier for the SKU the sweeps use (phone and website are
# Enterprise fields): 1,000 requests a month. Past that, every request is billed.
GRATIS_POR_MES = 1000
# Google's free tier for map loads (Maps JavaScript API, Dynamic Maps SKU).
GRATIS_POR_MES_MAPA = 10_000
# A ceiling against typos: 100000 instead of 1000 is a four-figure bill.
TOPE_MAXIMO = 100_000

# The caps set from the panel live in `ajustes` and win over the `.env`: the
# owner changes them without touching a file or restarting the service.
AJUSTE_DIARIO = "google_cuota_diaria"
AJUSTE_MENSUAL = "google_cuota_mensual"


def _entero(crudo: str, por_defecto: int) -> int:
    try:
        valor = int(crudo)
    except ValueError:
        return por_defecto
    return valor if valor > 0 else por_defecto


@dataclass(frozen=True)
class Topes:
    """Daily and monthly caps for one billed Google product, editable from the panel."""

    proveedor: str  # row name in `uso_api`
    ajuste_diario: str
    ajuste_mensual: str
    campo_diario: str  # `Config` field holding the `.env` value
    campo_mensual: str
    gratis_por_mes: int
    unidades: str  # "pedidos", in the owner's messages
    cada_una: str  # "cada pedido"
    nombre: str  # "de Google", for the log

    def recomendados(self) -> tuple[int, int]:
        c = get_config()
        return getattr(c, self.campo_diario), getattr(c, self.campo_mensual)

    def propios(self) -> bool:
        return bool(get_ajuste(self.ajuste_diario) or get_ajuste(self.ajuste_mensual))

    def vigentes(self) -> tuple[int, int]:
        """(daily, monthly) caps in force: the panel's if set, else the `.env`'s."""
        env_diario, env_mensual = self.recomendados()
        diario = _entero(get_ajuste(self.ajuste_diario), env_diario)
        mensual = _entero(get_ajuste(self.ajuste_mensual), env_mensual)
        # The API validates before saving; these limits also hold for a value
        # written straight into the base. The `.env` values are taken as they are.
        if self.propios():
            mensual = min(mensual, TOPE_MAXIMO)
            diario = min(diario, mensual)
        return diario, mensual

    def guardar(self, diario: int, mensual: int, acepto_cobro: bool = False) -> None:
        """Saves both caps, or raises `ValueError` with a message for the owner.

        Nothing is saved unless both are valid, and a monthly cap above the free
        tier needs `acepto_cobro`: it is the line between free and paid.
        """
        if diario < 1 or mensual < 1:
            raise ValueError("Los topes tienen que ser números mayores que cero.")
        if diario > mensual:
            raise ValueError("El tope por día no puede ser mayor que el del mes.")
        if mensual > TOPE_MAXIMO:
            raise ValueError(f"El tope máximo es {_miles(TOPE_MAXIMO)} {self.unidades} por mes.")
        if mensual > self.gratis_por_mes and not acepto_cobro:
            raise ValueError(
                f"Google da {_miles(self.gratis_por_mes)} {self.unidades} gratis por mes; "
                f"pasado eso, {self.cada_una} se cobra en tu cuenta de Google. Confirmá "
                f"que lo aceptás para guardar un tope de {mensual} por mes."
            )
        with sesion() as s:
            for clave, valor in ((self.ajuste_diario, diario), (self.ajuste_mensual, mensual)):
                fila = s.get(Ajuste, clave)
                if fila is None:
                    s.add(Ajuste(clave=clave, valor=str(valor)))
                else:
                    fila.valor = str(valor)
        log.info("Topes %s desde el panel: %d por día, %d por mes", self.nombre, diario, mensual)

    def borrar(self) -> None:
        """Back to the `.env` caps."""
        with sesion() as s:
            for clave in (self.ajuste_diario, self.ajuste_mensual):
                if (fila := s.get(Ajuste, clave)) is not None:
                    s.delete(fila)
        log.info("Topes %s: vuelven a los del .env", self.nombre)

    def uso(self) -> dict:
        """Used, cap and remaining, for today and this month."""
        diario, mensual = self.vigentes()
        with sesion() as s:
            hoy = consumo_hoy(s, self.proveedor)
        mes = consumo_del_mes(self.proveedor)
        return {
            "mes": {"usados": mes, "tope": mensual, "quedan": max(0, mensual - mes)},
            "hoy": {"usados": hoy, "tope": diario, "quedan": max(0, diario - hoy)},
        }


def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


PEDIDOS = Topes(
    proveedor="google",
    ajuste_diario=AJUSTE_DIARIO,
    ajuste_mensual=AJUSTE_MENSUAL,
    campo_diario="google_cuota_diaria",
    campo_mensual="google_cuota_mensual",
    gratis_por_mes=GRATIS_POR_MES,
    unidades="pedidos",
    cada_una="cada pedido",
    nombre="de Google",
)
MAPA = Topes(
    proveedor="google_mapa",
    ajuste_diario="google_mapa_cuota_diaria",
    ajuste_mensual="google_mapa_cuota_mensual",
    campo_diario="google_mapa_cuota_diaria",
    campo_mensual="google_mapa_cuota_mensual",
    gratis_por_mes=GRATIS_POR_MES_MAPA,
    unidades="cargas del mapa",
    cada_una="cada carga",
    nombre="del mapa de Google",
)


def topes_google() -> tuple[int, int]:
    """(daily, monthly) Places caps in force: the panel's if set, else the `.env`'s."""
    return PEDIDOS.vigentes()


def hay_topes_propios() -> bool:
    return PEDIDOS.propios()


def guardar_topes_google(diario: int, mensual: int, acepto_cobro: bool = False) -> None:
    PEDIDOS.guardar(diario, mensual, acepto_cobro)


def borrar_topes_google() -> None:
    PEDIDOS.borrar()


def topes_mapa() -> tuple[int, int]:
    """(daily, monthly) map-load caps in force."""
    return MAPA.vigentes()


# The panel runs as one process: this lock makes check-then-count atomic, so
# simultaneous reservations cannot pass the cap.
_reservando = threading.Lock()


def reservar_carga_del_mapa() -> dict:
    """Counts one Google map load and hands out the browser key, or says why not.

    The panel calls this before every `new google.maps.Map`: Google bills each
    one. Nothing is counted when the answer is no; `causa` says why
    ("sin_clave", "tope_mes", "tope_dia") so the panel shows the right notice.
    """
    with _reservando:
        return _reservar_carga()


def _reservar_carga() -> dict:
    c = get_config()
    uso = MAPA.uso()
    clave = c.google_maps_js_key or c.google_maps_api_key
    causa = motivo = ""
    if not clave:
        causa = "sin_clave"
        motivo = (
            "Falta la clave de Google en el .env (GOOGLE_MAPS_API_KEY, o GOOGLE_MAPS_JS_KEY "
            "para el mapa): sin clave no hay mapa de Google."
        )
    elif uso["mes"]["quedan"] <= 0:
        causa = "tope_mes"
        motivo = (
            f"Se llegó al tope de cargas del mapa de Google del mes ({_miles(uso['mes']['tope'])}). "
            "Se vuelve a ver el mes que viene, o subí el tope en Configuración."
        )
    elif uso["hoy"]["quedan"] <= 0:
        causa = "tope_dia"
        motivo = (
            f"Se llegó al tope de cargas del mapa de Google por día ({_miles(uso['hoy']['tope'])}). "
            "Se vuelve a ver mañana, o subí el tope en Configuración."
        )
    if motivo:
        return {
            "ok": False,
            "clave": "",
            "aviso": "",
            "causa": causa,
            "motivo": motivo,
            "uso": uso,
        }
    with sesion() as s:
        registrar_uso(s, MAPA.proveedor)
    aviso = (
        ""
        if c.google_maps_js_key
        else "El mapa usa la misma clave que Places (GOOGLE_MAPS_API_KEY). En Google "
        "Cloud, agregá Maps JavaScript API a las restricciones de API de esa clave, "
        "o poné una clave aparte para el mapa en GOOGLE_MAPS_JS_KEY."
    )
    return {
        "ok": True,
        "clave": clave,
        "aviso": aviso,
        "causa": "",
        "motivo": "",
        "uso": MAPA.uso(),
    }


class CuotaAgotada(RuntimeError):
    """Se llegó a un tope de requests (corrida, día o mes). Corta la corrida, no es un error."""


def consumo_del_mes(proveedor: str, hoy: date | None = None) -> int:
    """Requests de `proveedor` en el mes calendario de `hoy`."""
    # `fecha` is stored as YYYY-MM-DD, so the month is a string prefix.
    prefijo = (hoy or date.today()).strftime("%Y-%m-")
    with sesion() as s:
        total = s.scalar(
            select(func.coalesce(func.sum(UsoApi.requests), 0)).where(
                UsoApi.proveedor == proveedor, UsoApi.fecha.like(f"{prefijo}%")
            )
        )
    return int(total or 0)


class ControlDeCuota:
    """Un contador diario por proveedor, con tope duro diario y, opcional, mensual.

    El tope mensual sale de los términos de Google: los campos que usamos caen en
    el SKU Enterprise, que trae 1.000 requests gratis por mes.

    `limite_corrida` es un segundo techo, en memoria y por instancia, para poder
    probar sin miedo: `comparar` lo usa para gastar diez requests y no doscientos.
    """

    def __init__(
        self,
        proveedor: str,
        cuota_diaria: int,
        limite_corrida: int | None = None,
        variable_env: str = "",
        cuota_mensual: int | None = None,
        variable_env_mensual: str = "",
    ) -> None:
        self.proveedor = proveedor
        self.cuota_diaria = cuota_diaria
        self.cuota_mensual = cuota_mensual
        self.variable_env_mensual = variable_env_mensual
        self.limite_corrida = limite_corrida
        self.variable_env = variable_env
        self.requests_hechas = 0

    def verificar(self) -> int:
        """Devuelve el consumo de hoy, o levanta `CuotaAgotada`."""
        if self.limite_corrida is not None and self.requests_hechas >= self.limite_corrida:
            raise CuotaAgotada(
                f"Alcanzado el tope de esta corrida ({self.limite_corrida} pedidos)."
            )
        with sesion() as s:
            usados = consumo_hoy(s, self.proveedor)
        if usados >= self.cuota_diaria:
            sugerencia = f" o subí {self.variable_env}" if self.variable_env else ""
            raise CuotaAgotada(
                f"Cuota diaria de {self.proveedor} agotada ({usados}/{self.cuota_diaria}). "
                f"Se retoma mañana{sugerencia}."
            )
        if self.cuota_mensual is not None:
            del_mes = consumo_del_mes(self.proveedor)
            if del_mes >= self.cuota_mensual:
                sugerencia = (
                    f" o subí {self.variable_env_mensual}" if self.variable_env_mensual else ""
                )
                raise CuotaAgotada(
                    f"Cuota mensual de {self.proveedor} agotada "
                    f"({del_mes}/{self.cuota_mensual}). Se retoma el mes que viene{sugerencia}."
                )
        return usados

    def contar(self, cantidad: int = 1) -> None:
        self.requests_hechas += cantidad
        with sesion() as s:
            registrar_uso(s, self.proveedor, cantidad)
