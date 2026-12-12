import { useState } from "react";
import { useLiveState } from "./useLiveState";
import type { AppState, ItemPick, Mode } from "./types";
import {
  AugmentPanel, BenchRanking, BuildCard, ChampList, GainChips, ItemEvaluator, ItemIcon, ItemRecipe,
  KitPanel, ManualPanel, ModeSelector, ProfileBars, PurchaseReview, Section, TeamStats,
  TimelinePanel, WhyDetails,
} from "./components";

const STATUS_LABEL: Record<AppState["status"], string> = {
  waiting: "Esperando partida", loading: "Cargando partida", champ_select: "Selección de campeón",
  in_game: "En partida", manual: "Modo manual",
};

/** La tarjeta principal: el ítem que toca comprar ahora, con su justificación abierta. */
function NextItem({ item, enGame }: { item: ItemPick; enGame: boolean }) {
  return (
    <div className="card highlight">
      <h2>{enGame ? "Compra esto ahora" : "Primer ítem"}</h2>
      <div className="hero">
        <ItemIcon item={item} size={60} />
        <div className="grow">
          <strong>{item.name}</strong>
          <span className="gold small">{item.gold.toLocaleString("es-CO")} de oro</span>
          <GainChips why={item} />
          <ul className="reasons">{item.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          <WhyDetails why={item} open />
          <ItemRecipe parts={item.recipe} />
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const { state, connected, send } = useLiveState();
  // La explicacion se guarda junto a la build que explica: si la build cambia, deja de mostrarse.
  const [explained, setExplained] = useState<{ key: string; text: string } | null>(null);
  const [explaining, setExplaining] = useState(false);
  const rec = state?.recommendation ?? null;
  const buildKey = rec ? `${rec.mode}:${rec.builds[0]?.items.map((i) => i.id).join(",")}` : "";
  const explain = explained?.key === buildKey ? explained.text : "";

  const chooseMode = (mode: Mode) => send({ type: "mode", mode });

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
    <div className="app">
      <header className="topbar">
        <h1>ARAM Counter</h1>
        <span className="status">
          <span className={`dot ${connected ? "ok" : "off"}`} />
          {state ? STATUS_LABEL[state.status] : "Conectando…"}
        </span>
        {state?.isMayhem && <span className="tag gold">Mayhem</span>}
        <span className="spacer" />
        {rec && (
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

      {state?.message && <div className="notice">{state.message}</div>}

      {state && rec && state.me && (
        <>
          {/* Tres columnas: contexto | qué comprar | revisión. El histórico y las herramientas
              van abajo a todo lo ancho, que es donde su rejilla rinde. */}
          <div className="dash">
            <div className="dcol">
              <Section id="objetivo" eyebrow="Punto de partida" title="Tu campeón y tu objetivo">
                <div className="card">
                  <h2>Tu campeón · {rec.archetypeLabel}</h2>
                  <ChampList champs={[state.me]} />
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
                  ? <NextItem item={rec.nextItem} enGame={state.status === "in_game"} />
                  : (
                    <div className="card">
                      <h2>Compra esto ahora</h2>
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

          <Section id="herramientas" eyebrow="Herramientas" title="Aumentos, histórico y pruebas">
            {state.isMayhem && <AugmentPanel ranked={state.augments} />}
            <TimelinePanel timeline={state.timeline} />
            <div className="card">
              <button onClick={() => void askExplain()} disabled={explaining}>
                {explaining ? "Pensando…" : "Explicar con IA local (opcional)"}
              </button>
              {explain && <p className="explain">{explain}</p>}
            </div>
            <ManualPanel active={state.status === "manual"} />
          </Section>
        </>
      )}

      {/* Sin partida todavia: el modo manual es lo unico que se puede hacer. */}
      {(!state || !rec || !state.me) && (
        <div className="stack">
          {state && <TimelinePanel timeline={state.timeline} />}
          <ManualPanel active={state?.status === "manual"} />
        </div>
      )}
    </div>
  );
}
