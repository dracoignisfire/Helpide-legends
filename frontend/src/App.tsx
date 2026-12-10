import { useState } from "react";
import { useLiveState } from "./useLiveState";
import type { AppState, Mode } from "./types";
import {
  AugmentPanel, BenchRanking, BuildCard, ChampList, ItemEvaluator, ItemIcon, ItemRecipe, ManualPanel,
  ModeSelector, ProfileBars, PurchaseReview, TimelinePanel,
} from "./components";

const STATUS_LABEL: Record<AppState["status"], string> = {
  waiting: "Esperando partida", loading: "Cargando partida", champ_select: "Selección de campeón",
  in_game: "En partida", manual: "Modo manual",
};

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
        <main className="grid">
          <section className="col">
            <ModeSelector mode={state.mode} confirmed={state.modeConfirmed} suggested={rec.suggestedMode}
              reason={rec.suggestedReason} onChoose={chooseMode} />
            <div className="card">
              <h2>Tu campeón · {rec.archetypeLabel}</h2>
              <ChampList champs={[state.me]} />
            </div>
            <div className="card">
              <h2>Aliados</h2>
              <ChampList champs={state.allies} />
              <ProfileBars profile={rec.allyProfile} compact />
            </div>
            <div className="card">
              <h2>Enemigos <span className="muted small">{rec.knownEnemies} conocidos</span></h2>
              {state.enemies.length
                ? <ChampList champs={state.enemies} />
                : <p className="muted small">Se conocen al cargar la partida.</p>}
              <ProfileBars profile={rec.enemyProfile} />
            </div>
            <BenchRanking rows={state.benchRanking} />
          </section>

          <section className="col">
            {state.isMayhem && <AugmentPanel ranked={state.augments} />}
            <div className="pair">
              {rec.nextItem && state.status === "in_game" && (
                <div className="card highlight">
                  <h2>Próximo ítem</h2>
                  <div className="hero">
                    <ItemIcon item={rec.nextItem} size={64} />
                    <div className="grow">
                      <strong>{rec.nextItem.name}</strong>
                      <span className="gold small">{rec.nextItem.gold.toLocaleString("es-CO")} de oro</span>
                      <ul className="reasons">{rec.nextItem.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                      <ItemRecipe parts={rec.nextItem.recipe} />
                    </div>
                  </div>
                </div>
              )}
              <ItemEvaluator />
            </div>
            <PurchaseReview purchases={rec.purchases} />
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
                        <ul className="reasons">{it.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
                        <ItemRecipe parts={it.recipe} />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            <div className="card">
              <button onClick={() => void askExplain()} disabled={explaining}>
                {explaining ? "Pensando…" : "Explicar con IA local (opcional)"}
              </button>
              {explain && <p className="explain">{explain}</p>}
            </div>
          </section>
        </main>
      )}

      <div className="stack">
        {state && <TimelinePanel timeline={state.timeline} />}
        <ManualPanel active={state?.status === "manual"} />
      </div>
    </div>
  );
}
