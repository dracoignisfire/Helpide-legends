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

/** Las secciones, en el orden en que se leen. El índice de arriba sale de aquí. */
const NAV: [string, string][] = [
  ["objetivo", "Objetivo"], ["enemigo", "Enemigo"], ["build", "Build"],
  ["revision", "Revisión"], ["herramientas", "Herramientas"],
];

/** La tarjeta principal: el ítem que toca comprar ahora, con su justificación abierta. */
function NextItem({ item, enGame }: { item: ItemPick; enGame: boolean }) {
  return (
    <div className="card highlight">
      <h2>{enGame ? "Compra esto ahora" : "Primer ítem"}</h2>
      <div className="hero">
        <ItemIcon item={item} size={64} />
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
          <nav className="secnav">
            {NAV.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
          </nav>

          <Section id="objetivo" eyebrow="Punto de partida" title="Tu campeón y tu objetivo"
            hint="Todo lo de abajo se calcula para este campeón y este objetivo.">
            <div className="trio">
              <div className="card">
                <h2>Tu campeón · {rec.archetypeLabel}</h2>
                <ChampList champs={[state.me]} />
                <KitPanel kit={rec.kit} />
              </div>
              <ModeSelector mode={state.mode} confirmed={state.modeConfirmed} suggested={rec.suggestedMode}
                reason={rec.suggestedReason} onChoose={chooseMode} />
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
            </div>
          </Section>

          <Section id="enemigo" eyebrow="Análisis" title="A quién te enfrentas"
            hint="Estos son los números contra los que el motor calcula tu daño y tu aguante.">
            <div className="duo">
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
            </div>
            <BenchRanking rows={state.benchRanking} />
          </Section>

          <Section id="build" eyebrow="Recomendación" title="Qué comprar"
            hint="En orden. Cada ítem dice cuánto suma y con qué se multiplica.">
            {rec.builds.map((b) => <BuildCard key={b.title} build={b} />)}
            {rec.situational.length > 0 && (
              <div className="card">
                <h2>Situacionales contra esta composición</h2>
                <div className="build">
                  {rec.situational.map((it) => (
                    <div className="build-item" key={it.id}>
                      <ItemIcon item={it} size={40} />
                      <div className="grow">
                        <strong>{it.name}</strong>
                        <GainChips why={it} />
                        <ul className="reasons">{it.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                        <WhyDetails why={it} />
                        <ItemRecipe parts={it.recipe} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Section>

          <Section id="revision" eyebrow="Revisión" title="Lo que llevas y lo que estás pensando"
            hint="El mismo motor juzga lo que ya compraste y lo que todavía no.">
            <div className="duo">
              <PurchaseReview purchases={rec.purchases} />
              <ItemEvaluator />
            </div>
          </Section>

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
