export type Mode = "tank" | "damage";
export type Dim = "healing" | "shields" | "cc" | "burst" | "poke" | "tank" | "autos" | "crit";
export type VerdictKind = "buena" | "ok" | "mejorable";

/** Lo mínimo para pintar un ítem. Es lo que trae cualquier respuesta del motor. */
export interface ItemHead { id: number; name: string; image: string; gold: number; }
/** Un ítem del registro: puede ser un componente, así que se pinta distinto. */
export interface ItemBrief extends ItemHead { isComponent: boolean; }

export interface ItemPick extends ItemHead {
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
  /** Parche de los datos usados: puede ser uno atrás del actual recién salido el parche. */
  priorsPatch: string | null;
}

export interface BenchPick {
  key: string; name: string; image: string; archetype: string; archetypeLabel: string;
  score: number; reasons: string[]; isCurrent: boolean;
}

/** Un ítem juzgado por el motor: en qué puesto quedó y qué compraría en su lugar. */
export interface ItemVerdict extends ItemHead {
  score: number; rank: number; pool: number;
  verdict: VerdictKind;
  label: string; reasons: string[]; warnings: string[];
  alternative: { id: number; name: string; image: string; score: number; reasons: string[] } | null;
}

/** Un ítem que ya compraste (va en el estado en vivo). */
export type Purchase = ItemVerdict;

/** Un ítem que estás pensando comprar, como lo devuelve POST /api/evaluate. */
export interface Evaluation extends ItemVerdict {
  kind: "item";
  owned: boolean; mode: Mode; modeLabel: string; archetypeLabel: string;
  /** Mismo ítem juzgado con el otro objetivo, solo si ahí sería mejor. */
  otherMode: (ItemVerdict & { owned: boolean; mode: Mode; modeLabel: string }) | null;
  recipe: ItemBrief[]; knownEnemies: number;
}

/** Un componente ("solo el Orbe del Olvido"): se juzga por los ítems finales que arma. */
export interface ComponentAnswer {
  kind: "component";
  item: ItemBrief | null;
  /** null solo en consumibles: una poción no se puntúa contra ítems de 3000 de oro. */
  verdict: VerdictKind | null;
  label: string;
  /** Lo que la pieza ya te da ahora, y cuánto falta para el ítem final. */
  reasons: string[];
  /** Cada ítem final que arma, con su propio veredicto. */
  buildsInto: ItemVerdict[];
  /** Destinos que no caben en la lista (un componente básico arma muchos ítems). */
  more: number;
  recipe: ItemBrief[];
  /** Ausentes en consumibles, que no se juzgan. */
  mode?: Mode; modeLabel?: string; archetypeLabel?: string;
}
/** Un nombre parcial que calza con varios ítems: la UI pregunta cuál. */
export interface ChoicesAnswer { kind: "choices"; query: string; options: ItemBrief[]; }
export type EvaluateAnswer = Evaluation | ComponentAnswer | ChoicesAnswer;

/** Lo buscable en el evaluador: el pool del motor + los componentes. */
export interface ItemOption extends ItemHead { nameEn: string; isBoots: boolean; isComponent: boolean; }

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
