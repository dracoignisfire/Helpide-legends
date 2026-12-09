export type Mode = "tank" | "damage";
export type Dim = "healing" | "shields" | "cc" | "burst" | "poke" | "tank" | "autos" | "crit";

export interface ItemBrief {
  id: number; name: string; image: string; gold: number;
  /** true = componente, no un ítem final. */
  isComponent: boolean;
}
export interface ItemPick extends ItemBrief {
  score: number; reasons: string[]; owned: boolean;
  /** La receta directa: lo que hay que comprar para armarlo. */
  recipe: ItemBrief[];
}
export interface Build { title: string; boots: ItemPick | null; items: ItemPick[]; totalGold: number; }

export type Profile = Record<Dim, number> & { adShare: number; apShare: number; highlights: string[] };

export interface Champ {
  key: string; name: string; image: string; archetype: string; archetypeLabel: string;
  aram: Record<string, number>; items: ItemBrief[]; isMe: boolean;
}

export interface Recommendation {
  mode: Mode; suggestedMode: Mode; suggestedReason: string; archetype: string; archetypeLabel: string;
  builds: Build[]; situational: ItemPick[]; nextItem: ItemPick | null;
  enemyProfile: Profile; allyProfile: Profile; knownEnemies: number;
  /** Veredicto sobre los ítems que ya compraste. */
  purchases: Purchase[];
  /** "stats" = priors de partidas reales (fase 2); "reglas" = core_builds.json. */
  priorsSource: "stats" | "reglas";
  /** true = el pool de ítems sale de lo que la gente compra, no de las reglas de elegibilidad. */
  statsPool: boolean;
}

export interface BenchPick {
  key: string; name: string; image: string; archetype: string; archetypeLabel: string;
  score: number; reasons: string[]; isCurrent: boolean;
}

export interface Purchase extends ItemBrief {
  score: number; rank: number; pool: number;
  verdict: "buena" | "ok" | "mejorable";
  label: string; reasons: string[]; warnings: string[];
  alternative: { id: number; name: string; image: string; score: number; reasons: string[] } | null;
}

export interface TimelineEvent {
  at: number; pid: string; side: "me" | "ally" | "enemy"; champion: string; item: ItemBrief;
}
export interface GameTimeline { fromStart: boolean; events: TimelineEvent[]; }

/** Una partida guardada, como la lista /api/games. */
export interface GameSummary {
  id: string; queue: number | null; gameMode: string | null; myChampion: string | null;
  modeChosen: Mode | null; fromStart: boolean; startedAt: number;
  win: boolean | null; purchases: number;
}

/** Una partida guardada con su detalle, como la devuelve /api/games/{id}. */
export interface SavedGame extends Omit<GameSummary, "purchases"> {
  myPid: string | null;
  participants: { pid: string; champion: string; side: TimelineEvent["side"] }[];
  purchases: {
    at: number; pid: string; champion: string; side: TimelineEvent["side"];
    item: number; itemName: string; itemImage: string; isComponent: boolean; championName: string;
  }[];
}

export interface AugmentPick { name: string; tags: string[]; score: number; reasons: string[]; pick: boolean; }
export interface AugmentTag { tag: string; label: string; }
export interface AugmentsMeta { tags: AugmentTag[]; catalog: { name: string; tags: string[] }[]; }

export interface AppState {
  status: "waiting" | "loading" | "champ_select" | "in_game" | "manual";
  patch: string; isAram: boolean; isMayhem: boolean; gameMode: string | null; queueId: number | null;
  mode: Mode | null; modeConfirmed: boolean; me: Champ | null; allies: Champ[]; enemies: Champ[];
  bench: Champ[]; benchRanking: BenchPick[]; augments: AugmentPick[]; timeline: GameTimeline;
  recommendation: Recommendation | null; message: string; updatedAt: number;
}
