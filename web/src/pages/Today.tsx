import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { clock, dayLabel, type Camera, type Overview } from "../../../shared/types";
import { api } from "../api";
import { useMe } from "../session";
import { Empty, Load } from "../ui";
import { CameraCard } from "./Cameras";

function headline(o: Overview): string {
  if (!o.cameras.total) return "Connect your first camera";
  const high = o.alerts.filter((a) => a.status === "new" && a.severity === "high").length;
  if (high) return high === 1 ? "1 urgent alert needs a look" : `${high} urgent alerts need a look`;
  if (o.cameras.offline) return o.cameras.offline === 1 ? "1 camera is offline" : `${o.cameras.offline} cameras are offline`;
  if (o.open_alerts) return o.open_alerts === 1 ? "1 alert to look at" : `${o.open_alerts} alerts to look at`;
  return "All quiet";
}

function DayStrip({ o }: { o: Overview }) {
  const { tz } = useMe();
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(t);
  }, []);
  const start = Date.parse(o.day_start);
  const span = Date.parse(o.day_end) - start;
  const lanes = new Map<string, Overview["alerts"]>();
  for (const a of o.alerts) lanes.set(a.source, [...(lanes.get(a.source) ?? []), a]);
  if (!lanes.size) return <p className="soft">No alerts today so far.</p>;
  return (
    <div className="strip">
      <div className="strip-grid">
        {[...lanes].map(([name, alerts]) => (
          <div key={name} style={{ display: "contents" }}>
            <div className="strip-name" title={name}>{name}</div>
            <div className="strip-lane">
              <div className="future" style={{ width: `${Math.max(0, 100 - ((now - start) / span) * 100)}%` }} />
              {alerts.map((a) => {
                const text = `${clock(a.occurred_at, tz)} ${a.title}`;
                return <Link key={a.id} to={`/alerts/${a.id}`} title={text} aria-label={text}
                  className={`${a.severity} ${a.status === "new" ? "" : "done"}`}
                  style={{ left: `${((Date.parse(a.occurred_at) - start) / span) * 100}%` }} />;
              })}
            </div>
          </div>
        ))}
        <span />
        <div className="strip-hours num">{["00", "06", "12", "18", "24"].map((h) => <span key={h}>{h}:00</span>)}</div>
      </div>
    </div>
  );
}

export function Today() {
  const { can } = useMe();
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/overview"), refetchInterval: 60000 });
  const cameras = useQuery({ queryKey: ["cameras"], queryFn: () => api<Camera[]>("/cameras") });
  return (
    <Load q={overview}>
      {(o) => (
        <div className="stack big">
          <div className="head" style={{ marginBottom: 0 }}>
            <div><h1>{headline(o)}</h1><p>{dayLabel(o.day, true)}</p></div>
            {o.cameras.total > 0 && (
              <div className="figures num">
                <div><b>{o.cameras.online}/{o.cameras.total}</b><span>cameras online</span></div>
                {o.attendance.expected > 0 &&
                  <div><b>{o.attendance.present}/{o.attendance.expected}</b><span>staff in, {o.attendance.late} late</span></div>}
                {o.footfall.entered + o.footfall.exited > 0 &&
                  <div><b>{o.footfall.entered}</b><span>people came in</span></div>}
              </div>
            )}
          </div>
          {o.cameras.total === 0 ? (
            <Empty title="No cameras yet">
              <p>Install the connector on a computer at your site, add your recorder, and your cameras appear here.</p>
              {can("admin") && <Link className="btn main" to="/setup">Start setup</Link>}
            </Empty>
          ) : (
            <>
              <section className="stack"><h2>The day so far</h2><DayStrip o={o} /></section>
              <section className="stack">
                <h2>Cameras</h2>
                <Load q={cameras}>{(list) =>
                  <div className="wall">{list.filter((c) => c.enabled).map((c) => <CameraCard key={c.id} c={c} />)}</div>}
                </Load>
              </section>
            </>
          )}
        </div>
      )}
    </Load>
  );
}
