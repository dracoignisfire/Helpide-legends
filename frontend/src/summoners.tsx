import { useEffect, useState } from "react";
import { mmss } from "./components";
import type { AppState, SpellRow, SpellSlot } from "./types";

/** El reloj de los hechizos de invocador de los diez jugadores.
 *
 * Tiene su propia vista porque se mira distinto que una build: aquí no se lee nada, se vigila.
 * Lo que la app sabe sola (quién lleva qué, cuánto dura, qué aceleración le vio comprar) y lo
 * que no (cuándo lo lanzó: eso no lo publica ninguna API) se separan a la vista, para que nadie
 * confunda un número medido con un clic.
 */

const AJUSTE = 5; // segundos por toque: nadie marca el lanzamiento en el mismo instante

/** Lo que queda de espera, o null si está listo. */
function restante(s: SpellSlot, now: number | null): number | null {
  if (s.readyAt === null || now === null) return null;
  const falta = s.readyAt - now;
  return falta > 0 ? falta : null;
}

function Tile({ slot, now, onCast, onNudge, onReady }: {
  slot: SpellSlot; now: number | null;
  onCast: () => void; onNudge: (sec: number) => void; onReady: () => void;
}) {
  const falta = restante(slot, now);
  const listo = falta === null;
  const titulo = slot.haste > 0
    ? `${slot.name}: ${Math.round(slot.cooldown)} s (ficha ${slot.baseCooldown} s · ${slot.hasteWhy.join(" · ")})`
    : `${slot.name}: ${Math.round(slot.cooldown)} s`;
  return (
    <div className={`spell${listo ? " listo" : " espera"}`}>
      <button className="spell-hit" onClick={onCast} title={listo ? `${titulo}. Clic: lo acaba de lanzar` : titulo}>
        {slot.image && <img src={slot.image} alt={slot.name} width={34} height={34} />}
        <span className="grow">
          <strong>{slot.name}</strong>
          <span className="spell-time">{listo ? "tócalo al verlo" : mmss(falta)}</span>
        </span>
      </button>
      {!listo && (
        <span className="spell-fix">
          {/* Marcarlo tarde es lo normal: estos dos cuadran el reloj sin volver a empezar. */}
          <button className="link" title={`Lo lanzó ${AJUSTE} s antes de lo marcado`}
            onClick={() => onNudge(AJUSTE)}>−{AJUSTE}s</button>
          <button className="link" title={`Lo lanzó ${AJUSTE} s después de lo marcado`}
            onClick={() => onNudge(-AJUSTE)}>+{AJUSTE}s</button>
          <button className="link" title="Borrar el reloj: estaba mal marcado" onClick={onReady}>✕</button>
        </span>
      )}
    </div>
  );
}

function Fila({ row, now, runa, act }: {
  row: SpellRow; now: number | null; runa: string | null;
  act: (url: string, body: Record<string, unknown>) => void;
}) {
  const cast = (slot: SpellSlot, ago: number) =>
    act("/api/summoners/cast", { pid: row.pid, spell: slot.key, ago: Math.max(0, ago) });
  return (
    <li className={row.side === "me" ? "me" : ""}>
      <div className="spell-who">
        {row.image && <img src={row.image} alt={row.championName} width={32} height={32} />}
        <div className="grow">
          <strong>{row.player || row.championName}</strong>
          {row.player && <span className="muted small"> · {row.championName}</span>}
        </div>
        {runa && (
          <button className={`chip${row.insight ? " on" : ""}`} title={`${runa}: acorta todos sus hechizos. No se puede ver de los demás, se marca si lo deduces.`}
            onClick={() => act("/api/summoners/insight", { pid: row.pid, on: !row.insight })}>
            {runa}
          </button>
        )}
      </div>
      {row.spells.length === 0
        ? <p className="muted small nomargin">El cliente todavía no dice qué lleva.</p>
        : (
          <div className="spells">
            {row.spells.map((s) => (
              <Tile key={s.key} slot={s} now={now}
                onCast={() => cast(s, 0)}
                onNudge={(sec) => cast(s, (now ?? 0) - (s.castAt ?? 0) + sec)}
                onReady={() => act("/api/summoners/ready", { pid: row.pid, spell: s.key })} />
            ))}
          </div>
        )}
    </li>
  );
}

function Equipo({ title, rows, now, runa, act }: {
  title: string; rows: SpellRow[]; now: number | null; runa: string | null;
  act: (url: string, body: Record<string, unknown>) => void;
}) {
  if (!rows.length) return null;
  return (
    <div className="card">
      <h2>{title} <span className="muted small">{rows.length}</span></h2>
      <ul className="spell-rows">
        {rows.map((r) => <Fila key={r.pid} row={r} now={now} runa={runa} act={act} />)}
      </ul>
    </div>
  );
}

export function SummonersView({ state, receivedAt }: { state: AppState | null; receivedAt: number }) {
  const [aviso, setAviso] = useState("");
  // La hora del aparato, releída dos veces por segundo. Va en estado y se lee SOLO desde el
  // temporizador: mirar el reloj mientras se pinta da resultados distintos en cada render.
  const [wall, setWall] = useState(() => Date.now());
  const gameTime = state?.gameTime ?? null;

  useEffect(() => {
    const id = window.setInterval(() => setWall(Date.now()), 500);
    return () => window.clearInterval(id);
  }, []);

  // El estado no viaja cada segundo (solo cuando algo cambia), así que el reloj se extrapola
  // desde el último que llegó: `gameTime` + lo que ha pasado desde que llegó ese mensaje.
  const now = gameTime === null ? null : gameTime + (wall - receivedAt) / 1000;

  const act = (url: string, body: Record<string, unknown>) => {
    void (async () => {
      try {
        const r = await fetch(url, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!r.ok) {
          const data = (await r.json()) as { detail?: string };
          setAviso(data.detail ?? "No se pudo anotar el hechizo");
        } else setAviso("");
      } catch {
        setAviso("No se pudo contactar al backend");
      }
    })();
  };

  const board = state?.summoners;
  const filas = board?.players ?? [];
  const enemigos = filas.filter((f) => f.side === "enemy");
  const mios = filas.filter((f) => f.side !== "enemy");
  const runa = board?.insightRune?.name ?? null;

  return (
    <div className="stack">
      <div className="card">
        <h2>
          Hechizos de invocador
          {now !== null && <span className="clock">⏱ minuto {Math.floor(now / 60)}</span>}
        </h2>
        <p className="muted small">
          La app sabe <strong>quién lleva qué</strong> (lo publica el cliente) y <strong>cuánto
          dura</strong> (la ficha del parche, menos la aceleración que te vio comprar). Lo que
          ninguna API dice es <strong>cuándo lo lanzó</strong>, ni de los enemigos ni de los
          tuyos: eso lo marcas tú con un clic cuando lo ves, y la cuenta la lleva ella.
        </p>
        {board?.mapHaste ? (
          <p className="muted small">
            Este mapa suma {board.mapHaste} de aceleración a todos (<code>summoner_overrides.json</code>).
          </p>
        ) : null}
        {aviso && <p className="error small">{aviso}</p>}
        <div className="row">
          <button className="link" onClick={() => void fetch("/api/summoners", { method: "DELETE" })}>
            Borrar todos los relojes
          </button>
        </div>
      </div>

      {filas.length === 0 && (
        <div className="card">
          <p className="muted nomargin">
            {state?.status === "in_game"
              ? "Esperando a que el cliente publique la partida…"
              : "Entra a una partida: los relojes solo corren dentro de una."}
          </p>
        </div>
      )}

      {filas.length > 0 && (
        <p className="notice ojo">
          👉 Toca el hechizo cuando veas que lo usan. Los relojes <strong>no arrancan solos</strong>:
          ninguna API dice cuándo lanza nadie sus hechizos, así que la app no lo sabe hasta que se
          lo dices. Lo que sí sabe sola es cuánto tarda en volver.
        </p>
      )}

      {/* Los enemigos primero: son los que hay que vigilar. */}
      <div className="duo spell-board">
        <Equipo title="Enemigos" rows={enemigos} now={now} runa={runa} act={act} />
        <Equipo title="Tu equipo" rows={mios} now={now} runa={runa} act={act} />
      </div>
    </div>
  );
}
