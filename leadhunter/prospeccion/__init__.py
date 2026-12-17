"""Prospecting engine: finds businesses by rubro and zone."""

from .base import NegocioCrudo, Proveedor, Zona
from .rubros import RUBROS, Rubro, buscar_rubro

__all__ = ["NegocioCrudo", "Proveedor", "Zona", "RUBROS", "Rubro", "buscar_rubro"]
