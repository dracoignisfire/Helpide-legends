import { useEffect, useMemo, useState } from "react";
import type {
  AugmentPick, AugmentsMeta, BenchPick, Build, Champ, Dim, GameSummary, GameTimeline, ItemBrief,
  ItemPick, Mode, Profile, Purchase, SavedGame, TimelineEvent,
} from "./types";

export function ItemIcon({ item, size = 44 }: { item: ItemBrief | ItemPick; size?: number }) {
  const owned = "owned" in item && item.owned;
  const cls = `item${owned ? " owned" : ""}${item.isComponent ? " part" : ""}`;
  const title = item.isComponent ? `${item.name} (componente)` : item.name;
  return <img className={cls} src={item.image} alt={item.name} title={title} width={size} height={size} />;
}

/** Los componentes de un ítem: lo que compras mientras juntas el oro. */
export function ItemRecipe({ parts }: { parts: ItemBrief[] }) {
  if (!parts.length) return null;
  return (
    <div className="recipe">
      <span className="recipe-label">Se arma con</span>
      {parts.map((c) => (
        <span className="part-chip" key={c.id}>
          <ItemIcon item={c} size={20} />
          {c.name} <span className="muted">{c.gold}</span>
        </span>
      ))}
    </div>
  );
}

export function ModeSelector(props: {
  mode: Mode | null; confirmed: boolean; suggested: Mode; reason: string; onChoose: (m: Mode) => void;
}) {
  const { mode, confirmed, suggested, reason, onChoose } = props;
  const options: [Mode, string][] = [["tank", "🛡️ Aguantar"], ["damage", "⚔️ Hacer daño"]];
  return (
    <div className={`card mode${confirmed ? "" : " ask"}`}>
      <h2>{confirmed ? "Tu objetivo" : "¿Quieres aguantar o hacer daño?"}</h2>
      <div className="mode-buttons">
        {options.map(([m, label]) => (
          <button key={m} className={`mode-btn${mode === m ? " active" : ""}`} onClick={() => onChoose(m)}>
            {label}
            {suggested === m && <span className="hint">sugerido</span>}
          </button>
        ))}
      </div>
      <p className="muted">{reason}</p>
    </div>
  );
}

const MOD_LABEL: Record<string, string> = {
  dmg_dealt: "daño", dmg_taken: "daño recibido", healing: "curación", shielding: "escudos",
};

function AramMods({ mods }: { mods: Record<string, number> }) {
  const entries = Object.entries(mods ?? {});
  if (!entries.length) return null;
  return (
    <div className="mods">
      {entries.map(([k, v]) => {
        const pct = Math.round((v - 1) * 100);
        const good = k === "dmg_taken" ? pct < 0 : pct > 0;
        return (
          <span key={k} className={good ? "buff" : "nerf"}>
            {MOD_LABEL[k] ?? k} {pct > 0 ? "+" : ""}{pct}%
          </span>
        );
      })}
    </div>
  );
}

export function ChampList({ champs }: { champs: Champ[] }) {
  return (
    <ul className="champs">
      {champs.map((c, i) => (
        <li key={`${c.key}-${i}`} className={c.isMe ? "me" : ""}>
          {c.image && <img src={c.image} alt={c.name} width={40} height={40} />}
          <div className="grow">
            <strong>{c.name}</strong> <span className="muted">{c.archetypeLabel}</span>
            <AramMods mods={c.aram} />
          </div>
          <div className="mini-items">
            {c.items.map((it, j) => <ItemIcon key={`${it.id}-${j}`} item={it} size={22} />)}
          </div>
        </li>
      ))}
    </ul>
  );
}

const BARS: [Dim, string][] = [
  ["healing", "Curación"], ["shields", "Escudos"], ["cc", "Control"], ["burst", "Burst"],
  ["poke", "Poke"], ["tank", "Tanques"], ["autos", "Autoataques"], ["crit", "Críticos"],
];

export function ProfileBars({ profile, compact = false }: { profile: Profile; compact?: boolean }) {
  return (
    <div className="profile">
      <div className="split">
        <div className="ad" style={{ width: `${profile.adShare * 100}%` }}>
          AD {Math.round(profile.adShare * 100)}%
        </div>
        <div className="ap" style={{ width: `${profile.apShare * 100}%` }}>
          AP {Math.round(profile.apShare * 100)}%
        </div>
      </div>
      {!compact && BARS.map(([k, label]) => (
        <div className="bar" key={k}>
          <span>{label}</span>
          <div className="track"><div className="fill" style={{ width: `${Math.min(1, profile[k]) * 100}%` }} /></div>
        </div>
      ))}
      {!compact && profile.highlights.length > 0 && (
        <ul className="highlights">{profile.highlights.map((h) => <li key={h}>{h}</li>)}</ul>
      )}
    </div>
  );
}

export function BuildCard({ build }: { build: Build }) {
  const all = build.boots ? [build.boots, ...build.items] : build.items;
  return (
    <div className="card">
      <h2>{build.title} <span className="muted small">{build.totalGold.toLocaleString("es-CO")} de oro</span></h2>
      <div className="build">
        {all.map((it, i) => (
          <div className="build-item" key={`${it.id}-${i}`}>
            <ItemIcon item={it} size={48} />
            <div className="grow">
              <strong>{it.name}</strong>{it.owned && <span className="badge">comprado</span>}
              <ul className="reasons">{it.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
              {!it.owned && <ItemRecipe parts={it.recipe} />}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function BenchRanking({ rows }: { rows: BenchPick[] }) {
  if (!rows.length) return null;
  const best = rows.find((r) => !r.isCurrent);
  return (
    <div className="card">
      <h2>Banca · qué encaja mejor</h2>
      <ul className="champs bench">
        {rows.map((r) => (
          <li key={r.key} className={r.isCurrent ? "me" : r === best ? "best" : ""}>
            {r.image && <img src={r.image} alt={r.name} width={40} height={40} />}
            <div className="grow">
              <strong>{r.name}</strong> <span className="muted">{r.archetypeLabel}</span>
              {r.isCurrent && <span className="badge">tu pick</span>}
              {r === best && <span className="badge">mejor cambio</span>}
              <ul className="reasons">{r.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

const EMPTY_ROW = { name: "", tags: [] as string[] };

export function AugmentPanel({ ranked }: { ranked: AugmentPick[] }) {
  const [meta, setMeta] = useState<AugmentsMeta | null>(null);
  const [rows, setRows] = useState([{ ...EMPTY_ROW }, { ...EMPTY_ROW }, { ...EMPTY_ROW }]);
  const [open, setOpen] = useState<number | null>(null);

  useEffect(() => {
    fetch("/api/augments")
      .then((r) => r.json() as Promise<AugmentsMeta>)
      .then(setMeta)
      .catch(() => setMeta(null));
  }, []);

  const known = useMemo(() => new Map((meta?.catalog ?? []).map((c) => [c.name, c.tags])), [meta]);

  const update = (i: number, patch: Partial<typeof EMPTY_ROW>) =>
    setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  const toggle = (i: number, tag: string) => {
    const tags = rows[i].tags.includes(tag) ? rows[i].tags.filter((t) => t !== tag) : [...rows[i].tags, tag];
    update(i, { tags });
  };

  const send = () =>
    fetch("/api/augments", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ offered: rows.filter((r) => r.name.trim()) }),
    });

  return (
    <div className="card">
      <h2>Aumentos de Mayhem</h2>
      <p className="muted small">
        Riot no publica los aumentos en ninguna API, así que se escriben a mano. Marca qué hace cada
        uno (o anótalo en <code>data/mayhem_augments.json</code> para no repetirlo).
      </p>
      {meta?.catalog.length ? (
        <datalist id="augment-list">{meta.catalog.map((c) => <option key={c.name} value={c.name} />)}</datalist>
      ) : null}
      {rows.map((r, i) => (
        <div className="augment-row" key={i}>
          <input list="augment-list" value={r.name} placeholder={`Aumento ${i + 1}`}
            onChange={(e) => {
              const name = e.target.value;
              const tags = known.get(name);
              update(i, tags ? { name, tags } : { name });
            }} />
          <button className="link" onClick={() => setOpen(open === i ? null : i)}>
            {r.tags.length ? `${r.tags.length} etiqueta${r.tags.length > 1 ? "s" : ""}` : "etiquetas"}
          </button>
          {open === i && (
            <div className="tags">
              {(meta?.tags ?? []).map((t) => (
                <button key={t.tag} className={`chip${r.tags.includes(t.tag) ? " on" : ""}`}
                  onClick={() => toggle(i, t.tag)}>{t.label}</button>
              ))}
            </div>
          )}
        </div>
      ))}
      <div className="row">
        <button onClick={() => void send()} disabled={!rows.some((r) => r.name.trim())}>Rankear</button>
        {ranked.length > 0 && (
          <button onClick={() => void fetch("/api/augments", { method: "DELETE" })}>Limpiar</button>
        )}
      </div>
      {ranked.length > 0 && (
        <ol className="augments">
          {ranked.map((a) => (
            <li key={a.name} className={a.pick ? "pick" : ""}>
              <strong>{a.name}</strong>{a.pick && <span className="badge">toma este</span>}
              <ul className="reasons">{a.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function ManualPanel({ active }: { active: boolean }) {
  const [champs, setChamps] = useState<{ key: string; name: string }[]>([]);
  const [open, setOpen] = useState(false);
  const [me, setMe] = useState("");
  const [allies, setAllies] = useState<string[]>(["", "", "", ""]);
  const [enemies, setEnemies] = useState<string[]>(["", "", "", "", ""]);
  const [mayhem, setMayhem] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open && !champs.length) {
      fetch("/api/champions")
        .then((r) => r.json() as Promise<{ key: string; name: string }[]>)
        .then(setChamps)
        .catch(() => setError("No se pudo cargar la lista de campeones"));
    }
  }, [open, champs.length]);

  const byName = useMemo(() => new Map(champs.map((c) => [c.name.toLowerCase(), c.key])), [champs]);
  const resolve = (v: string) => byName.get(v.trim().toLowerCase()) ?? v.trim();

  async function submit() {
    setError("");
    const body = {
      me: resolve(me),
      allies: allies.filter(Boolean).map(resolve),
      enemies: enemies.filter(Boolean).map(resolve),
      mayhem,
    };
    const r = await fetch("/api/manual", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      const data = (await r.json()) as { detail?: string };
      setError(data.detail ?? "Error");
    }
  }

  const champInput = (value: string, onChange: (v: string) => void, placeholder: string) => (
    <input list="champ-list" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
  );

  return (
    <div className="card manual">
      <button className="link" onClick={() => setOpen(!open)}>
        {open ? "▾" : "▸"} Modo manual (probar sin partida)
      </button>
      {open && (
        <>
          <datalist id="champ-list">{champs.map((c) => <option key={c.key} value={c.name} />)}</datalist>
          <div className="manual-grid">
            <div><h3>Tú</h3>{champInput(me, setMe, "Tu campeón")}</div>
            <div>
              <h3>Aliados</h3>
              {allies.map((a, i) => (
                <div key={i}>
                  {champInput(a, (v) => setAllies(allies.map((x, j) => (j === i ? v : x))), `Aliado ${i + 1}`)}
                </div>
              ))}
            </div>
            <div>
              <h3>Enemigos</h3>
              {enemies.map((a, i) => (
                <div key={i}>
                  {champInput(a, (v) => setEnemies(enemies.map((x, j) => (j === i ? v : x))), `Enemigo ${i + 1}`)}
                </div>
              ))}
            </div>
          </div>
          <div className="row">
            <label className="row">
              <input type="checkbox" checked={mayhem} onChange={(e) => setMayhem(e.target.checked)} />
              ARAM: Mayhem
            </label>
            <button onClick={() => void submit()} disabled={!me}>Calcular</button>
            {active && (
              <button onClick={() => void fetch("/api/manual", { method: "DELETE" })}>
                Salir del modo manual
              </button>
            )}
          </div>
          {error && <p className="error">{error}</p>}
        </>
      )}
    </div>
  );
}

const VERDICT_LABEL: Record<Purchase["verdict"], string> = {
  buena: "buena compra", ok: "sirve", mejorable: "había mejor",
};

/** Qué tan bien le viene a tu campeón cada ítem que ya compraste. */
export function PurchaseReview({ purchases }: { purchases: Purchase[] }) {
  if (!purchases.length) return null;
  return (
    <div className="card">
      <h2>Lo que compraste</h2>
      <div className="build">
        {purchases.map((c) => (
          <div className="build-item" key={c.id}>
            <ItemIcon item={c} size={44} />
            <div className="grow">
              <strong>{c.name}</strong>
              <span className={`verdict ${c.verdict}`}>{VERDICT_LABEL[c.verdict]}</span>
              <p className="muted small nomargin">{c.label}</p>
              <ul className="reasons">
                {c.reasons.map((r) => <li key={r}>{r}</li>)}
                {c.warnings.map((w) => <li className="warn" key={w}>{w}</li>)}
              </ul>
              {c.alternative && (
                <div className="recipe">
                  <span className="recipe-label">En su lugar</span>
                  <span className="part-chip">
                    <ItemIcon item={{ ...c.alternative, gold: 0, isComponent: false }} size={20} />
                    {c.alternative.name}
                  </span>
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

const mmss = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const SIDE_LABEL: Record<TimelineEvent["side"], string> = { me: "Tú", ally: "Aliado", enemy: "Enemigo" };

/** Filas normalizadas que pinta el histórico, vengan de la partida actual o de una guardada. */
interface Step { at: number; pid: string; side: TimelineEvent["side"]; champion: string; item: ItemBrief; }

const SIDE_FILTERS: ["all" | TimelineEvent["side"], string][] = [
  ["all", "Todos"], ["me", "Tú"], ["ally", "Aliados"], ["enemy", "Enemigos"],
];

function StepsByPlayer({ steps }: { steps: Step[] }) {
  const porJugador = new Map<string, { champion: string; side: Step["side"]; evs: Step[] }>();
  for (const e of steps) {
    const row = porJugador.get(e.pid) ?? { champion: e.champion, side: e.side, evs: [] };
    row.evs.push(e);
    porJugador.set(e.pid, row);
  }
  return (
    <div className="timeline">
      {[...porJugador.entries()].map(([pid, row]) => (
        <div className="tl-player" key={pid}>
          <div className="tl-head">
            <strong>{row.champion}</strong> <span className="muted">{SIDE_LABEL[row.side]}</span>
          </div>
          <ol className="tl-steps">
            {row.evs.map((e, i) => (
              <li key={`${e.item.id}-${i}`}>
                <span className="tl-time">{mmss(e.at)}</span>
                <ItemIcon item={e.item} size={22} />
                <span className="tl-name">{e.item.name}</span>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </div>
  );
}

const fecha = (epoch: number) =>
  new Date(epoch * 1000).toLocaleString("es-CO", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Histórico: la partida actual y las guardadas, con el orden y el minuto de cada compra. */
export function TimelinePanel({ timeline }: { timeline: GameTimeline }) {
  const [side, setSide] = useState<"all" | TimelineEvent["side"]>("all");
  const [games, setGames] = useState<GameSummary[]>([]);
  const [selected, setSelected] = useState<string>("live");
  // Se guarda junto al id que pidió: así no se muestra una partida vieja mientras carga otra,
  // y no hace falta limpiarlo con un setState dentro del efecto.
  const [saved, setSaved] = useState<{ id: string; data: SavedGame } | null>(null);
  const [error, setError] = useState("");

  const cargarLista = () => {
    fetch("/api/games?limit=30")
      .then((r) => r.json() as Promise<GameSummary[]>)
      .then(setGames)
      .catch(() => setError("No pude leer el historial"));
  };

  // La lista se refresca cuando arranca o termina la partida en curso: así la recién jugada
  // aparece sola, sin recargar la página.
  const sinPartidaActual = timeline.events.length === 0;
  useEffect(cargarLista, [sinPartidaActual]);

  useEffect(() => {
    if (selected === "live") return;
    fetch(`/api/games/${encodeURIComponent(selected)}`)
      .then((r) => r.json() as Promise<SavedGame>)
      .then((data) => setSaved({ id: selected, data }))
      .catch(() => setError("No pude leer esa partida"));
  }, [selected]);

  const viendoVivo = selected === "live";
  const detalle = !viendoVivo && saved?.id === selected ? saved.data : null;
  const steps: Step[] = viendoVivo
    ? timeline.events.map((e) => ({ at: e.at, pid: e.pid, side: e.side, champion: e.champion, item: e.item }))
    : (detalle?.purchases ?? []).map((p) => ({
        at: p.at, pid: p.pid, side: p.side, champion: p.championName,
        item: { id: p.item, name: p.itemName, image: p.itemImage, gold: 0, isComponent: p.isComponent },
      }));
  const completo = viendoVivo ? timeline.fromStart : (detalle?.fromStart ?? true);
  const visibles = steps.filter((e) => side === "all" || e.side === side);

  if (viendoVivo && !timeline.events.length && !games.length) return null;

  return (
    <div className="card">
      <h2>Histórico de compras <span className="muted small">{steps.length} compras</span></h2>
      <div className="row tabs">
        <select value={selected} onChange={(e) => setSelected(e.target.value)}>
          <option value="live">
            {timeline.events.length ? "Partida actual" : "Partida actual (sin datos)"}
          </option>
          {games.map((g) => (
            <option key={g.id} value={g.id}>
              {fecha(g.startedAt)} · {g.myChampion ?? "?"}
              {g.gameMode === "KIWI" ? " · Caos" : ""}
              {g.win === null ? "" : g.win ? " · victoria" : " · derrota"}
            </option>
          ))}
        </select>
        {SIDE_FILTERS.map(([v, label]) => (
          <button key={v} className={`chip${side === v ? " on" : ""}`} onClick={() => setSide(v)}>{label}</button>
        ))}
      </div>
      {!completo && (
        <p className="warn small">
          Incompleto: la app empezó a mirar con la partida ya empezada, así que las primeras
          compras salen todas con la misma hora.
        </p>
      )}
      {error && <p className="error small">{error}</p>}
      {visibles.length ? <StepsByPlayer steps={visibles} /> : <p className="muted">Nada que mostrar.</p>}
    </div>
  );
}
