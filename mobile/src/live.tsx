import { useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from "react";
import { AppState, Image, Platform, View } from "react-native";
import { type Alert, FRAME_HEADER } from "../../shared/types";
import { current, picture } from "./client";
import { Text } from "./ui";

type OnFrame = (uri: string) => void;
const Context = createContext<{ connected: boolean; watch: (id: string, fn: OnFrame) => () => void }>({
  connected: false, watch: () => () => {},
});
export const useLive = () => useContext(Context);

const STALE: Record<string, string[]> = {
  alert: ["alerts", "overview"], alerts_changed: ["alerts", "alert", "overview"], cameras: ["cameras"],
  attendance: ["attendance", "overview"], counts: ["overview"],
};

const ABC = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
/** Pictures reach the Image component as text. Built in pieces, because one huge string concatenation is slow. */
export function base64(bytes: Uint8Array): string {
  const parts: string[] = [];
  let out = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const [a, b, c] = [bytes[i], bytes[i + 1], bytes[i + 2]];
    out += ABC[a >> 2] + ABC[((a & 3) << 4) | ((b ?? 0) >> 4)]
      + (b === undefined ? "=" : ABC[((b & 15) << 2) | ((c ?? 0) >> 6)]) + (c === undefined ? "=" : ABC[c & 63]);
    if (out.length > 8000) { parts.push(out); out = ""; }
  }
  return parts.join("") + out;
}

export function LiveProvider({ onAlert, children }: { onAlert: (a: Alert) => void; children: ReactNode }) {
  const queries = useQueryClient();
  const [connected, setConnected] = useState(false);
  const watchers = useRef(new Map<string, Set<OnFrame>>());
  const socket = useRef<WebSocket | null>(null);
  const alertRef = useRef(onAlert);
  useEffect(() => { alertRef.current = onAlert; }, [onAlert]);

  const tell = useRef(() => {
    if (socket.current?.readyState === WebSocket.OPEN)
      socket.current.send(JSON.stringify({ type: "watch", cameras: [...watchers.current.keys()] }));
  });

  useEffect(() => {
    let active = true;
    let wait = 1000;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const open = () => {
      const s = current();
      if (!s || !active || socket.current) return;
      const url = `${s.server.replace(/^http/, "ws")}/api/live`;
      // React Native takes headers as a third argument, which the browser types don't know.
      const Socket = WebSocket as unknown as new (u: string, p?: string[], o?: object) => WebSocket;
      const ws = Platform.OS === "web" ? new WebSocket(url) : new Socket(url, [], { headers: { Authorization: `Bearer ${s.token}` } });
      ws.binaryType = "arraybuffer";
      socket.current = ws;
      ws.onopen = () => {
        wait = 1000;
        setConnected(true);
        tell.current();
        void queries.invalidateQueries();
      };
      ws.onmessage = ({ data }) => {
        if (typeof data === "string") {
          const msg = JSON.parse(data) as { type: string; alert?: Alert };
          for (const key of STALE[msg.type] ?? []) void queries.invalidateQueries({ queryKey: [key] });
          if (msg.type === "alert" && msg.alert) alertRef.current(msg.alert);
          return;
        }
        const bytes = new Uint8Array(data as ArrayBuffer);
        const id = String.fromCharCode(...bytes.subarray(0, FRAME_HEADER));
        const fns = watchers.current.get(id);
        if (!fns?.size) return;
        const uri = `data:image/jpeg;base64,${base64(bytes.subarray(FRAME_HEADER))}`;
        fns.forEach((fn) => fn(uri));
      };
      ws.onclose = () => {
        if (socket.current !== ws) return;
        socket.current = null;
        setConnected(false);
        if (active) { timer = setTimeout(open, wait); wait = Math.min(wait * 2, 30000); }
      };
    };
    const close = () => { clearTimeout(timer); const ws = socket.current; socket.current = null; ws?.close(); setConnected(false); };
    open();
    // In the background the phone would cut the line anyway. Push messages take over there.
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active") { active = true; open(); } else if (state === "background") { active = false; close(); }
    });
    return () => { active = false; sub.remove(); close(); };
  }, [queries]);

  const value = useMemo(() => ({
    connected,
    watch: (id: string, fn: OnFrame) => {
      const set = watchers.current.get(id) ?? new Set<OnFrame>();
      watchers.current.set(id, set.add(fn));
      if (set.size === 1) tell.current();
      return () => {
        set.delete(fn);
        if (!set.size) { watchers.current.delete(id); tell.current(); }
      };
    },
  }), [connected]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function LiveView({ camera, still, name }: { camera: string; still?: string; name: string }) {
  const { watch, connected } = useLive();
  const [uri, setUri] = useState("");
  const [fresh, setFresh] = useState(false);
  useEffect(() => {
    let at = 0;
    const stop = watch(camera, (u) => { at = Date.now(); setUri(u); setFresh(true); });
    const timer = setInterval(() => { if (Date.now() - at > 8000) setFresh(false); }, 2000);
    return () => { stop(); clearInterval(timer); };
  }, [camera, watch]);
  const on = fresh && connected;
  return (
    <View style={{ aspectRatio: 16 / 9, backgroundColor: "#0b1512" }}>
      {(uri || still) && <Image source={uri ? { uri } : picture(still!)} fadeDuration={0} resizeMode="contain"
        style={{ width: "100%", height: "100%" }} accessibilityLabel={`Live picture of ${name}`} />}
      <View style={{ position: "absolute", left: 10, top: 10, flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: "#000000a8", borderRadius: 4, paddingHorizontal: 9 }}>
        {on && <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: "#ff5a3d" }} />}
        <Text kind="small" style={{ color: "#fff" }}>{on ? "Live" : uri ? "No live picture" : "Connecting"}</Text>
      </View>
    </View>
  );
}
