import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { type Camera, when } from "../../../shared/types";
import { api } from "../api";
import { LiveView } from "../live";
import { useMe } from "../session";
import { Empty, Load, Tabs } from "../ui";

export const still = (c: Camera) => (c.has_snapshot ? `/api/cameras/${c.id}/snapshot?v=${c.snapshot_key}` : undefined);

export function stateText(c: Camera, tz: string): string {
  if (!c.enabled) return "Turned off";
  if (c.status === "online") return c.status_detail || "Online";
  if (c.status === "waiting") return c.status_detail || "Waiting for the connector";
  return `${c.status_detail || "Offline"}${c.last_frame_at ? ` Last picture: ${when(c.last_frame_at, tz)}.` : ""}`;
}

export function CameraCard({ c, live }: { c: Camera; live?: boolean }) {
  const { tz } = useMe();
  const spaces = Object.values(c.levels ?? {});
  return (
    <Link to={`/cameras/${c.id}`} className="cam">
      {live ? <LiveView camera={c.id} still={still(c)} label={`Live picture of ${c.name}`} /> : (
        <div className="pic">{c.has_snapshot ? <img src={still(c)} alt="" loading="lazy" /> : "No picture yet"}</div>
      )}
      <div className="txt">
        <strong>{c.name}</strong>
        <div className="soft"><span className={`dot ${c.enabled ? c.status : ""}`} />{stateText(c, tz)}</div>
        {spaces.map((s, i) => (
          <div key={i} className="num">{Math.max(0, s.capacity - s.count)} of {s.capacity} parking spaces free</div>
        ))}
      </div>
    </Link>
  );
}

const LIVE_LIMIT = 9; // more at once would strain most office upload lines

export default function Cameras() {
  const { can } = useMe();
  const [view, setView] = useState<"still" | "live">("still");
  const [page, setPage] = useState(0);
  const q = useQuery({ queryKey: ["cameras"], queryFn: () => api<Camera[]>("/cameras") });
  return (
    <>
      <div className="head">
        <div><h1>Cameras</h1><p>Stills refresh every five minutes. Open a camera to see it live and to choose what it watches for.</p></div>
        <Tabs label="View" value={view} onChange={setView} options={[["still", "Stills"], ["live", "Live wall"]]} />
      </div>
      <Load q={q}>
        {(all) => {
          if (!all.length)
            return <Empty title="No cameras yet"><p>Add your recorder first. Its cameras appear here.</p>
              {can("admin") && <Link className="btn main" to="/setup">Open setup</Link>}</Empty>;
          const on = view === "live" ? all.filter((c) => c.enabled) : all;
          const pages = Math.ceil(on.length / LIVE_LIMIT);
          const at = Math.min(page, Math.max(0, pages - 1));
          const shown = view === "live" ? on.slice(at * LIVE_LIMIT, (at + 1) * LIVE_LIMIT) : on;
          return (
            <div className="stack">
              {view === "live" && pages > 1 && (
                <Tabs label="Wall page" value={String(at)} onChange={(v) => setPage(Number(v))}
                  options={Array.from({ length: pages }, (_, i) => [String(i), `Wall ${i + 1}`] as [string, string])} />
              )}
              <div className="wall">{shown.map((c) => <CameraCard key={c.id} c={c} live={view === "live"} />)}</div>
            </div>
          );
        }}
      </Load>
    </>
  );
}
