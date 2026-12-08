import { useEffect, useMemo, useState } from "react";
import type { Build, Champ, Dim, ItemBrief, ItemPick, Mode, Profile } from "./types";

export function ItemIcon({ item, size = 44 }: { item: ItemBrief | ItemPick; size?: number }) {
  const owned = "owned" in item && item.owned;
  return (
    <img className={`item${owned ? " owned" : ""}`} src={item.image} alt={item.name} title={item.name}
      width={size} height={size} />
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
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function ManualPanel({ active }: { active: boolean }) {
  const [champs, setChamps] = useState<{ key: string; name: string }[]>([]);
  const [open, setOpen] = useState(false);
  const [me, setMe] = useState("");
  const [allies, setAllies] = useState<string[]>(["", "", "", ""]);
  const [enemies, setEnemies] = useState<string[]>(["", "", "", "", ""]);
  const [error, setError] = useState("");

  useEffect(() => {
    if (open && !champs.length) {
      fetch("/api/champions").then((r) => r.json()).then(setChamps)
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
    };
    const r = await fetch("/api/manual", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) setError((await r.json()).detail ?? "Error");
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
            <button onClick={submit} disabled={!me}>Calcular</button>
            {active && (
              <button onClick={() => fetch("/api/manual", { method: "DELETE" })}>Salir del modo manual</button>
            )}
          </div>
          {error && <p className="error">{error}</p>}
        </>
      )}
    </div>
  );
}
