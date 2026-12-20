import { useEffect, useRef, useState } from "react";
import type { AppState } from "./types";

export function useLiveState() {
  const [state, setState] = useState<AppState | null>(null);
  // Cuando llego el ultimo estado, en hora de ESTE aparato. El backend no reenvia el estado cada
  // segundo, asi que los relojes (los hechizos de invocador) extrapolan desde aqui en vez de
  // comparar `updatedAt` contra el reloj local, que en el celular no tiene por que coincidir.
  const [receivedAt, setReceivedAt] = useState(() => Date.now());
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${location.host}/ws`);
      wsRef.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onmessage = (ev: MessageEvent<unknown>) => {
        if (typeof ev.data !== "string") return;
        try {
          setState(JSON.parse(ev.data) as AppState);
          setReceivedAt(Date.now());
        } catch { /* mensaje invalido */ }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stopped) timer = window.setTimeout(connect, 1500);
      };
      ws.onerror = () => ws.close();
    };
    connect();
    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
      wsRef.current?.close();
    };
  }, []);

  const send = (msg: unknown) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  };
  return { state, connected, send, receivedAt };
}
