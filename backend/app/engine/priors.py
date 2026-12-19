"""Contrato de priors entre el motor y los datos.

El motor no sabe de donde salen los priors: en la fase 1 vienen de core_builds.json y en la
fase 2 de app/stats/priors.py (SQLite con Match-V5). Asi el motor sigue siendo testeable sin red
ni base de datos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class PriorResult:
    weights: dict[int, float] = field(default_factory=dict)
    """item -> 0..1; el motor lo suma como 0.8 * peso."""

    reasons: dict[int, str] = field(default_factory=dict)
    """item -> razon en español para mostrar en la UI."""

    pool_ids: set[int] | None = None
    """Si no es None, reemplaza el pool de candidatos por los ítems que la gente sí compra."""

    patch: str | None = None
    """De qué parche salieron los datos: puede no ser el actual si el nuevo aún no tiene muestra."""


class Priors(Protocol):
    def for_champion(self, version: str, champion: str, enemy_conditions: set[str]) -> PriorResult | None:
        """None = sin datos suficientes: el motor se queda con sus reglas."""
        ...

    def game_minutes(self, map_key: str = "aram") -> float | None:
        """Cuanto dura una partida de ese mapa, en minutos (mediana). None = sin datos.

        Lo necesita el motor para saber cuanto le queda a la partida, y con eso cuanto va a poder
        cargar un item que se potencia. Es un numero que cambia con los parches y que no se
        parece entre mapas, asi que se mide por mapa y no se escribe a mano.
        """
        ...
