export type Mode = "tank" | "damage";
export type Dim = "healing" | "shields" | "cc" | "burst" | "poke" | "tank" | "autos" | "crit";

export interface ItemBrief { id: number; name: string; image: string; }
export interface ItemPick extends ItemBrief { gold: number; score: number; reasons: string[]; owned: boolean; }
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
}

export interface AppState {
  status: "waiting" | "loading" | "champ_select" | "in_game" | "manual";
  patch: string; isAram: boolean; isMayhem: boolean; gameMode: string | null; queueId: number | null;
  mode: Mode | null; modeConfirmed: boolean; me: Champ | null; allies: Champ[]; enemies: Champ[];
  bench: Champ[]; recommendation: Recommendation | null; message: string; updatedAt: number;
}
