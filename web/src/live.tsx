import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from "react";
import { type Alert, FRAME_HEADER } from "../../shared/types";

type OnFrame = (jpeg: Blob) => void;
interface Live {
  connected: boolean;
  watch: (camera: string, fn: OnFrame) => () => void;
}
const Context = createContext<Live>({ connected: false, watch: () => () => {} });
export const useLive = () => useContext(Context);

/** What to load again when the server says something changed. */
const STALE: Record<string, string[]> = {
  alert: ["alerts", "overview", "insights"],
  alerts_changed: ["alerts", "alert", "overview"],
  cameras: ["cameras", "camera", "overview"],
  agents: ["agents"],
  attendance: ["attendance", "marks", "overview"],
  counts: ["overview", "insights"],
  people: ["people"],
};

export function LiveProvider({ onAlert, children }: { onAlert: (a: Alert) => void; children: ReactNode }) {
  const [connected, setConnected] = useState(false);
  const queries = useQueryClient();
  const watchers = useRef(new Map<string, Set<OnFrame>>());
  const socket = useRef<WebSocket | null>(null);
  const alertRef = useRef(onAlert);
  alertRef.current = onAlert;

  const tell = useRef(() => {
    if (socket.current?.readyState === WebSocket.OPEN)
      socket.current.send(JSON.stringify({ type: "watch", cameras: [...watchers.current.keys()] }));
  });

  useEffect(() => {
    let closed = false;
    let wait = 1000;
    let timer = 0;
    const open = () => {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
      ws.binaryType = "arraybuffer";
      socket.current = ws;
      ws.onopen = () => {
        wait = 1000;
        setConnected(true);
        tell.current();
        void queries.invalidateQueries(); // anything may have happened while the line was down
      };
      ws.onmessage = ({ data }) => {
        if (typeof data === "string") {
          const msg = JSON.parse(data) as { type: string; alert?: Alert };
          for (const key of STALE[msg.type] ?? []) void queries.invalidateQueries({ queryKey: [key] });
          if (msg.type === "alert" && msg.alert) alertRef.current(msg.alert);
          return;
        }
        const id = new TextDecoder().decode(new Uint8Array(data as ArrayBuffer, 0, FRAME_HEADER));
        const jpeg = new Blob([new Uint8Array(data as ArrayBuffer, FRAME_HEADER)], { type: "image/jpeg" });
        watchers.current.get(id)?.forEach((fn) => fn(jpeg));
      };
      ws.onclose = (e) => {
        setConnected(false);
        if (closed) return;
        if (e.code === 4401) return void queries.invalidateQueries({ queryKey: ["me"] });
        timer = window.setTimeout(open, wait);
        wait = Math.min(wait * 2, 30000);
      };
    };
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket.current?.close();
    };
  }, [queries]);

  const value = useMemo<Live>(
    () => ({
      connected,
      watch: (camera, fn) => {
        const set = watchers.current.get(camera) ?? new Set();
        const first = set.size === 0;
        watchers.current.set(camera, set.add(fn));
        if (first) tell.current();
        return () => {
          set.delete(fn);
          if (set.size === 0) {
            watchers.current.delete(camera);
            tell.current();
          }
        };
      },
    }),
    [connected],
  );
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

/** Live pictures of a camera drawn onto a canvas, with the last still until the first one arrives. */
export function LiveView({ camera, still, label }: { camera: string; still?: string; label: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [last, setLast] = useState(0);
  const [stalled, setStalled] = useState(false);
  const { watch, connected } = useLive();

  useEffect(() => {
    let busy = false;
    let at = Date.now();
    const stop = watch(camera, async (jpeg) => {
      at = Date.now();
      if (busy) return; // a slow device skips pictures instead of falling behind
      busy = true;
      try {
        const image = await createImageBitmap(jpeg);
        const c = canvas.current;
        if (c) {
          if (c.width !== image.width || c.height !== image.height) [c.width, c.height] = [image.width, image.height];
          c.getContext("2d")!.drawImage(image, 0, 0);
          setLast((n) => n || 1);
        }
        image.close();
      } finally {
        busy = false;
      }
    });
    const timer = setInterval(() => setStalled(Date.now() - at > 8000), 2000);
    return () => {
      stop();
      clearInterval(timer);
    };
  }, [camera, watch]);

  return (
    <div className="live" role="img" aria-label={label}>
      {!last && still && <img src={still} alt="" />}
      <canvas ref={canvas} hidden={!last} />
      <span className={`live-tag ${last && !stalled && connected ? "on" : ""}`}>
        {last && !stalled && connected ? "Live" : stalled ? "No live picture" : "Connecting"}
      </span>
    </div>
  );
}
