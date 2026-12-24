import { type PointerEvent, useEffect, useRef, useState } from "react";
import type { Camera, Catalog, Kind, Param, ParamValue, Point, Rule, Severity } from "../../../shared/types";
import { api } from "../api";
import { useLive } from "../live";
import { Button, Dialog, Field, Form, useRun } from "../ui";
import { still } from "./Cameras";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** The newest live picture as the drawing ground; the last still until it comes. */
function useGround(c: Camera) {
  const { watch } = useLive();
  const [url, setUrl] = useState(still(c));
  useEffect(() => {
    let made = "";
    const stop = watch(c.id, (jpeg) => {
      if (made) return;
      made = URL.createObjectURL(jpeg);
      setUrl(made);
    });
    return () => { stop(); if (made) URL.revokeObjectURL(made); };
  }, [c.id, watch]);
  return url;
}

function Draw({ camera, shape, zone, onChange }: {
  camera: Camera; shape: Kind["shape"]; zone: Point[]; onChange: (z: Point[]) => void;
}) {
  const url = useGround(camera);
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 1600, h: 900 });
  const drag = useRef<number | null>(null);
  const line = shape !== "area";
  const at = (e: PointerEvent): Point => {
    const r = svg.current!.getBoundingClientRect();
    const f = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 10000) / 10000;
    return [f((e.clientX - r.left) / r.width), f((e.clientY - r.top) / r.height)];
  };
  const px = (p: Point) => [p[0] * size.w, p[1] * size.h] as const;
  const down = (e: PointerEvent) => {
    const r = svg.current!.getBoundingClientRect();
    const p = at(e);
    const hit = zone.findIndex((z) => Math.hypot((z[0] - p[0]) * r.width, (z[1] - p[1]) * r.height) < 18);
    svg.current!.setPointerCapture(e.pointerId);
    if (hit >= 0) { drag.current = hit; return; }
    if (zone.length >= (line ? 2 : 24)) return;
    drag.current = zone.length;
    onChange([...zone, p]);
  };
  const move = (e: PointerEvent) => {
    if (drag.current === null) return;
    onChange(zone.map((z, i) => (i === drag.current ? at(e) : z)));
  };
  let arrow = null;
  if (line && zone.length === 2) {
    const [ax, ay] = px(zone[0]);
    const [bx, by] = px(zone[1]);
    const len = Math.hypot(bx - ax, by - ay) || 1;
    const [ux, uy] = [(bx - ax) / len, (by - ay) / len];
    const k = size.w / 1600;
    // "In" is to the right of the way from A to B on the picture, the same side the connector counts.
    const [nx, ny] = shape === "lane" ? [ux, uy] : [-uy, ux];
    const [mx, my] = shape === "lane" ? [bx, by] : [(ax + bx) / 2 + nx * 110 * k, (ay + by) / 2 + ny * 110 * k];
    const s = 34 * k;
    arrow = (
      <g stroke="#f2a900" strokeWidth={7 * k} fill="#f2a900">
        {shape === "line" && <line x1={(ax + bx) / 2} y1={(ay + by) / 2} x2={mx} y2={my} />}
        <polygon points={`${mx + nx * s},${my + ny * s} ${mx - ny * s * 0.7},${my + nx * s * 0.7} ${mx + ny * s * 0.7},${my - nx * s * 0.7}`} />
        {shape === "line" && <text x={mx + nx * s * 1.9} y={my + ny * s * 1.9} fontSize={46 * k} textAnchor="middle"
          dominantBaseline="middle" stroke="#000" strokeWidth={6 * k} paintOrder="stroke">In</text>}
      </g>
    );
  }
  const k = size.w / 1600;
  const points = zone.map((p) => px(p).join(",")).join(" ");
  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="draw">
        {url ? <img src={url} alt={`View of ${camera.name}`}
          onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
          : <div style={{ aspectRatio: "16/9" }} />}
        <svg ref={svg} viewBox={`0 0 ${size.w} ${size.h}`} preserveAspectRatio="none" onPointerDown={down} onPointerMove={move}
          onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
          role="application" aria-label="Drawing area. Click to place points and drag to move them.">
          {line ? zone.length === 2 && <polyline points={points} stroke="#f2a900" strokeWidth={8 * k} fill="none" />
            : <polygon points={points} fill="#f2a90040" stroke="#f2a900" strokeWidth={6 * k} />}
          {arrow}
          {zone.map((p, i) => <circle key={i} cx={px(p)[0]} cy={px(p)[1]} r={13 * k} fill="#fff" stroke="#0f3a30" strokeWidth={5 * k} />)}
        </svg>
      </div>
      <div className="row">
        <small style={{ flex: 1 }}>
          {shape === "lane" ? "Click where the lane begins, then where it leads." : line
            ? "Click two points. The arrow shows which way counts as in."
            : zone.length ? "Click to add corners, drag to move them." : "Click to draw corners. Empty means the whole picture."}
        </small>
        {shape === "line" && zone.length === 2 && <Button small onClick={() => onChange([zone[1], zone[0]])}>Swap direction</Button>}
        <Button small disabled={!zone.length} onClick={() => onChange(zone.slice(0, -1))}>Undo point</Button>
        <Button small disabled={!zone.length} onClick={() => onChange([])}>Clear</Button>
      </div>
    </div>
  );
}

function ParamInput({ p, value, onChange }: { p: Param; value: ParamValue; onChange: (v: ParamValue) => void }) {
  if (p.type === "number")
    return <Field label={p.label} hint={p.unit}><input type="number" required step="any" min={p.min} max={p.max}
      value={String(value)} onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))} /></Field>;
  if (p.type === "choice")
    return <Field label={p.label}><select value={String(value)} onChange={(e) => onChange(e.target.value)}>
      {Object.entries(p.options!).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>;
  if (p.type === "text")
    return <Field label={p.label} hint={p.hint}><input value={String(value)} maxLength={300}
      onChange={(e) => onChange(e.target.value)} /></Field>;
  const list = value as string[];
  return (
    <fieldset style={{ border: 0, padding: 0, margin: 0, gridColumn: "1 / -1" }}>
      <legend style={{ fontWeight: 560, padding: 0, marginBottom: 6 }}>{p.label}</legend>
      <div className="row">
        {Object.entries(p.options!).map(([k, v]) => (
          <label key={k} className="check" style={{ marginRight: 10 }}>
            <input type="checkbox" checked={list.includes(k)}
              onChange={(e) => onChange(e.target.checked ? [...list, k] : list.filter((x) => x !== k))} />{v}</label>
        ))}
      </div>
    </fieldset>
  );
}

function KindPicker({ catalog, onPick }: { catalog: Catalog; onPick: (kind: string) => void }) {
  return (
    <div className="kinds">
      {Object.entries(catalog.groups).map(([g, label]) => (
        <section key={g}>
          <h3>{label}</h3>
          <ul>
            {Object.entries(catalog.kinds).filter(([, k]) => k.group === g).map(([key, k]) => (
              <li key={key}><button type="button" onClick={() => onPick(key)}>
                <b>{k.label} {k.trial && <span className="trial">On trial</span>}</b><small>{k.help}</small>
              </button></li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

const fresh = (kind: string, k: Kind): Omit<Rule, "id" | "camera_id"> => ({
  kind, name: k.label, enabled: true, severity: k.severity, zone: [], schedule: null, cooldown_seconds: 120,
  params: Object.fromEntries(k.params.map((p) => [p.key, p.default])),
});

export function RuleEditor({ camera, catalog, rule, onClose }: {
  camera: Camera; catalog: Catalog; rule: Rule | null; onClose: (changed: boolean) => void;
}) {
  const run = useRun();
  const [r, setR] = useState<Omit<Rule, "id" | "camera_id"> | null>(rule);
  if (!r)
    return <Dialog wide title="What should it watch for?" onClose={() => onClose(false)}>
      <KindPicker catalog={catalog} onPick={(k) => setR(fresh(k, catalog.kinds[k]))} /></Dialog>;
  const kind = catalog.kinds[r.kind];
  const set = (x: Partial<Rule>) => setR({ ...r, ...x });
  const plan = r.schedule;
  return (
    <Dialog wide title={rule ? "Edit rule" : kind.label} onClose={() => onClose(false)}>
      <Form submit="Save rule"
        extra={rule && <Button tone="danger" onClick={async () => {
          if (confirm(`Remove the rule ${rule.name}?`) && await run(() => api(`/rules/${rule.id}`, "DELETE"), "Rule removed")) onClose(true);
        }}>Remove rule</Button>}
        onSubmit={async () => {
          const body = { ...r };
          await (rule ? api(`/rules/${rule.id}`, "PUT", body) : api(`/cameras/${camera.id}/rules`, "POST", body));
          onClose(true);
        }}>
        <p className="soft">{kind.help}</p>
        {kind.trial && <p className="note">On trial: false alarms were tested on real recordings, but how often it
          catches the real thing was not. Check it on your own cameras before you rely on it.</p>}
        {kind.shape !== "none" && <Draw camera={camera} shape={kind.shape} zone={r.zone} onChange={(zone) => set({ zone })} />}
        <div className="cols">
          <Field label="Name"><input required maxLength={120} value={r.name} onChange={(e) => set({ name: e.target.value })} /></Field>
          <Field label="Importance"><select value={r.severity} onChange={(e) => set({ severity: e.target.value as Severity })}>
            <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></Field>
          {kind.params.map((p) => <ParamInput key={p.key} p={p} value={r.params[p.key] ?? p.default}
            onChange={(v) => set({ params: { ...r.params, [p.key]: v } })} />)}
          <Field label="Quiet time after an alert" hint="seconds"><input type="number" required min={5} max={86400}
            value={r.cooldown_seconds} onChange={(e) => set({ cooldown_seconds: Number(e.target.value) })} /></Field>
        </div>
        <label className="check"><input type="checkbox" checked={!!plan} onChange={(e) =>
          set({ schedule: e.target.checked ? { days: [0, 1, 2, 3, 4, 5, 6], start: "22:00", end: "06:00" } : null })} />
          Only at certain hours</label>
        {plan && (
          <div className="stack">
            <div className="days" role="group" aria-label="Days">
              {DAYS.map((d, i) => <button key={d} type="button" aria-pressed={plan.days.includes(i)} onClick={() =>
                set({ schedule: { ...plan, days: plan.days.includes(i) ? plan.days.filter((x) => x !== i) : [...plan.days, i] } })}>{d}</button>)}
            </div>
            <div className="cols">
              <Field label="From"><input type="time" required value={plan.start}
                onChange={(e) => set({ schedule: { ...plan, start: e.target.value } })} /></Field>
              <Field label="To" hint={plan.end < plan.start ? "The next morning" : undefined}><input type="time" required
                value={plan.end} onChange={(e) => set({ schedule: { ...plan, end: e.target.value } })} /></Field>
            </div>
          </div>
        )}
        <label className="check"><input type="checkbox" checked={r.enabled}
          onChange={(e) => set({ enabled: e.target.checked })} />Rule is on</label>
      </Form>
    </Dialog>
  );
}
