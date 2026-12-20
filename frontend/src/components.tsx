import { useEffect, useMemo, useState } from "react";
import type {
  AugmentPick, AugmentsMeta, BenchPick, Build, Champ, ComponentAnswer, Dim, EvaluateAnswer,
  Evaluation, GameSummary, GameTimeline, ItemBrief, ItemHead, ItemOption, ItemVerdict, ItemWhy,
  KitSummary, Mode, ModeInfo, Profile, Purchase, SavedGame, SynergyLink, TimelineEvent, VerdictKind,
} from "./types";

type AnyItem = ItemHead & { isComponent?: boolean; owned?: boolean };

export function ItemIcon({ item, size = 44 }: { item: AnyItem; size?: number }) {
  const cls = `item${item.owned ? " owned" : ""}${item.isComponent ? " part" : ""}`;
  const title = item.isComponent ? `${item.name} (componente)` : item.name;
  return <img className={cls} src={item.image} alt={item.name} title={title} width={size} height={size} />;
}

const oro = (g: number) => g.toLocaleString("es-CO");
const pct = (x: number) => `${Math.abs(Math.round(x * 100))} %`;

/** Una sección de la página: encabezado con su nombre y, debajo, su contenido.
 *
 * Existe para que la página se lea en orden (objetivo → enemigo → build → revisión) en vez de
 * ser una pila de tarjetas sueltas.
 */
export function Section({ id, eyebrow, title, children }: {
  id: string; eyebrow: string; title: string; children: React.ReactNode;
}) {
  return (
    <section className="section" id={id}>
      <header className="section-head">
        <span className="eyebrow">{eyebrow}</span>
        <h2>{title}</h2>
      </header>
      {children}
    </section>
  );
}

/** Lo que el ítem le suma a ESTA build, en números: es la justificación de un vistazo. */
/** Lo que el reloj dice del ítem. Va en su propia línea porque es un consejo de CUÁNDO, no de
 *  cuánto: "cómpralo pronto" no cabe como un número al lado de los porcentajes. */
export function TimingNote({ why }: { why: ItemWhy }) {
  if (!why.timing) return null;
  const pronto = why.timing.startsWith("Cómpralo");
  return <p className={`timing ${pronto ? "soon" : "late"}`}>{why.timing}</p>;
}

export function GainChips({ why }: { why: ItemWhy }) {
  const chips: string[] = [];
  if ((why.damage ?? 0) >= 0.04) chips.push(`+${pct(why.damage ?? 0)} daño`);
  if ((why.survival ?? 0) >= 0.04) chips.push(`+${pct(why.survival ?? 0)} aguante`);
  if (!chips.length) return null;
  return (
    <span className="gains">
      {chips.map((c) => <span className="gain" key={c}>{c}</span>)}
    </span>
  );
}

function SynergyRow({ link, kind }: { link: SynergyLink; kind: "syn" | "bad" }) {
  const verbo = kind === "syn" ? "rinde un" : "rinde un";
  return (
    <li className={kind}>
      <ItemIcon item={{ ...link, gold: 0 }} size={20} />
      <span>
        Con <strong>{link.name}</strong> {verbo} <b>{pct(link.gain)} {kind === "syn" ? "más" : "menos"}</b>: {link.why}
      </span>
    </li>
  );
}

/** El desglose completo: con qué se multiplica, qué habilidad lo usa y qué significa hoy.
 *
 * Va plegado porque son cuatro o cinco frases por ítem: arriba queda lo de un vistazo (las
 * razones y los %), y quien quiera el detalle lo abre.
 */
export function WhyDetails({ why, open = false }: { why: ItemWhy; open?: boolean }) {
  const syn = why.synergies ?? [];
  const bad = why.conflicts ?? [];
  const kit = why.kitNotes ?? [];
  const foe = why.enemyNotes ?? [];
  const total = syn.length + bad.length + kit.length + foe.length;
  if (!total) return null;
  return (
    <details className="why" open={open}>
      <summary>Por qué <span className="muted small">{total}</span></summary>
      <ul className="why-list">
        {syn.map((l) => <SynergyRow key={`s${l.id}`} link={l} kind="syn" />)}
        {bad.map((l) => <SynergyRow key={`c${l.id}`} link={l} kind="bad" />)}
        {kit.map((t) => <li className="kit" key={t}><span className="ico">⚡</span><span>{t}</span></li>)}
        {foe.map((t) => <li className="foe" key={t}><span className="ico">⚔</span><span>{t}</span></li>)}
      </ul>
    </details>
  );
}

/** Con qué escala tu campeón: una vez, arriba, para no repetirlo en cada ítem. */
export function KitPanel({ kit }: { kit: KitSummary }) {
  if (!kit.known) {
    return (
      <p className="muted small nomargin">
        Sin datos de habilidades para este campeón: las recomendaciones usan sus stats y su rol.
      </p>
    );
  }
  return (
    <div className="kit">
      <div className="kit-row">
        {kit.scalings.map((e) => (
          <span className="stat-chip" key={e.key}>
            <b>{e.label}</b> {e.pct} %
            <span className="muted"> {e.slots.join(" ")}</span>
          </span>
        ))}
      </div>
      <p className="muted small nomargin">
        Autoataques: {Math.round(kit.autoShare * 100)} % de tu daño · habilidades:{" "}
        {Math.round(kit.magicShare * 100)} % mágico
        {kit.heals ? " · te curas con tus habilidades" : ""}
      </p>
    </div>
  );
}

/** Los números duros del equipo: es contra esto que el motor calcula el daño. */
export function TeamStats({ profile }: { profile: Profile }) {
  return (
    <div className="kit-row">
      <span className="stat-chip"><b>{profile.hp}</b> <span className="muted">vida</span></span>
      <span className="stat-chip">
        <b>{profile.armor}</b> <span className="muted">armadura</span>
        {profile.boughtArmor > 0 && <span className="up"> +{profile.boughtArmor}</span>}
      </span>
      <span className="stat-chip">
        <b>{profile.mr}</b> <span className="muted">RM</span>
        {profile.boughtMr > 0 && <span className="up"> +{profile.boughtMr}</span>}
      </span>
    </div>
  );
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
          {c.name} <span className="gold">{oro(c.gold)}</span>
        </span>
      ))}
    </div>
  );
}

/** Los objetivos con los que el motor decide. El catálogo (etiqueta, icono y para qué sirve)
 *  lo manda el backend: así agregar un objetivo no obliga a tocar la UI. */
export function ModeSelector(props: {
  modes: ModeInfo[]; mode: Mode | null; confirmed: boolean; suggested: Mode; reason: string;
  onChoose: (m: Mode) => void;
}) {
  const { modes, mode, confirmed, suggested, reason, onChoose } = props;
  const elegido = modes.find((m) => m.id === mode);
  return (
    <div className={`card mode${confirmed ? "" : " ask"}`}>
      <h2>{confirmed ? `Tu objetivo · ${elegido?.label ?? ""}` : "¿Qué quieres hacer en esta partida?"}</h2>
      <div className="mode-buttons">
        {modes.map((m) => (
          <button key={m.id} className={`mode-btn${mode === m.id ? " active" : ""}`}
            title={m.hint} onClick={() => onChoose(m.id)}>
            <span className="ico">{m.icon}</span>
            <span className="mode-name">{m.label}</span>
            {suggested === m.id && <span className="hint">sugerido</span>}
          </button>
        ))}
      </div>
      <p className="muted small nomargin">
        {elegido ? `${elegido.hint}. ` : ""}{reason}
      </p>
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
            <strong>{c.name}</strong> <span className="pill">{c.archetypeLabel}</span>
            {/* Solo ARAM tiene ajustes de Riot: en la Grieta llega vacío y no se pinta nada. */}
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
          <span className="val">{Math.round(Math.min(1, profile[k]) * 100)}%</span>
        </div>
      ))}
      {!compact && profile.highlights.length > 0 && (
        <ul className="highlights">{profile.highlights.map((h) => <li key={h}>{h}</li>)}</ul>
      )}
    </div>
  );
}

export function BuildCard({ build, open = true }: { build: Build; open?: boolean }) {
  const all = build.boots ? [build.boots, ...build.items] : build.items;
  const titulo = <h2>{build.title} <span className="muted small">{oro(build.totalGold)} de oro</span></h2>;
  const lista = (
    <div className="build">
      {all.map((it, i) => (
        <div className={`build-item${it.owned ? " is-owned" : ""}`} key={`${it.id}-${i}`}>
          <span className="ord">{i + 1}</span>
          <ItemIcon item={it} size={44} />
          <div className="grow">
            <strong>{it.name}</strong>{it.owned && <span className="badge">comprado</span>}
            <GainChips why={it} />
            <TimingNote why={it} />
            <ul className="reasons">{it.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
            <WhyDetails why={it} />
            {!it.owned && <ItemRecipe parts={it.recipe} />}
          </div>
        </div>
      ))}
    </div>
  );
  if (open) return <div className="card">{titulo}{lista}</div>;
  // Las builds alternativas van plegadas: los iconos del resumen ya dicen de qué va cada una,
  // y así la pantalla no se va en tres builds completas.
  return (
    <details className="card build-fold">
      <summary>
        {titulo}
        <span className="peek">{all.map((it, i) => <ItemIcon key={`${it.id}-${i}`} item={it} size={22} />)}</span>
      </summary>
      {lista}
    </details>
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
              <strong>{r.name}</strong> <span className="pill">{r.archetypeLabel}</span>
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
        <button className="primary" onClick={() => void send()} disabled={!rows.some((r) => r.name.trim())}>
          Rankear
        </button>
        {ranked.length > 0 && (
          <button onClick={() => void fetch("/api/augments", { method: "DELETE" })}>Limpiar</button>
        )}
      </div>
      {ranked.length > 0 && (
        <ul className="augments">
          {ranked.map((a) => (
            <li key={a.name} className={a.pick ? "pick" : ""}>
              <strong>{a.name}</strong>{a.pick && <span className="badge">toma este</span>}
              <ul className="reasons">{a.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            </li>
          ))}
        </ul>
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
              <input type="checkbox" checked={mayhem} style={{ width: "auto" }}
                onChange={(e) => setMayhem(e.target.checked)} />
              ARAM: Caos (Mayhem)
            </label>
            <button className="primary" onClick={() => void submit()} disabled={!me}>Calcular</button>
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

const VERDICT_LABEL: Record<VerdictKind, string> = {
  buena: "buena compra", ok: "sirve", mejorable: "había mejor",
};
function VerdictChip({ verdict }: { verdict: VerdictKind }) {
  return <span className={`verdict ${verdict}`}>{VERDICT_LABEL[verdict]}</span>;
}

/** Razones, avisos y alternativa: lo mismo para un ítem comprado y para uno que estás pensando. */
function VerdictBody({ v, onPick }: { v: ItemVerdict; onPick?: (name: string) => void }) {
  const alt = v.alternative;
  return (
    <>
      <p className="muted small nomargin">{v.label}</p>
      <GainChips why={v} />
      <TimingNote why={v} />
      <ul className="reasons">
        {v.reasons.map((r) => <li key={r}>{r}</li>)}
        {v.warnings.map((w) => <li className="warn" key={w}>{w}</li>)}
      </ul>
      <WhyDetails why={v} />
      {alt && (
        <div className="recipe">
          <span className="recipe-label">En su lugar</span>
          {onPick ? (
            <button className="part-chip" onClick={() => onPick(alt.name)}>
              <ItemIcon item={{ ...alt, gold: 0 }} size={20} />
              {alt.name}
            </button>
          ) : (
            <span className="part-chip">
              <ItemIcon item={{ ...alt, gold: 0 }} size={20} />
              {alt.name}
            </span>
          )}
        </div>
      )}
    </>
  );
}

/** Qué tan bien le viene a tu campeón cada ítem que ya compraste. */
export function PurchaseReview({ purchases, title = "Lo que compraste" }:
  { purchases: Purchase[]; title?: string }) {
  if (!purchases.length) return null;
  return (
    <div className="card">
      <h2>{title}</h2>
      <div className="build">
        {purchases.map((c) => (
          <div className="build-item" key={c.id}>
            <ItemIcon item={c} size={44} />
            <div className="grow">
              <strong>{c.name}</strong>
              <VerdictChip verdict={c.verdict} />
              <VerdictBody v={c} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

const sinTildes = (s: string) =>
  s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

/** "¿Me conviene este ítem?": lo juzga ANTES de comprarlo, con el mismo motor que la build. */
export function ItemEvaluator({ modes }: { modes: ModeInfo[] }) {
  const [options, setOptions] = useState<ItemOption[]>([]);
  const [query, setQuery] = useState("");
  const [asked, setAsked] = useState("");
  const [answer, setAnswer] = useState<EvaluateAnswer | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch("/api/items")
      .then((r) => r.json() as Promise<ItemOption[]>)
      .then(setOptions)
      .catch(() => setOptions([]));
  }, []);

  // El buscador va sin tildes: "sombrero de rabadon" tiene que encontrar el de verdad.
  // Los ítems finales van antes que las piezas: quien escribe "morello" quiere el ítem completo.
  const sugerencias = useMemo(() => {
    const q = sinTildes(query.trim());
    if (q.length < 2 || options.some((o) => sinTildes(o.name) === q)) return [];
    return options.filter((o) => sinTildes(o.name).includes(q) || sinTildes(o.nameEn).includes(q))
      .sort((a, b) => Number(a.isComponent) - Number(b.isComponent) || a.name.length - b.name.length)
      .slice(0, 6);
  }, [query, options]);

  async function evaluar(nombre: string, modo: Mode | null) {
    const texto = nombre.trim();
    if (!texto) return;
    setLoading(true);
    setError("");
    setAsked(texto);
    try {
      const r = await fetch("/api/evaluate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item: texto, mode: modo }),
      });
      const data = (await r.json()) as EvaluateAnswer | { detail?: string };
      if (!r.ok) {
        setAnswer(null);
        setError("detail" in data && data.detail ? data.detail : "No se pudo evaluar el ítem");
        return;
      }
      setAnswer(data as EvaluateAnswer);
    } catch {
      setAnswer(null);
      setError("No se pudo contactar al backend");
    } finally {
      setLoading(false);
    }
  }

  const pedir = (nombre: string) => {
    setQuery(nombre);
    void evaluar(nombre, null);
  };

  return (
    <div className="card">
      <h2>¿Me conviene este ítem? <span className="muted small">ítem final o pieza suelta</span></h2>
      <form className="eval-form" onSubmit={(e) => { e.preventDefault(); void evaluar(query, null); }}>
        <input value={query} placeholder="Un ítem o una pieza: rabadon, orbe del olvido…"
          onChange={(e) => setQuery(e.target.value)} />
        <button className="primary" type="submit" disabled={loading || !query.trim()}>
          {loading ? "…" : "Evaluar"}
        </button>
      </form>
      {sugerencias.length > 0 && (
        <ul className="suggest">
          {sugerencias.map((o) => (
            <li key={o.id}>
              <button onClick={() => pedir(o.name)}>
                <ItemIcon item={o} size={26} />
                <span className="grow">{o.name}</span>
                {o.isComponent && <span className="badge">pieza</span>}
                <span className="gold small">{oro(o.gold)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="error small">{error}</p>}

      {answer?.kind === "choices" && (
        <div className="eval-result">
          <p className="muted small nomargin">
            «{answer.query}» calza con varios ítems. ¿Cuál?
          </p>
          <div className="recipe">
            {answer.options.map((o) => (
              <button className="part-chip" key={o.id} onClick={() => pedir(o.name)}>
                <ItemIcon item={o} size={20} />
                {o.name}
              </button>
            ))}
          </div>
        </div>
      )}

      {answer?.kind === "component" && <ComponentResult c={answer} asked={asked} onPick={pedir} />}
      {answer?.kind === "item" && <EvaluationResult ev={answer} onPick={pedir} />}

      {/* Con qué objetivo se juzgó. Sirve igual para un ítem final y para una pieza. */}
      {answer && "mode" in answer && answer.mode && (
        <div className="row small eval-modes">
          <span className="muted">Juzgarlo como:</span>
          {modes.map((m) => (
            <button key={m.id} className={`chip${answer.mode === m.id ? " on" : ""}`} title={m.hint}
              onClick={() => void evaluar(asked, m.id)}>{m.label}</button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Una pieza de receta: vale lo que valga el ítem final que arma, y lo que ya te da ahora. */
function ComponentResult({ c, asked, onPick }: {
  c: ComponentAnswer; asked: string; onPick: (name: string) => void;
}) {
  return (
    <div className="eval-result">
      <div className="eval-head">
        {c.item && <ItemIcon item={c.item} size={56} />}
        <div className="grow">
          <strong>{c.item?.name ?? asked}</strong>
          {c.verdict && <VerdictChip verdict={c.verdict} />}
          <span className="badge">pieza</span>
          <p className="muted small nomargin">
            {c.item ? `${oro(c.item.gold)} de oro` : ""}
            {c.archetypeLabel ? ` · ${c.archetypeLabel}` : ""}
            {c.modeLabel ? ` · objetivo ${c.modeLabel.toLowerCase()}` : ""}
          </p>
          <p className="muted small nomargin">{c.label}</p>
          <ul className="reasons">{c.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <ItemRecipe parts={c.recipe} />
        </div>
      </div>
      {c.buildsInto.length > 0 && (
        <div className="eval-dests">
          <span className="recipe-label">Con esta pieza armas</span>
          {c.buildsInto.map((b) => (
            <div className="build-item" key={b.id}>
              <ItemIcon item={b} size={36} />
              <div className="grow">
                <button className="link" onClick={() => onPick(b.name)}><strong>{b.name}</strong></button>
                <VerdictChip verdict={b.verdict} />
                <p className="muted small nomargin">{b.label}</p>
              </div>
            </div>
          ))}
          {c.more > 0 && (
            <p className="muted small nomargin">…y {c.more} ítems más que también la usan.</p>
          )}
        </div>
      )}
    </div>
  );
}

function EvaluationResult({ ev, onPick }: { ev: Evaluation; onPick: (name: string) => void }) {
  // El puesto en el ranking ES el veredicto: como barra se lee de un vistazo.
  const pct = Math.max(4, Math.round((1 - (ev.rank - 1) / Math.max(1, ev.pool)) * 100));
  return (
    <div className="eval-result">
      <div className="eval-head">
        <ItemIcon item={{ ...ev, owned: ev.owned }} size={56} />
        <div className="grow">
          <strong>{ev.name}</strong>
          <VerdictChip verdict={ev.verdict} />
          {ev.owned && <span className="badge">ya lo tienes</span>}
          <p className="muted small nomargin">
            {oro(ev.gold)} de oro · {ev.archetypeLabel} · objetivo {ev.modeLabel.toLowerCase()}
          </p>
          <div className="eval-rank">
            <div className="track"><div className="fill" style={{ width: `${pct}%` }} /></div>
            <span>puesto {ev.rank} de {ev.pool}</span>
          </div>
          <VerdictBody v={ev} onPick={onPick} />
          <ItemRecipe parts={ev.recipe} />
        </div>
      </div>
      {ev.otherMode && (
        <p className="eval-other">
          Con el objetivo <strong>{ev.otherMode.modeLabel}</strong> sería{" "}
          <strong>{VERDICT_LABEL[ev.otherMode.verdict]}</strong>: puesto {ev.otherMode.rank} de{" "}
          {ev.otherMode.pool}.
        </p>
      )}
    </div>
  );
}

export const mmss = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const SIDE_LABEL: Record<TimelineEvent["side"], string> = { me: "Tú", ally: "Aliado", enemy: "Enemigo" };

/** Filas normalizadas que pinta el histórico, vengan de la partida actual o de una guardada. */
export interface Step {
  at: number; pid: string; side: TimelineEvent["side"]; champion: string; item: ItemBrief;
  /** El invocador que lo compró. "" si el cliente no publicó el nombre. */
  player?: string;
}

const SIDE_FILTERS: ["all" | TimelineEvent["side"], string][] = [
  ["all", "Todos"], ["me", "Tú"], ["ally", "Aliados"], ["enemy", "Enemigos"],
];

export function StepsByPlayer({ steps }: { steps: Step[] }) {
  const porJugador = new Map<string, { champion: string; side: Step["side"]; player: string; evs: Step[] }>();
  for (const e of steps) {
    const row = porJugador.get(e.pid)
      ?? { champion: e.champion, side: e.side, player: e.player ?? "", evs: [] };
    row.evs.push(e);
    porJugador.set(e.pid, row);
  }
  return (
    <div className="timeline">
      {[...porJugador.entries()].map(([pid, row]) => (
        <div className="tl-player" key={pid}>
          <div className="tl-head">
            <strong>{row.champion}</strong> <span className="pill">{SIDE_LABEL[row.side]}</span>
            {/* El nombre del invocador: el mismo que se ve en el marcador de la partida. */}
            {row.player && <span className="tl-who" title={row.player}>{row.player}</span>}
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

export const fecha = (epoch: number) =>
  new Date(epoch * 1000).toLocaleString("es-CO", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Histórico de compras. En la vista de builds solo muestra la partida en curso (`saved=false`):
 *  las partidas guardadas se miran en la vista de análisis, que es donde además se explican. */
export function TimelinePanel({ timeline, saved: conGuardadas = true }:
  { timeline: GameTimeline; saved?: boolean }) {
  const [side, setSide] = useState<"all" | TimelineEvent["side"]>("all");
  const [games, setGames] = useState<GameSummary[]>([]);
  const [selected, setSelected] = useState<string>("live");
  // Se guarda junto al id que pidió: así no se muestra una partida vieja mientras carga otra,
  // y no hace falta limpiarlo con un setState dentro del efecto.
  const [saved, setSaved] = useState<{ id: string; data: SavedGame } | null>(null);
  const [error, setError] = useState("");

  const cargarLista = () => {
    if (!conGuardadas) return;
    fetch("/api/games?limit=30")
      .then((r) => r.json() as Promise<GameSummary[]>)
      .then(setGames)
      .catch(() => setError("No pude leer el historial"));
  };

  // La lista se refresca cuando arranca o termina la partida en curso: así la recién jugada
  // aparece sola, sin recargar la página.
  const sinPartidaActual = timeline.events.length === 0;
  useEffect(cargarLista, [sinPartidaActual, conGuardadas]);

  useEffect(() => {
    if (selected === "live" || !conGuardadas) return;
    fetch(`/api/games/${encodeURIComponent(selected)}`)
      .then((r) => r.json() as Promise<SavedGame>)
      .then((data) => setSaved({ id: selected, data }))
      .catch(() => setError("No pude leer esa partida"));
  }, [selected, conGuardadas]);

  const viendoVivo = selected === "live";
  const detalle = !viendoVivo && saved?.id === selected ? saved.data : null;
  const steps: Step[] = viendoVivo
    ? timeline.events.map((e) => ({ at: e.at, pid: e.pid, side: e.side, champion: e.champion,
                                    item: e.item, player: e.player }))
    : (detalle?.purchases ?? []).map((p) => ({
        at: p.at, pid: p.pid, side: p.side, champion: p.championName, player: p.playerName,
        item: { id: p.item, name: p.itemName, image: p.itemImage, gold: 0, isComponent: p.isComponent },
      }));
  const completo = viendoVivo ? timeline.fromStart : (detalle?.fromStart ?? true);
  const visibles = steps.filter((e) => side === "all" || e.side === side);

  if (viendoVivo && !timeline.events.length && !games.length) return null;
  if (!conGuardadas && !timeline.events.length) return null;

  return (
    <div className="card">
      <h2>Histórico de compras <span className="muted small">{steps.length} compras</span></h2>
      <div className="row tabs">
        {conGuardadas && (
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
        )}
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
