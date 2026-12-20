import { useEffect, useState } from "react";
import { mmss } from "./components";
import type { AppState, SpellRow, SpellSlot } from "./types";

/** El reloj de los hechizos de invocador, como POPUP sobre cualquier vista.
 *
 * No es una pestaña: esto se mira de reojo en mitad de una pelea, no se navega hasta ello. Así
 * que vive encima de la app (de la web, nunca del juego: regla 3) y se abre con un toque o con la
 * tecla I, desde donde sea. Cerrado deja ver cuántos relojes van corriendo, que es la mitad de la
 * información sin abrir nada.
 *
 * Lo que la app sabe sola (quién lleva qué, cuánto tarda en volver, qué aceleración le vio
 * comprar) y lo que no (cuándo lo lanzó: eso no lo publica ninguna API) se separan a la vista.
 */

const AJUSTE = 5; // segundos por toque: nadie marca el lanzamiento en el mismo instante
const TECLA = "i"; // acceso rápido: una sola letra, que es lo que se pulsa sin mirar el teclado

/** Lo que queda de espera, o null si está listo. */
function restante(s: SpellSlot, now: number | null): number | null {
  if (s.readyAt === null || now === null) return null;
  const falta = s.readyAt - now;
  return falta > 0 ? falta : null;
}

function corriendo(rows: SpellRow[], now: number | null): number {
  return rows.reduce((n, f) => n + f.spells.filter((s) => restante(s, now) !== null).length, 0);
}

/** Una fila: el campeón y sus hechizos, en una sola línea. */
function Fila({ row, now, runa, abierto, setAbierto, act }: {
  row: SpellRow; now: number | null; runa: string | null;
  abierto: string | null; setAbierto: (k: string | null) => void;
  act: (url: string, body: Record<string, unknown>) => void;
}) {
  const cast = (slot: SpellSlot, ago: number) =>
    act("/api/summoners/cast", { pid: row.pid, spell: slot.key, ago: Math.max(0, ago) });
  const activo = row.spells.find((s) => `${row.pid}|${s.key}` === abierto);

  return (
    <li className={row.side === "me" ? "me" : ""}>
      <div className="sp-line">
        {row.image && <img className="sp-face" src={row.image} alt="" width={24} height={24} />}
        <span className="sp-name" title={row.player || row.championName}>{row.championName}</span>
        {runa && (
          <button className={`sp-rune${row.insight ? " on" : ""}`}
            title={`${runa}: le acorta todos los hechizos. No se puede ver de los demás; márcalo si lo deduces.`}
            onClick={() => act("/api/summoners/insight", { pid: row.pid, on: !row.insight })}>✦</button>
        )}
        <span className="sp-chips">
          {row.spells.length === 0 && <span className="muted small">sin datos</span>}
          {row.spells.map((s) => {
            const falta = restante(s, now);
            const clave = `${row.pid}|${s.key}`;
            const detalle = s.haste > 0
              ? `${s.name}: ${Math.round(s.cooldown)} s (ficha ${s.baseCooldown} s · ${s.hasteWhy.join(" · ")})`
              : `${s.name}: ${Math.round(s.cooldown)} s`;
            return (
              <button key={s.key} className={`sp-chip${falta === null ? "" : " va"}`}
                title={falta === null
                  ? `${detalle}. Tócalo cuando lo veas lanzar`
                  : `${detalle}. Tócalo para corregir el reloj`}
                onClick={() => (falta === null ? cast(s, 0) : setAbierto(abierto === clave ? null : clave))}>
                {s.image && <img src={s.image} alt={s.name} width={20} height={20} />}
                <span>{falta === null ? "tócalo" : mmss(falta)}</span>
              </button>
            );
          })}
        </span>
      </div>
      {/* Las correcciones, solo del hechizo que tocaste: en reposo la fila se queda en una línea. */}
      {activo && (
        <div className="sp-fix">
          <span className="muted">{activo.name}</span>
          <button className="link" title="Lo lanzó antes de lo marcado"
            onClick={() => cast(activo, (now ?? 0) - (activo.castAt ?? 0) + AJUSTE)}>−{AJUSTE}s</button>
          <button className="link" title="Lo lanzó después de lo marcado"
            onClick={() => cast(activo, (now ?? 0) - (activo.castAt ?? 0) - AJUSTE)}>+{AJUSTE}s</button>
          <button className="link" title="Lo acaba de lanzar otra vez"
            onClick={() => cast(activo, 0)}>reiniciar</button>
          <button className="link" title="Estaba mal marcado" onClick={() => {
            act("/api/summoners/ready", { pid: row.pid, spell: activo.key });
            setAbierto(null);
          }}>borrar</button>
        </div>
      )}
    </li>
  );
}

function Grupo({ title, rows, ...resto }: {
  title: string; rows: SpellRow[]; now: number | null; runa: string | null;
  abierto: string | null; setAbierto: (k: string | null) => void;
  act: (url: string, body: Record<string, unknown>) => void;
}) {
  if (!rows.length) return null;
  return (
    <>
      <h3 className="sp-group">{title}</h3>
      <ul className="sp-rows">
        {rows.map((r) => <Fila key={r.pid} row={r} {...resto} />)}
      </ul>
    </>
  );
}

export function Summoners({ state, receivedAt }: { state: AppState | null; receivedAt: number }) {
  const [abierta, setAbierta] = useState(false);
  const [abierto, setAbierto] = useState<string | null>(null);
  const [aviso, setAviso] = useState("");
  // La hora del aparato, releída dos veces por segundo. Va en estado y se lee SOLO desde el
  // temporizador: mirar el reloj mientras se pinta da resultados distintos en cada render.
  const [wall, setWall] = useState(() => Date.now());
  const gameTime = state?.gameTime ?? null;

  useEffect(() => {
    const id = window.setInterval(() => setWall(Date.now()), 500);
    return () => window.clearInterval(id);
  }, []);

  // Acceso rápido con el teclado. Se ignora mientras se escribe en un campo: el buscador de
  // ítems tiene una "i" como cualquier otra letra.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = document.activeElement;
      const escribiendo = el instanceof HTMLElement
        && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
      if (escribiendo || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key.toLowerCase() === TECLA) setAbierta((v) => !v);
      if (e.key === "Escape") setAbierta(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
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

  const filas = state?.summoners.players ?? [];
  const runa = state?.summoners.insightRune?.name ?? null;
  const vivos = corriendo(filas, now);
  const comunes = { now, runa, abierto, setAbierto, act };

  return (
    <>
      <button className={`sp-fab${abierta ? " on" : ""}`} onClick={() => setAbierta((v) => !v)}
        title={`Hechizos de invocador (tecla ${TECLA.toUpperCase()})`}>
        <span className="sp-fab-ico">⏱</span>
        {vivos > 0 && <span className="sp-badge">{vivos}</span>}
      </button>

      {abierta && (
        <div className="sp-pop">
          <div className="sp-head">
            <strong>Invocadores</strong>
            {now !== null && <span className="muted small">min {Math.floor(now / 60)}</span>}
            <span className="spacer" />
            <button className="link" onClick={() => setAbierta(false)} title="Cerrar (Esc)">✕</button>
          </div>

          {filas.length === 0
            ? (
              <p className="muted small sp-empty">
                {state?.status === "in_game"
                  ? "Esperando a que el cliente publique la partida…"
                  : "Los relojes solo corren dentro de una partida."}
              </p>
            )
            : (
              <>
                <p className="sp-tip">
                  👉 Toca el hechizo cuando veas que lo usan: los relojes <strong>no arrancan
                  solos</strong>. Ninguna API dice cuándo lanza nadie nada; lo que la app sí sabe
                  sola es cuánto tarda en volver.
                </p>
                <div className="sp-body">
                  <Grupo title="Enemigos" rows={filas.filter((f) => f.side === "enemy")} {...comunes} />
                  <Grupo title="Tu equipo" rows={filas.filter((f) => f.side !== "enemy")} {...comunes} />
                </div>
              </>
            )}

          {aviso && <p className="error small sp-empty">{aviso}</p>}
          {filas.length > 0 && (
            <div className="sp-foot">
              <button className="link" onClick={() => void fetch("/api/summoners", { method: "DELETE" })}>
                Borrar todos
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
