import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { type Alert, type AlertPage, type AlertStatus, type Camera, when } from "../../../shared/types";
import { api } from "../api";
import { useCatalog, useMe } from "../session";
import { Button, Dialog, Empty, Field, Load, Pager, Severe, Tabs, useRun } from "../ui";

const DONE: Record<AlertStatus, string> = { new: "Moved back to new", confirmed: "Confirmed", dismissed: "Marked as false alarm" };

function Detail({ id, onClose, onMark }: { id: string; onClose: () => void; onMark: (a: Alert, s: AlertStatus) => Promise<unknown> }) {
  const { tz, can } = useMe();
  const run = useRun();
  const queries = useQueryClient();
  const q = useQuery({ queryKey: ["alert", id], queryFn: () => api<Alert>(`/alerts/${id}`) });
  const [note, setNote] = useState<string | null>(null);
  return (
    <Dialog wide title={q.data?.title ?? "Alert"} onClose={onClose}>
      <Load q={q}>
        {(a) => (
          <div className="stack">
            {a.has_snapshot && <a href={`/api/alerts/${a.id}/snapshot`} target="_blank" rel="noreferrer">
              <img src={`/api/alerts/${a.id}/snapshot`} alt={`Picture from ${a.source} at the time of the alert`}
                style={{ width: "100%", maxHeight: "60vh", objectFit: "contain", background: "#0b1512" }} /></a>}
            <div className="row"><Severe level={a.severity} />
              <span>{a.camera_id ? <Link to={`/cameras/${a.camera_id}`}>{a.source}</Link> : a.source}, {when(a.occurred_at, tz)}</span></div>
            {a.detail && <p>{a.detail}</p>}
            {a.handled_at && <p className="soft">{a.status === "confirmed" ? "Confirmed" : "Marked as false alarm"} by {a.handled_by}, {when(a.handled_at, tz)}</p>}
            {can("operator") ? (
              <>
                <Field label="Note"><textarea maxLength={2000} value={note ?? a.note} onChange={(e) => setNote(e.target.value)} /></Field>
                <div className="row end">
                  {note !== null && note !== a.note && <Button onClick={() => run(async () => {
                    await api(`/alerts/${id}`, "PATCH", { note });
                    await queries.invalidateQueries({ queryKey: ["alert", id] });
                    setNote(null);
                  }, "Note saved")}>Save note</Button>}
                  {a.status !== "new" && <Button onClick={() => onMark(a, "new")}>Move back to new</Button>}
                  {a.status !== "dismissed" && <Button onClick={() => onMark(a, "dismissed")}>False alarm</Button>}
                  {a.status !== "confirmed" && <Button tone="main" onClick={() => onMark(a, "confirmed")}>Confirm it is real</Button>}
                </div>
                {a.status !== "confirmed" && <small>Confirming also starts any action set to wait for a person, such as a door or siren.</small>}
              </>
            ) : a.note && <p>{a.note}</p>}
          </div>
        )}
      </Load>
    </Dialog>
  );
}

export default function Alerts() {
  const { id } = useParams();
  const go = useNavigate();
  const { tz, can } = useMe();
  const run = useRun();
  const queries = useQueryClient();
  const catalog = useCatalog();
  const [params, setParams] = useSearchParams();
  const status = (params.get("status") ?? "new") as AlertStatus | "all";
  const kind = params.get("kind") ?? "";
  const camera = params.get("camera") ?? "";
  const day = params.get("day") ?? "";
  const page = Number(params.get("page") ?? 1);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [sound, setSound] = useState(() => { try { return localStorage.getItem("sound") !== "off"; } catch { return true; } });
  const set = (key: string, value: string) => setParams((p) => {
    value ? p.set(key, value) : p.delete(key);
    if (key !== "page") p.delete("page");
    return p;
  }, { replace: true });
  const query = new URLSearchParams({ status, page: String(page), ...(kind && { kind }), ...(camera && { camera_id: camera }), ...(day && { day }) });
  const q = useQuery({ queryKey: ["alerts", query.toString()], queryFn: () => api<AlertPage>(`/alerts?${query}`), placeholderData: (x) => x });
  const cameras = useQuery({ queryKey: ["cameras"], queryFn: () => api<Camera[]>("/cameras") });
  useEffect(() => setPicked(new Set()), [status, kind, camera, day, page]);
  const back = `/alerts${params.size ? `?${params}` : ""}`;

  async function mark(ids: string[], to: AlertStatus) {
    const ok = await run(async () => {
      await (ids.length === 1 ? api(`/alerts/${ids[0]}`, "PATCH", { status: to }) : api("/alerts/bulk", "POST", { ids, status: to }));
      for (const key of ["alerts", "alert", "overview"]) void queries.invalidateQueries({ queryKey: [key] });
    }, DONE[to]);
    if (ok) setPicked(new Set());
    return ok;
  }
  async function toggleSound() {
    const next = !sound;
    try { localStorage.setItem("sound", next ? "on" : "off"); } catch { /* lasts until reload */ }
    setSound(next);
    if (next && "Notification" in window && Notification.permission === "default") await Notification.requestPermission();
  }
  const counts = q.data?.counts;
  return (
    <>
      <div className="head">
        <div><h1>Alerts</h1></div>
        <Button onClick={toggleSound} aria-pressed={sound}>{sound ? "Sound is on" : "Sound is off"}</Button>
      </div>
      <div className="stack">
        <Tabs label="Status" value={status} onChange={(v) => set("status", v === "new" ? "" : v)} options={[
          ["new", `New${counts ? ` (${counts.new})` : ""}`], ["confirmed", "Confirmed"], ["dismissed", "False alarms"], ["all", "All"]]} />
        <div className="cols">
          <select aria-label="Kind" value={kind} onChange={(e) => set("kind", e.target.value)}>
            <option value="">Every kind</option>
            {Object.entries(catalog.data?.kinds ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            <option value="connector">Connector offline</option></select>
          <select aria-label="Camera" value={camera} onChange={(e) => set("camera", e.target.value)}>
            <option value="">Every camera</option>{cameras.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          <input type="date" aria-label="Day" value={day} onChange={(e) => set("day", e.target.value)} />
        </div>
        {picked.size > 0 && (
          <div className="row panel" style={{ padding: "8px 14px" }}>
            <span style={{ flex: 1 }}>{picked.size} selected</span>
            <Button small onClick={() => mark([...picked], "dismissed")}>False alarms</Button>
            <Button small tone="main" onClick={() => mark([...picked], "confirmed")}>Confirm</Button>
          </div>
        )}
        <Load q={q}>
          {(data) => data.items.length ? (
            <div className="table-wrap" style={{ overflow: "hidden" }}>
              {data.items.map((a) => (
                <article key={a.id} className="alert-row">
                  {can("operator") ? <input type="checkbox" aria-label={`Select ${a.title}`} checked={picked.has(a.id)}
                    onChange={() => setPicked((s) => { const n = new Set(s); n.has(a.id) ? n.delete(a.id) : n.add(a.id); return n; })} /> : <span />}
                  <Link className="thumb" to={`/alerts/${a.id}?${params}`} tabIndex={-1} aria-hidden>
                    {a.has_snapshot && <img src={`/api/alerts/${a.id}/snapshot`} alt="" loading="lazy" />}</Link>
                  <div>
                    <Link className="title" to={`/alerts/${a.id}?${params}`}>{a.title}</Link> <Severe level={a.severity} />
                    <div className="soft">{a.source}, {when(a.occurred_at, tz)}{a.note && `. Note: ${a.note.slice(0, 80)}`}</div>
                  </div>
                  {can("operator") && a.status === "new" ? (
                    <div className="row acts"><Button small onClick={() => mark([a.id], "dismissed")}>False alarm</Button>
                      <Button small onClick={() => mark([a.id], "confirmed")}>Confirm</Button></div>
                  ) : <span className="soft acts">{a.status === "confirmed" ? "Confirmed" : a.status === "dismissed" ? "False alarm" : ""}</span>}
                </article>
              ))}
            </div>
          ) : <Empty title={status === "new" ? "No new alerts" : "Nothing found"}>
            <p>{status === "new" ? "New alerts appear here within seconds." : "Try another day, camera or kind."}</p></Empty>}
        </Load>
        {q.data && <Pager page={q.data.page} pages={q.data.pages} onPage={(n) => set("page", String(n))} />}
      </div>
      {id && <Detail key={id} id={id} onClose={() => go(back)} onMark={async (a, s) => { if (await mark([a.id], s) && s !== "new") void go(back); }} />}
    </>
  );
}
