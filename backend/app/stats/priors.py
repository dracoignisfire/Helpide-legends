"""Priors reales desde /cache/stats.sqlite (fase 2).

Implementa engine.priors.Priors: le da al motor el pool de items que la gente si compra con ese
campeon, un peso por item y la razon explicable ("Gana 54 % contra equipos con mucha curacion").
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..engine.priors import PriorResult
from ..engine.profiles import CONDITION_LABELS, CONDITIONS
from .db import QUEUES_BY_MAP, patch_key


def _version_key(patch: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in patch.split('.'))


def _patch_distance(a: str, b: str) -> int:
    """Cuantos parches menores separan a de b (asume la numeracion temporada.parche de Riot)."""
    ka, kb = _version_key(a), _version_key(b)
    if ka[:1] != kb[:1]:  # cambio de temporada: se trata como lejano
        return 99
    return abs(kb[1] - ka[1]) if len(ka) > 1 and len(kb) > 1 else 99

log = logging.getLogger(__name__)

# Winrate bayesiano: se parte de 50 % con el peso de k partidas, para que 3 victorias de 3 no den 100 %.
BAYES_PRIOR = 0.5
BAYES_K = 20
# Debajo de esto no se menciona un winrate condicionado: la muestra no alcanza.
MIN_COND_PICKS = 50
# Un item que aparece en la mitad de las partidas ya cuenta como "siempre se compra".
FULL_PICK_RATE = 0.5
# Una ventaja de 5 puntos de winrate es el maximo que mueve el peso.
EDGE_SCALE = 0.05
# Al entrar un parche nuevo la base queda sin datos de ese parche por dias. Antes que quedarse
# sin priors se usa el parche anterior, pero UNO solo y diciendolo en la razon.
MAX_PATCHES_BACK = 1


def bayesian_winrate(wins: int, picks: int, k: int = BAYES_K, prior: float = BAYES_PRIOR) -> float:
    return (wins + prior * k) / (picks + k) if picks + k > 0 else prior


@dataclass(frozen=True)
class ItemPrior:
    item: int
    picks: int
    pick_rate: float
    winrate: float
    cond: dict[str, tuple[int, float]]  # condicion -> (picks, winrate bayesiano)

    @property
    def weight(self) -> float:
        popularity = min(1.0, self.pick_rate / FULL_PICK_RATE)
        edge = max(-1.0, min(1.0, (self.winrate - 0.5) / EDGE_SCALE))
        return max(0.0, round(0.8 * popularity + 0.2 * edge, 4))

    def reason(self, enemy_conditions: set[str]) -> str:
        """Prefiere el winrate condicionado cuando el perfil enemigo coincide y hay muestra.

        El orden de CONDITIONS desempata para que la razon no cambie entre reinicios.
        """
        candidatos = [(c, *self.cond[c]) for c in CONDITIONS
                      if c in enemy_conditions and c in self.cond and self.cond[c][0] >= MIN_COND_PICKS]
        candidatos.sort(key=lambda row: (-abs(row[2] - 0.5), -row[1]))
        if candidatos:
            cond, picks, wr = candidatos[0]
            verbo = "Gana" if wr >= 0.5 else "Pierde"
            pct = round((wr if wr >= 0.5 else 1 - wr) * 100)
            return f"{verbo} {pct} % contra equipos {CONDITION_LABELS[cond]} ({picks} partidas)"
        return (f"Lo compra el {round(self.pick_rate * 100)} % de las partidas "
                f"({round(self.winrate * 100)} % de winrate en {self.picks})")


@dataclass
class ChampionPriors:
    champion: str
    patch: str
    matches: int
    items: dict[int, ItemPrior]

    def pool_ids(self, min_pick_rate: float) -> set[int]:
        return {i.item for i in self.items.values() if i.pick_rate >= min_pick_rate}


class SqlitePriors:
    """min_matches: partidas del campeon para fiarse del pool; debajo de eso solo pesa los items."""

    def __init__(self, path: str | Path, min_matches: int = 200, min_pick_rate: float = 0.03,
                 min_weight_matches: int = 20) -> None:
        self.path = Path(path)
        self.min_matches = min_matches
        self.min_pick_rate = min_pick_rate
        self.min_weight_matches = min_weight_matches
        self._cache: dict[tuple[str, str], ChampionPriors | None] = {}
        self._available: bool | None = None
        self._minutes: dict[str, float] = {}
        self._stamp: float | None = None

    def _mtime(self) -> float:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0

    def _refresh(self) -> None:
        """Si el crawler escribió, se tira el caché: así los datos nuevos entran sin reiniciar."""
        stamp = self._mtime()
        if stamp != self._stamp:
            self._stamp = stamp
            self._cache.clear()
            self._available = None
            self._minutes = {}

    @property
    def available(self) -> bool:
        self._refresh()
        if self._available is None:
            self._available = False
            if self.path.exists():
                # El archivo puede existir y estar vacío (lo crea cualquier comando de stats).
                try:
                    with self._connect() as conn:
                        self._available = conn.execute("SELECT 1 FROM prior LIMIT 1").fetchone() is not None
                except sqlite3.Error:
                    self._available = False
        return self._available

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def patches(self) -> list[str]:
        """Parches con priors calculados, del mas nuevo al mas viejo."""
        self._refresh()
        if not self.path.exists():
            return []
        try:
            with self._connect() as conn:
                rows = conn.execute("SELECT DISTINCT patch FROM prior").fetchall()
        except sqlite3.Error:
            return []
        return sorted((r["patch"] for r in rows), key=_version_key, reverse=True)

    def game_minutes(self, map_key: str = "aram") -> float | None:
        """La mediana de duracion de las partidas de ESE mapa, en minutos. None = sin datos.

        Por mapa porque no se parecen: un ARAM dura ~20 min y una partida de Grieta bastante mas,
        y de ahi sale cuanto le va a dar tiempo a cargarse a un item que se potencia.

        Se cachea por mapa: se consulta en cada puntuacion y solo cambia cuando el crawler trae
        partidas nuevas. Las de menos de 5 min son remakes y no cuentan.
        """
        if map_key in self._minutes:
            return self._minutes[map_key] or None
        self._minutes[map_key] = 0.0
        colas = QUEUES_BY_MAP.get(map_key)
        if not self.available or not colas:
            return None
        marcas = ",".join("?" * len(colas))
        donde = f"duration > 300 AND queue IN ({marcas})"
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT AVG(duration) FROM (SELECT duration FROM match WHERE {donde}"
                    f" ORDER BY duration LIMIT 2 - (SELECT COUNT(*) FROM match WHERE {donde}) % 2"
                    f" OFFSET (SELECT (COUNT(*) - 1) / 2 FROM match WHERE {donde}))",
                    colas * 3).fetchone()
        except sqlite3.Error:
            return None
        if row and row[0]:
            self._minutes[map_key] = float(row[0]) / 60.0
        return self._minutes[map_key] or None

    def patch_to_use(self, patch: str) -> str | None:
        """El parche pedido, o el anterior mas cercano si ese todavia no tiene datos."""
        disponibles = self.patches()
        if patch in disponibles:
            return patch
        objetivo = _version_key(patch)
        anteriores = [p for p in disponibles if _version_key(p) < objetivo]
        if not anteriores:
            return None
        # Solo se retrocede un parche: mas atras los items ya cambiaron demasiado.
        return anteriores[0] if _patch_distance(anteriores[0], patch) <= MAX_PATCHES_BACK else None

    def has_data_for(self, version: str) -> bool:
        """Para /api/health: decir la verdad sobre el parche en curso, no solo si la base existe."""
        return self.patch_to_use(patch_key(version)) is not None

    def champion(self, patch: str, champion: str) -> ChampionPriors | None:
        self._refresh()
        key = (patch, champion)
        if key in self._cache:
            return self._cache[key]
        result = None
        if self.available:
            try:
                result = self._load(patch, champion)
            except sqlite3.Error as exc:
                log.warning("No se pudo leer stats.sqlite (%s); sigo con las reglas", exc)
        self._cache[key] = result
        return result

    def _load(self, patch: str, champion: str) -> ChampionPriors | None:
        with self._connect() as conn:
            row = conn.execute("SELECT matches FROM champion_stat WHERE patch=? AND champion=? AND cond=''",
                               (patch, champion)).fetchone()
            matches = int(row["matches"]) if row else 0
            if matches < self.min_weight_matches:
                return None
            rows = conn.execute("SELECT item, cond, picks, wins FROM prior WHERE patch=? AND champion=?",
                                (patch, champion)).fetchall()
        globals_: dict[int, tuple[int, int]] = {}
        conds: dict[int, dict[str, tuple[int, float]]] = {}
        for r in rows:
            item, cond, picks, wins = int(r["item"]), r["cond"], int(r["picks"]), int(r["wins"])
            if cond == "":
                globals_[item] = (picks, wins)
            else:
                conds.setdefault(item, {})[cond] = (picks, bayesian_winrate(wins, picks))
        items = {
            item: ItemPrior(item=item, picks=picks, pick_rate=round(picks / matches, 4),
                            winrate=bayesian_winrate(wins, picks), cond=conds.get(item, {}))
            for item, (picks, wins) in globals_.items()
        }
        if not items:
            return None
        return ChampionPriors(champion=champion, patch=patch, matches=matches, items=items)

    # --- engine.priors.Priors ---
    def for_champion(self, version: str, champion: str, enemy_conditions: set[str]) -> PriorResult | None:
        pedido = patch_key(version)
        usado = self.patch_to_use(pedido)
        if usado is None:
            return None
        cp = self.champion(usado, champion)
        if cp is None:
            return None
        viejo = f" · parche {usado}" if usado != pedido else ""
        return PriorResult(
            weights={i.item: i.weight for i in cp.items.values() if i.weight > 0},
            reasons={i.item: i.reason(enemy_conditions) + viejo for i in cp.items.values()},
            pool_ids=cp.pool_ids(self.min_pick_rate) if cp.matches >= self.min_matches else None,
            patch=usado,
        )
