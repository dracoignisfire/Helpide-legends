import { useEffect, useState } from "react";
import {
  ItemIcon, ProfileBars, PurchaseReview, Section, StepsByPlayer, TeamStats, fecha,
} from "./components";
import type { Step } from "./components";
import type {
  Analysis, AnalysisAnswer, Factor, GameSummary, PlayerLine, SavedGame, TeamTotals,
} from "./types";

const mil = (n: number) => (Math.abs(n) < 1000 ? String(n) : `${(n / 1000).toFixed(1).replace(".", ",")}k`);
const pct = (x: number) => `${Math.round(x * 100)} %`;

const SCOPE_LABEL: Record<Factor["scope"], string> = {
  equipo: "Equipo", tu: "Tú", build: "Build",
};

/** Una partida en la lista de la izquierda. Las que no se pueden analizar van etiquetadas. */
function GameRow({ g, active, onPick }: { g: GameSummary; active: boolean; onPick: () => void }) {
  const res = g.win === null ? "" : g.win ? "win" : "loss";
  return (
    <li>
      <button className={`game-row${active ? " on" : ""}`} onClick={onPick}>
        <span className={`res ${res || "unknown"}`}>
          {g.win === null ? "—" : g.win ? "V" : "D"}
        </span>
        <span className="grow">
          <strong>{g.myChampion ?? "?"}</strong>
          <span className="muted small">
            {fecha(g.startedAt)}
            {g.gameMode === "KIWI" ? " · Caos" : g.gameMode === "CLASSIC" ? " · Grieta" : ""}
          </span>
        </span>
        {!g.analyzed && <span className="tag warn-tag" title="Sin marcador final guardado">sin análisis</span>}
      </button>
    </li>
  );
}

/** Un factor medido, con su barra: el largo es cuánto pesó, el color para qué lado. */
function FactorRow({ f }: { f: Factor }) {
  return (
    <li className={`factor ${f.side}`}>
      <div className="f-head">
        <strong>{f.title}</strong>
        <span className="pill">{SCOPE_LABEL[f.scope]}</span>
        <span className="spacer" />
        <span className="f-bar"><i style={{ width: `${Math.min(100, Math.abs(f.impact) * 100)}%` }} /></span>
      </div>
      <p className="nomargin">{f.detail}</p>
    </li>
  );
}

const TOTAL_ROWS: [keyof TeamTotals, string][] = [
  ["kills", "Bajas"], ["deaths", "Muertes"], ["gold", "Oro"], ["damage", "Daño a campeones"],
  ["taken", "Daño recibido"], ["mitigated", "Daño bloqueado"], ["heal", "Curación"],
];

function TeamTable({ teams }: { teams: Analysis["teams"] }) {
  return (
    <table className="totals">
      <thead>
        <tr><th /><th>Tu equipo</th><th>Rival</th></tr>
      </thead>
      <tbody>
        {TOTAL_ROWS.map(([key, label]) => (
          <tr key={key}>
            <th>{label}</th>
            <td className={teams.mine[key] >= teams.theirs[key] ? "better" : ""}>{mil(teams.mine[key])}</td>
            <td className={teams.theirs[key] > teams.mine[key] ? "better" : ""}>{mil(teams.theirs[key])}</td>
          </tr>
        ))}
        <tr>
          <th>Tipo de daño</th>
          <td>{pct(teams.mine.physicalShare)} físico</td>
          <td>{pct(teams.theirs.physicalShare)} físico</td>
        </tr>
      </tbody>
    </table>
  );
}

/** El marcador de los diez, tu equipo primero y tú arriba. */
function Scoreboard({ players }: { players: PlayerLine[] }) {
  return (
    <div className="table-wrap">
      <table className="score">
        <thead>
          <tr>
            <th>Campeón</th><th>K/D/A</th><th>Oro</th><th>Daño</th><th>Recibido</th>
            <th>Bloqueado</th><th>Ítems</th>
          </tr>
        </thead>
        <tbody>
          {players.map((p, i) => (
            <tr key={`${p.champion}-${i}`} className={`${p.side}${p.isMe ? " me" : ""}`}>
              <th>
                {p.image && <img src={p.image} alt="" width={26} height={26} />}
                <span className="grow">
                  <strong>{p.championName}</strong>
                  <span className="muted small">
                    {p.name || p.archetypeLabel}
                  </span>
                </span>
              </th>
              <td className="num">{p.kills}/{p.deaths}/{p.assists}</td>
              <td className="num">{mil(p.gold)}</td>
              <td className="num">
                {mil(p.damage)}
                <span className="track"><span className="fill" style={{ width: `${Math.min(100, p.damageShare * 200)}%` }} /></span>
              </td>
              <td className="num">{mil(p.taken)}</td>
              <td className="num">{mil(p.mitigated)}</td>
              <td>
                <span className="mini-items">
                  {p.items.map((it, k) => <ItemIcon key={`${it.id}-${k}`} item={it} size={22} />)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AnalysisBody({ a, saved }: { a: Analysis; saved: SavedGame | null }) {
  const steps: Step[] = (saved?.purchases ?? []).map((p) => ({
    at: p.at, pid: p.pid, side: p.side, champion: p.championName, player: p.playerName,
    item: { id: p.item, name: p.itemName, image: p.itemImage, gold: 0, isComponent: p.isComponent },
  }));
  return (
    <>
      <Section id="resumen" eyebrow="Resultado" title="Por qué se decidió">
        <div className={`card highlight verdict-card ${a.win === null ? "" : a.win ? "win" : "loss"}`}>
          <div className="row">
            <span className={`res big ${a.win === null ? "unknown" : a.win ? "win" : "loss"}`}>
              {a.win === null ? "—" : a.win ? "Victoria" : "Derrota"}
            </span>
            <span className="tag">{a.duration}</span>
            {a.gameMode === "KIWI"
              ? <span className="tag gold">ARAM: Caos</span>
              : <span className="tag">{a.mapLabel}</span>}
            {a.modeLabel && <span className="tag">Objetivo: {a.modeLabel}</span>}
          </div>
          <p className="headline">{a.headline}</p>
          {a.summary.length > 0 && (
            <ul className="reasons">{a.summary.map((t) => <li key={t}>{t}</li>)}</ul>
          )}
          {!a.fromStart && (
            <p className="warn small">
              El histórico de compras de esta partida empezó tarde, así que el ritmo de compras no
              se midió.
            </p>
          )}
          <p className="muted small">{a.caveat}</p>
        </div>

        <div className="card">
          <h2>Lo que se midió <span className="muted small">{a.factors.length} factores</span></h2>
          <ul className="factors">{a.factors.map((f) => <FactorRow key={f.key} f={f} />)}</ul>
        </div>
      </Section>

      <Section id="marcador" eyebrow="Marcador" title="Cómo terminó la partida">
        <div className="duo">
          <div className="card">
            <h2>Los dos equipos</h2>
            <TeamTable teams={a.teams} />
          </div>
          {a.enemyProfile && (
            <div className="card">
              <h2>El rival, con sus ítems finales</h2>
              <TeamStats profile={a.enemyProfile} />
              <ProfileBars profile={a.enemyProfile} />
            </div>
          )}
        </div>
        <div className="card">
          <h2>Marcador completo</h2>
          <Scoreboard players={a.players} />
        </div>
      </Section>

      <Section id="build-final" eyebrow="Build" title="Tus ítems contra ese equipo">
        {(a.build.gaps.length > 0 || a.build.theirGaps.length > 0) && (
          <div className="card">
            <h2>Huecos que quedaron</h2>
            {a.build.gaps.length > 0 && (
              <p className="gaps">
                <strong>A tu equipo le faltó</strong> {a.build.gaps.join(" · ")}
              </p>
            )}
            {a.build.theirGaps.length > 0 && (
              <p className="gaps good">
                <strong>Al rival le faltó</strong> {a.build.theirGaps.join(" · ")}
              </p>
            )}
            {a.build.gaps.length === 0 && (
              <p className="muted small nomargin">Tu equipo cubrió todo lo que pedía el rival.</p>
            )}
          </div>
        )}
        <PurchaseReview purchases={a.build.items} title="Tus ítems al final, juzgados por el motor" />
        {a.build.unknown.length > 0 && (
          <div className="card">
            <h2>Lo que el motor no pudo juzgar</h2>
            <p className="muted small nomargin">
              {a.build.unknown.join(" · ")} — {a.build.unknown.length === 1 ? "sale" : "salen"} en
              la tienda de Mayhem pero {a.build.unknown.length === 1 ? "no está" : "no están"} en
              el pool del motor, así que no {a.build.unknown.length === 1 ? "tiene" : "tienen"}
              {" "}stats con las que medir. Por eso tampoco se midieron las resistencias de esta
              build: no se puede decir que faltaran si pudieran estar justo ahí.
            </p>
          </div>
        )}
        {steps.length > 0 && (
          <div className="card">
            <h2>Cómo se armó cada build <span className="muted small">{steps.length} compras</span></h2>
            <StepsByPlayer steps={steps} />
          </div>
        )}
      </Section>
    </>
  );
}

/** La vista de análisis: la lista de partidas a un lado y, al otro, por qué se ganó o se perdió. */
export function AnalysisView() {
  const [games, setGames] = useState<GameSummary[]>([]);
  const [selected, setSelected] = useState("");
  // Se guarda junto al id que pidió: así nunca se pinta el análisis de otra partida mientras carga.
  const [data, setData] = useState<{ id: string; analysis: AnalysisAnswer; saved: SavedGame | null } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/api/games?limit=50")
      .then((r) => r.json() as Promise<GameSummary[]>)
      .then((gs) => {
        setGames(gs);
        setSelected((prev) => prev || gs[0]?.id || "");
      })
      .catch(() => setError("No pude leer el historial de partidas"));
  }, []);

  useEffect(() => {
    if (!selected) return;
    const id = encodeURIComponent(selected);
    Promise.all([
      fetch(`/api/games/${id}/analysis`).then((r) => r.json() as Promise<AnalysisAnswer>),
      fetch(`/api/games/${id}`).then((r) => (r.ok ? (r.json() as Promise<SavedGame>) : null)),
    ])
      .then(([analysis, saved]) => {
        setError("");
        setData({ id: selected, analysis, saved });
      })
      .catch(() => setError("No pude leer el análisis de esa partida"));
  }, [selected]);

  // Lo que hay pintado es de la partida pedida o no es: no hace falta un estado de carga aparte.
  const actual = data?.id === selected ? data : null;
  const cargando = Boolean(selected) && actual === null && !error;

  return (
    <div className="analysis-grid">
      <div className="dcol">
        <div className="card games-card">
          <h2>Partidas <span className="muted small">{games.length}</span></h2>
          {games.length === 0 && !error && (
            <p className="muted small nomargin">
              Todavía no hay partidas guardadas. Juega una con la app abierta y aparecerá acá.
            </p>
          )}
          <ul className="games">
            {games.map((g) => (
              <GameRow key={g.id} g={g} active={g.id === selected} onPick={() => setSelected(g.id)} />
            ))}
          </ul>
        </div>
      </div>

      <div className="dcol">
        {error && <div className="card"><p className="error nomargin">{error}</p></div>}
        {cargando && <div className="card"><p className="muted nomargin">Analizando…</p></div>}
        {actual?.analysis.supported === false && (
          <div className="card">
            <h2>Esta partida no se puede analizar</h2>
            <p className="warn">{actual.analysis.reason}</p>
            <p className="muted small nomargin">
              El análisis necesita el marcador final que publica el cliente de League. La app lo
              guarda desde esta versión y solo puede pedir las partidas que el cliente todavía
              tenga en su historial reciente, así que las anteriores se quedan sin resumen. Las
              compras sí están guardadas y se siguen viendo.
            </p>
            {actual.saved && actual.saved.purchases.length > 0 && (
              <div className="card-inset">
                <h3>Compras de esa partida</h3>
                <StepsByPlayer steps={actual.saved.purchases.map((p) => ({
                  at: p.at, pid: p.pid, side: p.side, champion: p.championName, player: p.playerName,
                  item: { id: p.item, name: p.itemName, image: p.itemImage, gold: 0, isComponent: p.isComponent },
                }))} />
              </div>
            )}
          </div>
        )}
        {actual?.analysis.supported === true && (
          <AnalysisBody a={actual.analysis} saved={actual.saved} />
        )}
      </div>
    </div>
  );
}
