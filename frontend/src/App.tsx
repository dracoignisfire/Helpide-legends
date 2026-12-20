import { useEffect, useState } from "react";
import { useLiveState } from "./useLiveState";
import { AnalysisView } from "./analysis";
import { Summoners } from "./summoners";
import type { AppState, ItemPick, Mode, Recommendation } from "./types";
import {
  AugmentPanel, BenchRanking, BuildCard, ChampList, GainChips, ItemEvaluator, ItemIcon, ItemRecipe,
  KitPanel, ManualPanel, ModeSelector, ProfileBars, PurchaseReview, Section, TeamStats,
  TimelinePanel, TimingNote, WhyDetails,
} from "./components";

const STATUS_LABEL: Record<AppState["status"], string> = {
  waiting: "Esperando partida", loading: "Cargando partida", champ_select: "Selección de campeón",
  in_game: "En partida", manual: "Modo manual",
};

/** Las dos vistas: qué comprar ahora, y qué pasó en las partidas ya jugadas.
 *
 * La vista va en el hash para que se pueda compartir el enlace y para que recargar no devuelva
 * siempre a la misma pantalla. No hace falta un router: son dos. El reloj de los hechizos de
 * invocador NO es una vista: se mira de reojo mientras se juega, así que es un popup encima de
 * cualquiera de las dos (ver src/summoners.tsx). */
type View = "builds" | "analisis";
const VIEWS: [View, string, string][] = [
  ["builds", "🧩", "Builds"],
  ["analisis", "📈", "Análisis de partidas"],
];

function viewFromHash(): View {
  const hash = window.location.hash.replace("#", "");
  return VIEWS.some(([id]) => id === hash) ? (hash as View) : "builds";
}

/** El reloj de la partida. Va aquí y no solo en la barra: el consejo de CUÁNDO comprar algo se
 *  lee junto al ítem, y en un tablero a todo el ancho una píldora en la esquina no la ve nadie. */
function Clock({ rec }: { rec: Recommendation }) {
  if (rec.minute === null) return null;
  return (
    <span className="clock" title={rec.gameMinutesMeasured
      ? `Una partida de ${rec.mapLabel} dura ${rec.gameMinutes} min de mediana, medido sobre las partidas de la base`
      : `Se asumen ${rec.gameMinutes} min por partida: todavía no hay partidas de ${rec.mapLabel} en la base para medirlo`}>
      ⏱ minuto {Math.round(rec.minute)} · quedan ~{rec.remainingMinutes} min
    </span>
  );
}

/** La tarjeta principal: el ítem que toca comprar ahora, con su justificación abierta. */
function NextItem({ item, enGame, rec }: { item: ItemPick; enGame: boolean; rec: Recommendation }) {
  return (
    <div className="card highlight">
      <h2>{enGame ? "Compra esto ahora" : "Primer ítem"}<Clock rec={rec} /></h2>
      <div className="hero">
        <ItemIcon item={item} size={60} />
        <div className="grow">
          <strong>{item.name}</strong>
          <span className="gold small">{item.gold.toLocaleString("es-CO")} de oro</span>
          <GainChips why={item} />
          <TimingNote why={item} />
          <ul className="reasons">{item.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <WhyDetails why={item} open />
          <ItemRecipe parts={item.recipe} />
        </div>
      </div>
    </div>
  );
}

/** La vista de siempre: a quién te enfrentas, qué comprar y cómo va tu build. */
function BuildsView({ state, rec, chooseMode }: {
  state: AppState; rec: Recommendation; chooseMode: (mode: Mode) => void;
}) {
  const [explained, setExplained] = useState<{ key: string; text: string } | null>(null);
  const [explaining, setExplaining] = useState(false);
  const buildKey = `${rec.mode}:${rec.builds[0]?.items.map((i) => i.id).join(",")}`;
  // La explicacion se guarda junto a la build que explica: si la build cambia, deja de mostrarse.
  const explain = explained?.key === buildKey ? explained.text : "";

  async function askExplain() {
    setExplaining(true);
    try {
      const r = await fetch("/api/explain", { method: "POST" });
      const data = (await r.json()) as { text?: string; detail?: string };
      setExplained({ key: buildKey, text: r.ok ? data.text ?? "" : `⚠️ ${data.detail ?? "No disponible"}` });
    } catch {
      setExplained({ key: buildKey, text: "⚠️ No se pudo contactar al backend" });
    } finally {
      setExplaining(false);
    }
  }

  return (
    <>
      {/* Tres columnas: contexto | qué comprar | revisión. Las herramientas van abajo a todo lo
          ancho, que es donde su rejilla rinde. */}
      <div className="dash">
        <div className="dcol">
          <Section id="objetivo" eyebrow="Punto de partida" title="Tu campeón y tu objetivo">
            <div className="card">
              <h2>Tu campeón · {rec.archetypeLabel}</h2>
              {state.me && <ChampList champs={[state.me]} />}
              <KitPanel kit={rec.kit} />
            </div>
            <ModeSelector modes={state.modes} mode={state.mode} confirmed={state.modeConfirmed}
              suggested={rec.suggestedMode} reason={rec.suggestedReason} onChoose={chooseMode} />
          </Section>

          <Section id="enemigo" eyebrow="Análisis" title="A quién te enfrentas">
            <div className="card">
              <h2>Enemigos <span className="muted small">{rec.knownEnemies} conocidos</span></h2>
              {state.enemies.length
                ? <>
                    <TeamStats profile={rec.enemyProfile} />
                    <ChampList champs={state.enemies} />
                  </>
                : <p className="muted small">Se conocen al cargar la partida.</p>}
              <ProfileBars profile={rec.enemyProfile} />
            </div>
            <div className="card">
              <h2>Tu equipo</h2>
              <ChampList champs={state.allies} />
              <ProfileBars profile={rec.allyProfile} compact />
            </div>
            <BenchRanking rows={state.benchRanking} />
          </Section>
        </div>

        <div className="dcol">
          <Section id="build" eyebrow="Recomendación" title="Qué comprar">
            {rec.nextItem
              ? <NextItem item={rec.nextItem} enGame={state.status === "in_game"} rec={rec} />
              : (
                <div className="card">
                  <h2>Compra esto ahora<Clock rec={rec} /></h2>
                  <p className="muted small nomargin">
                    Ya tienes los seis ítems de la build: mira la revisión de tus compras.
                  </p>
                </div>
              )}
            {/* Solo la Opción A abierta: las otras se ven por sus iconos y se abren al pedirlas. */}
            {rec.builds.map((b, i) => <BuildCard key={b.title} build={b} open={i === 0} />)}
            {(rec.situational.length > 0 || rec.gaps.length > 0) && (
              <div className="card">
                <h2>Contra esta composición</h2>
                {/* El hueco va aqui, una vez, y no como "pero" de cada item: lo que se puede
                    hacer con esta informacion es comprar uno de los de abajo. */}
                {rec.gaps.length > 0 && (
                  <p className="gaps">
                    <strong>A tu build le falta</strong> {rec.gaps.join(" · ")}
                  </p>
                )}
                <div className="build">
                  {rec.situational.map((it) => (
                    <div className="build-item" key={it.id}>
                      <ItemIcon item={it} size={40} />
                      <div className="grow">
                        <strong>{it.name}</strong>
                        <GainChips why={it} />
                        <TimingNote why={it} />
                        <ul className="reasons">{it.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                        <WhyDetails why={it} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Section>
        </div>

        <div className="dcol">
          <Section id="revision" eyebrow="Revisión" title="Lo que llevas y lo que piensas">
            <div className="duo">
              <PurchaseReview purchases={rec.purchases} />
              <ItemEvaluator modes={state.modes} />
            </div>
          </Section>
        </div>
      </div>

      <Section id="herramientas" eyebrow="Herramientas" title="Aumentos y pruebas">
        {state.isMayhem && <AugmentPanel ranked={state.augments} />}
        {/* Solo la partida en curso: las guardadas se miran en Análisis, con su resumen. */}
        <TimelinePanel timeline={state.timeline} saved={false} />
        <div className="card">
          <button onClick={() => void askExplain()} disabled={explaining}>
            {explaining ? "Pensando…" : "Explicar con IA local (opcional)"}
          </button>
          {explain && <p className="explain">{explain}</p>}
        </div>
        <ManualPanel active={state.status === "manual"} />
      </Section>
    </>
  );
}

export default function App() {
  const { state, connected, send, receivedAt } = useLiveState();
  const [view, setView] = useState<View>(viewFromHash);
  const rec = state?.recommendation ?? null;

  useEffect(() => {
    const onHash = () => setView(viewFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Cambiar el hash dispara el `hashchange` de arriba, que es quien mueve la vista: asi el
  // boton de atras del navegador y escribir la URL a mano hacen exactamente lo mismo.
  const go = (v: View) => window.location.assign(`#${v}`);

  return (
    <div className="app">
      <header className="topbar">
        <h1>Helpide Legends</h1>
        <nav className="mainnav">
          {VIEWS.map(([id, icon, label]) => (
            <button key={id} className={`navbtn${view === id ? " on" : ""}`} onClick={() => go(id)}>
              <span className="ico">{icon}</span>{label}
            </button>
          ))}
        </nav>
        <span className="status">
          <span className={`dot ${connected ? "ok" : "off"}`} />
          {state ? STATUS_LABEL[state.status] : "Conectando…"}
        </span>
        {state?.isMayhem
          ? <span className="tag gold">ARAM: Caos</span>
          : state && <span className="tag">{state.mapLabel}</span>}
        {state?.me?.role && <span className="tag">{state.me.role}</span>}
        <span className="spacer" />
        {view === "builds" && rec && (
          <span className="tag" title={rec.statsPool
            ? "El pool de ítems sale de partidas reales"
            : "Priors de data/core_builds.json"}>
            {rec.priorsSource === "stats"
              ? `📊 partidas reales${rec.priorsPatch ? ` · ${rec.priorsPatch}` : ""}`
              : "📐 reglas"}
          </span>
        )}
        {state?.patch && <span className="tag">Parche {state.patch}</span>}
      </header>

      {view === "analisis" && <AnalysisView />}

      {view === "builds" && (
        <>
          {state?.message && <div className="notice">{state.message}</div>}
          {state && rec && state.me && (
            <BuildsView state={state} rec={rec} chooseMode={(mode) => send({ type: "mode", mode })} />
          )}
          {/* Sin partida todavia: el modo manual es lo unico que se puede hacer. */}
          {(!state || !rec || !state.me) && (
            <div className="stack">
              {state && <TimelinePanel timeline={state.timeline} saved={false} />}
              <ManualPanel active={state?.status === "manual"} />
            </div>
          )}
        </>
      )}

      {/* Encima de todo y en las dos vistas: en una pelea no se navega, se mira. */}
      <Summoners state={state} receivedAt={receivedAt} />
    </div>
  );
}
