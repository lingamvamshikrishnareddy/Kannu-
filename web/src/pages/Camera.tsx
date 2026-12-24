import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { type AlertPage, type Camera, type Rule, when } from "../../../shared/types";
import { api } from "../api";
import { LiveView } from "../live";
import { useCatalog, useMe } from "../session";
import { Button, Dialog, Empty, Field, Form, Load, Severe, useRun } from "../ui";
import { stateText, still } from "./Cameras";
import { RuleEditor } from "./RuleEditor";

const ATTENDANCE = {
  off: "Off", in: "People arriving pass this camera", out: "People leaving pass this camera", both: "Both ways, one door",
};
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function hours(r: Rule): string {
  if (!r.schedule) return "Always";
  const { days, start, end } = r.schedule;
  const text = days.length === 7 ? "Every day" : [...days].sort().map((d) => DAYS[d]).join(", ");
  return start === end ? `${text}, all day` : `${text}, ${start} to ${end}`;
}

export default function CameraPage() {
  const { id = "" } = useParams();
  const { can, tz } = useMe();
  const run = useRun();
  const go = useNavigate();
  const queries = useQueryClient();
  const catalog = useCatalog();
  const q = useQuery({ queryKey: ["camera", id], queryFn: () => api<Camera>(`/cameras/${id}`) });
  const alerts = useQuery({
    queryKey: ["alerts", "camera", id], queryFn: () => api<AlertPage>(`/alerts?status=all&camera_id=${id}`),
  });
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const [settings, setSettings] = useState(false);
  const reload = () => {
    void queries.invalidateQueries({ queryKey: ["camera", id] });
    void queries.invalidateQueries({ queryKey: ["cameras"] });
  };
  const patch = (body: Partial<Camera>, done: string) =>
    run(async () => { await api(`/cameras/${id}`, "PATCH", body); reload(); }, done);

  return (
    <Load q={q}>
      {(c) => (
        <>
          <div className="head">
            <div><h1>{c.name}</h1>
              <p><span className={`dot ${c.enabled ? c.status : ""}`} />{stateText(c, tz)}</p></div>
            {can("admin") && <Button onClick={() => setSettings(true)}>Camera settings</Button>}
          </div>
          <div className="split">
            <div className="stack big">
              {c.enabled ? <LiveView key={c.id} camera={c.id} still={still(c)} label={`Live picture of ${c.name}`} />
                : <Empty title="This camera is turned off" />}
              <section className="stack">
                <div className="row"><h2 style={{ flex: 1 }}>What it watches for</h2>
                  {can("admin") && <Button tone="main" onClick={() => setEditing("new")}>Add a rule</Button>}</div>
                <ul className="list">
                  {c.rules.map((r) => (
                    <li key={r.id}>
                      <div className="grow">
                        <strong>{r.name}</strong>{!r.enabled && <span className="soft"> (off)</span>}
                        <div className="soft">{catalog.data?.kinds[r.kind]?.label ?? r.kind}. {hours(r)}</div>
                      </div>
                      <Severe level={r.severity} />
                      {can("admin") && <Button small onClick={() => setEditing(r)}>Edit</Button>}
                    </li>
                  ))}
                </ul>
              </section>
            </div>
            <section className="stack">
              <h2>Latest alerts here</h2>
              <Load q={alerts}>
                {(page) => page.items.length ? (
                  <ul className="list">
                    {page.items.slice(0, 12).map((a) => (
                      <li key={a.id}>
                        <div className="grow"><Link to={`/alerts/${a.id}`}>{a.title}</Link>
                          <div className="soft">{when(a.occurred_at, tz)}</div></div>
                        <Severe level={a.severity} />
                      </li>
                    ))}
                  </ul>
                ) : <Empty title="Nothing yet" />}
              </Load>
            </section>
          </div>
          {editing && catalog.data && (
            <RuleEditor camera={c} catalog={catalog.data} rule={editing === "new" ? null : editing}
              onClose={(changed) => { setEditing(null); if (changed) reload(); }} />
          )}
          {settings && (
            <CameraSettings c={c} onClose={() => setSettings(false)} patch={patch}
              remove={async () => {
                if (!confirm(`Remove ${c.name} and its rules? Past alerts stay.`)) return;
                if (await run(() => api(`/cameras/${id}`, "DELETE"), "Camera removed")) {
                  void queries.invalidateQueries({ queryKey: ["cameras"] });
                  void go("/cameras");
                }
              }} />
          )}
        </>
      )}
    </Load>
  );
}

function CameraSettings({ c, onClose, patch, remove }: {
  c: Camera; onClose: () => void; patch: (b: Partial<Camera>, done: string) => Promise<boolean>; remove: () => void;
}) {
  const [f, set] = useState({ name: c.name, enabled: c.enabled, attendance: c.attendance });
  return (
    <Dialog title="Camera settings" onClose={onClose}>
      <Form submit="Save" extra={<Button tone="danger" onClick={remove}>Remove camera</Button>}
        onSubmit={async () => { if (await patch(f, "Saved")) onClose(); }}>
        <Field label="Name" hint="Name it by what it sees, such as Main door">
          <input required maxLength={120} value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={f.enabled}
          onChange={(e) => set({ ...f, enabled: e.target.checked })} />
          <span>Turned on<br /><small>When off, the connector does not read this camera at all.</small></span></label>
        <Field label="Attendance by face"
          hint="Only people you enrolled, with their consent, are recognized. Use a camera at head height, facing them.">
          <select value={f.attendance} onChange={(e) => set({ ...f, attendance: e.target.value as Camera["attendance"] })}>
            {Object.entries(ATTENDANCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </Field>
      </Form>
    </Dialog>
  );
}
