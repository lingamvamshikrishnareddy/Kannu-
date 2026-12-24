import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell, CalendarCheck, ChartColumn, Cctv, Moon, Plug, Settings as Cog, ShieldCheck, Sun, Users,
} from "lucide-react";
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from "react-router";
import type { Alert, Me, Overview } from "../../shared/types";
import { api, ApiError } from "./api";
import { LiveProvider, useLive } from "./live";
import { Forgot, SetPassword, SignIn, SignUp } from "./pages/Gate";
import { Today } from "./pages/Today";
import { Session, useMe } from "./session";
import { Button, Empty, Load, useSay } from "./ui";

const Cameras = lazy(() => import("./pages/Cameras"));
const CameraPage = lazy(() => import("./pages/Camera"));
const Alerts = lazy(() => import("./pages/Alerts"));
const Attendance = lazy(() => import("./pages/Attendance"));
const Entry = lazy(() => import("./pages/Entry"));
const Insights = lazy(() => import("./pages/Insights"));
const Setup = lazy(() => import("./pages/Setup"));
const Settings = lazy(() => import("./pages/Settings"));

function stored(key: string) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function store(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* private window: the choice lasts until reload */ }
}

function useTheme() {
  const [theme, set] = useState(() =>
    stored("theme") ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  return [theme, () => { const next = theme === "dark" ? "light" : "dark"; store("theme", next); set(next); }] as const;
}

/** Two short tones made in the browser, so no sound file is needed. */
function chime(audio: AudioContext) {
  [880, 660].forEach((hz, i) => {
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    const at = audio.currentTime + i * 0.22;
    osc.frequency.value = hz;
    gain.gain.setValueAtTime(0.25, at);
    gain.gain.exponentialRampToValueAtTime(0.001, at + 0.2);
    osc.connect(gain).connect(audio.destination);
    osc.start(at);
    osc.stop(at + 0.21);
  });
}

function Shell() {
  const { user, organization, can } = useMe();
  const { connected } = useLive();
  const [theme, flip] = useTheme();
  const queries = useQueryClient();
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/overview"), refetchInterval: 60000 });
  const [late, setLate] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setLate(!connected), connected ? 0 : 4000);
    return () => clearTimeout(t);
  }, [connected]);
  const open = overview.data?.open_alerts ?? 0;
  const links = [
    ["/", "Today", Sun], ["/cameras", "Cameras", Cctv], ["/alerts", "Alerts", Bell],
    ...(can("operator") ? [["/attendance", "Attendance", CalendarCheck], ["/entry", "Entry checks", ShieldCheck]] : []),
    ["/insights", "Insights", ChartColumn],
    ...(can("admin") ? [["/setup", "Setup", Plug]] : []),
    ["/settings", can("admin") ? "Settings" : "Account", can("admin") ? Cog : Users],
  ] as [string, string, typeof Bell][];
  async function leave() {
    await api("/auth/signout", "POST").catch(() => {});
    queries.clear();
    location.assign("/signin");
  }
  return (
    <div className="shell">
      <nav className="rail" aria-label="Main">
        <div className="brand"><img src="/icon.svg" alt="" />Pehrio</div>
        {links.map(([to, text, Icon]) => (
          <NavLink key={to} to={to} end={to === "/"}>
            <Icon size={19} aria-hidden />{text}
            {to === "/alerts" && open > 0 && <b aria-label={`${open} new`}>{open > 99 ? "99+" : open}</b>}
          </NavLink>
        ))}
        <div className="rail-end">
          <strong>{user.name}</strong><div>{organization.name}</div>
          <button type="button" onClick={flip}>
            {theme === "dark" ? <><Sun size={14} aria-hidden /> Light colours</> : <><Moon size={14} aria-hidden /> Dark colours</>}
          </button>
          <button type="button" onClick={leave}>Sign out</button>
        </div>
      </nav>
      <main>
        {late && <p className="offline-bar" role="status">Connection lost. Trying again; what you see may be old.</p>}
        <Suspense fallback={<p className="loading">Loading</p>}><Outlet /></Suspense>
      </main>
    </div>
  );
}

function SignedIn({ me }: { me: Me }) {
  const say = useSay();
  const navigate = useNavigate();
  const audio = useRef<AudioContext | null>(null);
  useEffect(() => {
    // Browsers allow sound only after the first click or key press.
    const unlock = () => { audio.current ??= new AudioContext(); void audio.current.resume(); };
    addEventListener("pointerdown", unlock, { once: true });
    return () => removeEventListener("pointerdown", unlock);
  }, []);
  const onAlert = useCallback((a: Alert) => {
    say(`${a.title}, ${a.source}`, a.severity === "high");
    if (stored("sound") !== "off" && a.severity !== "low" && audio.current) chime(audio.current);
    if (document.hidden && "Notification" in window && Notification.permission === "granted") {
      const n = new Notification(a.title, { body: a.source, tag: a.id, icon: "/icon.svg" });
      n.onclick = () => { focus(); void navigate(`/alerts/${a.id}`); };
    }
  }, [say, navigate]);
  return (
    <Session.Provider value={me}>
      <LiveProvider onAlert={onAlert}><Shell /></LiveProvider>
    </Session.Provider>
  );
}

function Private() {
  const at = useLocation();
  const q = useQuery({
    queryKey: ["me"], staleTime: 60000,
    queryFn: () => api<Me>("/auth/me").catch((e) => {
      if (e instanceof ApiError && e.status === 401) return null;
      throw e;
    }),
  });
  return (
    <Load q={q}>
      {(me) => me ? <SignedIn me={me} /> : <Navigate to="/signin" replace state={{ from: at.pathname }} />}
    </Load>
  );
}

function Missing() {
  const go = useNavigate();
  return <Empty title="This page does not exist"><Button tone="main" onClick={() => go("/")}>Go to Today</Button></Empty>;
}

export function App() {
  return (
    <Routes>
      <Route path="/signin" element={<SignIn />} />
      <Route path="/signup" element={<SignUp />} />
      <Route path="/forgot" element={<Forgot />} />
      <Route path="/set-password" element={<SetPassword />} />
      <Route element={<Private />}>
        <Route index element={<Today />} />
        <Route path="cameras" element={<Cameras />} />
        <Route path="cameras/:id" element={<CameraPage />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="alerts/:id" element={<Alerts />} />
        <Route path="attendance" element={<Attendance />} />
        <Route path="entry" element={<Entry />} />
        <Route path="insights" element={<Insights />} />
        <Route path="setup" element={<Setup />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Missing />} />
      </Route>
    </Routes>
  );
}
