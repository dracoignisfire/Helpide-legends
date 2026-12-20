/** Los cinco objetivos. El catálogo con etiquetas e iconos viene del motor (`AppState.modes`):
 *  aquí solo viven los ids, que son los que el motor acepta. "damage" era el id del único modo
 *  de daño cuando había dos; el backend lo sigue aceptando como "dps". */
export type Mode = "tank" | "bruiser" | "dps" | "burst" | "antitank";

/** Un objetivo tal como lo describe el motor, para pintar el selector sin repetir textos. */
export interface ModeInfo { id: Mode; label: string; icon: string; hint: string; }
export type Dim = "healing" | "shields" | "cc" | "burst" | "poke" | "tank" | "autos" | "crit";
export type VerdictKind = "buena" | "ok" | "mejorable";

/** Lo mínimo para pintar un ítem. Es lo que trae cualquier respuesta del motor. */
export interface ItemHead { id: number; name: string; image: string; gold: number; }
/** Un ítem del registro: puede ser un componente, así que se pinta distinto. */
export interface ItemBrief extends ItemHead { isComponent: boolean; }

/** Otro ítem con el que este se multiplica (o se pisa, si `gain` es negativo). */
export interface SynergyLink extends ItemHead { gain: number; why: string; }

/** El "por qué" de un ítem, todo calculado por el motor (ver backend/app/engine/synergy.py).
 *
 * Son opcionales porque no todas las respuestas del motor los traen: un ítem suelto sin build
 * alrededor no tiene con qué tener sinergia.
 */
export interface ItemWhy {
  /** Cuánto sube el daño y el aguante SOBRE lo que ya llevas puesto (0.23 = +23 %). */
  damage?: number;
  survival?: number;
  /** Lo que el reloj dice de este ítem: "cómpralo pronto, se potencia mientras lo llevas y suma
   *  +600 de vida", o lo contrario cuando ya no le daría tiempo a cargarse. "" si no aplica. */
  timing?: string;
  /** Con qué ítems de tu build se multiplica, de mayor a menor. */
  synergies?: SynergyLink[];
  /** Con qué ítems se pisa: la mitad accionable del consejo. */
  conflicts?: SynergyLink[];
  /** Sinergia con tus habilidades: "Tu Q escala un 90 % con AP". */
  kitNotes?: string[];
  /** Qué significa contra ESTE equipo, con sus resistencias de ahora. */
  enemyNotes?: string[];
}

export interface ItemPick extends ItemHead, ItemWhy {
  score: number; reasons: string[]; owned: boolean;
  /** La receta directa: lo que hay que comprar para armarlo. */
  recipe: ItemBrief[];
}
export interface Build { title: string; boots: ItemPick | null; items: ItemPick[]; totalGold: number; }

/** Perfil de un equipo: las dimensiones 0..1 + los números duros del campeón medio. */
export type Profile = Record<Dim, number> & {
  adShare: number; apShare: number; highlights: string[];
  /** Vida y resistencias del enemigo medio (base al nivel de referencia + sus ítems). */
  hp: number; armor: number; mr: number;
  /** Cuánto de esas resistencias viene de lo que ya se compraron. */
  boughtArmor: number; boughtMr: number;
};

/** Un escalado del kit: "tu Q y tu R escalan un 265 % con AP". */
export interface KitScaling { key: string; label: string; pct: number; slots: string[] }

/** Con qué escala tu campeón, según los datos de sus habilidades del parche. */
export interface KitSummary {
  /** false = sin datos de habilidades (Meraki no respondió): no se muestran ratios. */
  known: boolean;
  scalings: KitScaling[];
  /** Qué parte de tu daño son autoataques, y qué parte del de habilidades es mágico. */
  autoShare: number;
  magicShare: number;
  abilities: number;
  heals: boolean;
}

export interface Champ {
  key: string; name: string; image: string; archetype: string; archetypeLabel: string;
  /** Multiplicadores que Riot le aplica SOLO en ARAM; vacío en la Grieta. */
  aram: Record<string, number>; items: ItemBrief[]; isMe: boolean;
  /** Rol asignado ("top", "jungla", "medio", "tirador", "soporte"). null en ARAM. */
  role: string | null;
}

export interface Recommendation {
  mode: Mode; suggestedMode: Mode; suggestedReason: string; archetype: string; archetypeLabel: string;
  modeLabel: string;
  builds: Build[]; situational: ItemPick[]; nextItem: ItemPick | null;
  /** Lo que el equipo enemigo pide y la build de la Opción A todavía no cubre
   *  ("anticuración contra Warwick"). Es un hueco de la build, no un defecto de un ítem. */
  gaps: string[];
  /** Con qué escala tu campeón: se muestra una vez, no en cada ítem. */
  kit: KitSummary;
  enemyProfile: Profile; allyProfile: Profile; knownEnemies: number;
  /** Veredicto sobre los ítems que ya compraste. */
  purchases: Purchase[];
  /** "stats" = priors de partidas reales (fase 2); "reglas" = core_builds.json. */
  priorsSource: "stats" | "reglas";
  /** true = el pool de ítems sale de lo que la gente compra, no de las reglas de elegibilidad. */
  statsPool: boolean;
  /** Parche de los datos usados: puede ser uno atrás del actual recién salido el parche. */
  priorsPatch: string | null;
  /** El reloj con el que se puntuó. `minute` es null fuera de partida (ahí se asume la partida
   *  entera por delante). `gameMinutes` es la mediana medida de las partidas de la base. */
  minute: number | null;
  remainingMinutes: number;
  gameMinutes: number;
  /** El mapa con el que se puntuó, y tu rol si el cliente lo dice. */
  mapKey: "aram" | "rift"; mapLabel: string; role: string | null;
  /** false = no hay partidas de este mapa en la base y la duración es un respaldo, no una medida. */
  gameMinutesMeasured: boolean;
}

export interface BenchPick {
  key: string; name: string; image: string; archetype: string; archetypeLabel: string;
  score: number; reasons: string[]; isCurrent: boolean;
}

/** Un ítem juzgado por el motor: en qué puesto quedó y qué compraría en su lugar. */
export interface ItemVerdict extends ItemHead, ItemWhy {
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
  /** El nombre del invocador (riotId). "" cuando el cliente no lo publicó. */
  player: string;
}
export interface GameTimeline { fromStart: boolean; events: TimelineEvent[]; }

/** Una partida guardada, como la lista /api/games. */
export interface GameSummary {
  id: string; queue: number | null; gameMode: string | null; myChampion: string | null;
  modeChosen: Mode | null; fromStart: boolean; startedAt: number;
  win: boolean | null; purchases: number;
  /** false = no tiene marcador final guardado, así que no se puede analizar. La UI la etiqueta. */
  analyzed: boolean;
}

/** Una cosa medible que jugó a favor o en contra, con el número que la sostiene. */
export interface Factor {
  key: string; title: string; detail: string;
  /** -1..1; positivo = a favor del resultado de tu equipo. */
  impact: number;
  scope: "equipo" | "tu" | "build";
  side: "pro" | "contra" | "neutro";
}

/** Los totales de un equipo al terminar la partida. */
export interface TeamTotals {
  kills: number; deaths: number; assists: number; gold: number; damage: number; taken: number;
  mitigated: number; heal: number; healAllies: number; shielded: number; cc: number;
  /** Qué parte del daño a campeones de ese equipo fue físico. Es el dato real, no el estimado. */
  physicalShare: number;
  size: number;
}

/** Una fila de la tabla final: un jugador con su marcador y sus ítems. */
export interface PlayerLine {
  champion: string; championName: string; image: string; archetypeLabel: string;
  side: "ally" | "enemy"; isMe: boolean; name: string; win: boolean;
  kills: number; deaths: number; assists: number; level: number; gold: number;
  damage: number; taken: number; mitigated: number; heal: number; healAllies: number;
  shielded: number; cc: number; minions: number;
  /** Su parte del daño a campeones de su propio equipo. */
  damageShare: number;
  items: ItemBrief[];
}

/** Una partida que NO se puede analizar: la UI la etiqueta en vez de inventarse el resumen. */
export interface NoAnalysis {
  supported: false; reason: string;
  gameId: string; startedAt: number | null; myChampion: string | null; win: boolean | null;
}

/** Por qué se ganó o se perdió, como lo devuelve /api/games/{id}/analysis. */
export interface Analysis {
  supported: true;
  gameId: string; win: boolean | null; durationSec: number; duration: string;
  gameMode: string | null; queue: number | null; startedAt: number | null;
  mapKey: "aram" | "rift"; mapLabel: string;
  modeChosen: Mode | null; modeLabel: string | null; fromStart: boolean;
  /** La frase principal: el factor que más pesó, con su número. */
  headline: string;
  summary: string[];
  /** Lo que la app NO puede ver. Va siempre: el resumen es correlación, no causa. */
  caveat: string;
  factors: Factor[];
  teams: { mine: TeamTotals; theirs: TeamTotals };
  players: PlayerLine[];
  /** Los ítems finales juzgados por el mismo motor de la build, y los huecos de cada lado.
   *  `unknown` son los que el motor no tiene en su pool (los de 6000 de oro de Mayhem): se
   *  nombran en vez de desaparecer, porque si no el total de la build sería mentira. */
  build: { items: ItemVerdict[]; gaps: string[]; theirGaps: string[]; unknown: string[] };
  enemyProfile: Profile | null;
}
export type AnalysisAnswer = Analysis | NoAnalysis;

/** Una partida guardada con su detalle, como la devuelve /api/games/{id}. */
export interface SavedGame extends Omit<GameSummary, "purchases"> {
  myPid: string | null;
  participants: {
    pid: string; champion: string; side: TimelineEvent["side"];
    championName: string; playerName: string;
  }[];
  purchases: {
    at: number; pid: string; champion: string; side: TimelineEvent["side"];
    item: number; itemName: string; itemImage: string; isComponent: boolean; championName: string;
    /** Quién lo compró. "" si esa partida se guardó sin el nombre del cliente. */
    playerName: string;
  }[];
}

/** Un hechizo de invocador de un jugador, con su reloj.
 *
 * `cooldown` ya trae la aceleración aplicada; `baseCooldown` es el de la ficha de Data Dragon.
 * `castAt`/`readyAt` van en segundos de PARTIDA (no en hora del reloj), y son null mientras
 * nadie haya marcado el lanzamiento: ninguna API dice cuándo lanza nadie sus hechizos. */
export interface SpellSlot {
  key: string; name: string; image: string;
  cooldown: number; baseCooldown: number;
  /** Aceleración total y de dónde sale cada punto ("Botas de Lucidez (+10)"). */
  haste: number; hasteWhy: string[];
  castAt: number | null; readyAt: number | null;
}

/** Una fila del tablero: un jugador con sus dos hechizos. */
export interface SpellRow {
  pid: string; side: "me" | "ally" | "enemy"; player: string;
  champion: string; championName: string; image: string; role: string | null;
  /** Marcado a mano: la runa de los demás no se puede ver. */
  insight: boolean;
  /** Vacío mientras el cliente no publique sus hechizos. */
  spells: SpellSlot[];
}

export interface SpellBoardState {
  players: SpellRow[];
  /** Aceleración que regala el mapa (data/summoner_overrides.json). */
  mapHaste: number;
  /** Perspicacia Cósmica con el número del parche. null si no se pudo leer el árbol de runas. */
  insightRune: { name: string; haste: number } | null;
  /** false = el cliente todavía no dice qué lleva nadie. */
  known: boolean;
}

export interface AugmentPick { name: string; tags: string[]; score: number; reasons: string[]; pick: boolean; }
export interface AugmentTag { tag: string; label: string; }
export interface AugmentsMeta { tags: AugmentTag[]; catalog: { name: string; tags: string[] }[]; }

export interface AppState {
  /** El catálogo de objetivos, en el orden en que se enseñan. */
  modes: ModeInfo[];
  status: "waiting" | "loading" | "champ_select" | "in_game" | "manual";
  patch: string; isAram: boolean; isRift: boolean; isMayhem: boolean;
  /** En qué mapa se juega: decide la tienda y si valen los ajustes de ARAM. */
  mapKey: "aram" | "rift"; mapLabel: string;
  gameMode: string | null; queueId: number | null;
  mode: Mode | null; modeConfirmed: boolean; me: Champ | null; allies: Champ[]; enemies: Champ[];
  bench: Champ[]; benchRanking: BenchPick[]; augments: AugmentPick[]; timeline: GameTimeline;
  /** Segundos de partida, o null fuera de partida. Es el ancla de los relojes de invocador:
   *  el estado no se reenvía cada segundo, así que la UI extrapola desde aquí. */
  gameTime: number | null;
  summoners: SpellBoardState;
  recommendation: Recommendation | null; message: string; updatedAt: number;
}
