import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  addDays, type AttendanceRow, clock, dayIn, dayLabel, duration, type Mark, type Person, when,
} from "../../../shared/types";
import { api } from "../api";
import { useMe } from "../session";
import { Button, Dialog, Empty, Field, Form, Load, Tabs, useRun } from "../ui";

const STATE = { present: "On time", late: "Late", absent: "Absent" };
const WAY = { in: "Arrived", out: "Left", both: "Seen" };

/** Turns a wall-clock time in the organization's zone into an exact moment. */
function moment(day: string, time: string, tz: string): string {
  const guess = new Date(`${day}T${time}:00Z`);
  const shown = new Date(`${dayIn(tz, guess)}T${clock(guess.toISOString(), tz, true)}Z`);
  return new Date(2 * guess.getTime() - shown.getTime()).toISOString();
}

function DayDetail({ row, onClose }: { row: AttendanceRow; onClose: () => void }) {
  const { tz, can } = useMe();
  const queries = useQueryClient();
  const q = useQuery({
    queryKey: ["marks", row.person_id, row.day],
    queryFn: () => api<Mark[]>(`/attendance/marks?person_id=${row.person_id}&day=${row.day}`),
  });
  const [f, set] = useState({ direction: "in", time: "", note: "" });
  return (
    <Dialog title={`${row.name}, ${dayLabel(row.day)}`} onClose={onClose}>
      <div className="stack big">
        <Load q={q}>
          {(marks) => marks.length ? (
            <ul className="list">
              {marks.map((m) => (
                <li key={m.id}><strong className="num">{clock(m.occurred_at, tz)}</strong>
                  <div className="grow">{WAY[m.direction]}<div className="soft">
                    {m.manual ? `Entered by ${m.source}: ${m.note}` : `${m.source}${m.score ? `, face match ${Math.round(m.score * 100)} of 100` : ""}`}</div></div></li>
              ))}
            </ul>
          ) : <Empty title="No marks on this day" />}
        </Load>
        {can("admin") && (
          <Form submit="Add mark" onSubmit={async () => {
            await api("/attendance/marks", "POST", {
              person_id: row.person_id, direction: f.direction, note: f.note, occurred_at: moment(row.day, f.time, tz) });
            set({ ...f, time: "", note: "" });
            for (const key of ["marks", "attendance", "overview"]) void queries.invalidateQueries({ queryKey: [key] });
          }}>
            <h3>Add a mark by hand</h3>
            <div className="cols">
              <Field label="What"><select value={f.direction} onChange={(e) => set({ ...f, direction: e.target.value })}>
                <option value="in">Arrived</option><option value="out">Left</option></select></Field>
              <Field label="Time"><input type="time" required value={f.time} onChange={(e) => set({ ...f, time: e.target.value })} /></Field>
            </div>
            <Field label="Why"><input required minLength={3} maxLength={255} value={f.note} placeholder="Camera was off"
              onChange={(e) => set({ ...f, note: e.target.value })} /></Field>
          </Form>
        )}
      </div>
    </Dialog>
  );
}

function Register() {
  const { tz, organization } = useMe();
  const today = dayIn(tz);
  const [range, setRange] = useState({ start: today, end: today });
  const [open, setOpen] = useState<AttendanceRow | null>(null);
  const params = `start=${range.start}&end=${range.end}`;
  const q = useQuery({ queryKey: ["attendance", params], queryFn: () => api<{ rows: AttendanceRow[] }>(`/attendance?${params}`) });
  const span = range.start !== range.end;
  return (
    <div className="stack">
      <div className="row">
        <Button small onClick={() => setRange({ start: today, end: today })}>Today</Button>
        <Button small onClick={() => setRange({ start: addDays(today, -6), end: today })}>7 days</Button>
        <Button small onClick={() => setRange({ start: `${today.slice(0, 8)}01`, end: today })}>This month</Button>
        <input type="date" aria-label="From" value={range.start} max={range.end} style={{ width: 160 }}
          onChange={(e) => e.target.value && setRange({ ...range, start: e.target.value })} />
        <input type="date" aria-label="To" value={range.end} min={range.start} max={today} style={{ width: 160 }}
          onChange={(e) => e.target.value && setRange({ ...range, end: e.target.value })} />
        <a className="btn small" href={`/api/attendance.csv?${params}`} style={{ marginLeft: "auto" }}>Download for Excel</a>
      </div>
      <Load q={q}>
        {({ rows }) => rows.length ? (
          <div className="table-wrap"><table>
            <thead><tr>{span && <th>Day</th>}<th>Name</th><th>Code</th><th>Department</th><th>Status</th><th>Arrived</th><th>Left</th><th>On site</th><th /></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={`${r.day}${r.person_id}`}>
                {span && <td>{dayLabel(r.day)}</td>}<td>{r.name}</td><td>{r.code}</td><td>{r.department}</td>
                <td className={`state ${r.status}`}>{STATE[r.status]}{r.late_minutes ? ` ${r.late_minutes} min` : ""}</td>
                <td>{clock(r.first_in, tz)}</td><td>{clock(r.last_out, tz)}</td><td>{duration(r.minutes)}</td>
                <td><Button small tone="quiet" onClick={() => setOpen(r)}>Details</Button></td>
              </tr>
            ))}</tbody></table></div>
        ) : <Empty title="No people yet"><p>Add your staff under People, then set a camera to attendance.</p></Empty>}
      </Load>
      <small>The day starts at {organization.shift_start}, with {organization.grace_minutes} minutes of grace. Change this in Settings.</small>
      {open && <DayDetail row={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function PersonDialog({ person, onClose }: { person: Person | null; onClose: () => void }) {
  const queries = useQueryClient();
  const run = useRun();
  const { tz } = useMe();
  const live = useQuery({ queryKey: ["people"], queryFn: () => api<Person[]>("/people"), refetchInterval: 5000 });
  const p = person && (live.data?.find((x) => x.id === person.id) ?? person);
  const [f, set] = useState({ name: p?.name ?? "", code: p?.code ?? "", department: p?.department ?? "", active: p?.active ?? true });
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const reload = () => queries.invalidateQueries({ queryKey: ["people"] });
  async function upload(files: FileList | null) {
    if (!p || !files?.length) return;
    setBusy(true);
    await run(async () => {
      for (const file of files) {
        const form = new FormData();
        form.append("photo", file);
        await api(`/people/${p.id}/photos?consent=${consent}`, "POST", form);
      }
      await reload();
    }, "Photo sent to the connector");
    setBusy(false);
  }
  return (
    <Dialog title={p ? p.name : "Add a person"} onClose={onClose}>
      <div className="stack big">
        <Form submit={p ? "Save" : "Add person"}
          extra={p && <Button tone="danger" onClick={async () => {
            if (confirm(`Delete ${p.name} with all attendance and face data? This can't be undone.`)
              && await run(() => api(`/people/${p.id}`, "DELETE"), "Person deleted")) { void reload(); onClose(); }
          }}>Delete</Button>}
          onSubmit={async () => { await api(p ? `/people/${p.id}` : "/people", p ? "PUT" : "POST", f); await reload(); onClose(); }}>
          <Field label="Name"><input required maxLength={120} value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
          <div className="cols">
            <Field label="Employee code"><input required maxLength={40} value={f.code} onChange={(e) => set({ ...f, code: e.target.value })} /></Field>
            <Field label="Department"><input maxLength={80} value={f.department} onChange={(e) => set({ ...f, department: e.target.value })} /></Field>
          </div>
          {p && <label className="check"><input type="checkbox" checked={f.active} onChange={(e) => set({ ...f, active: e.target.checked })} />Works here now</label>}
        </Form>
        {p && (
          <section className="stack">
            <h3>Face for attendance</h3>
            <p>{p.faces ? `${p.faces} ${p.faces === 1 ? "photo" : "photos"} learned.` : "No face learned yet."}{p.pending ? ` ${p.pending} waiting for the connector.` : ""}</p>
            {p.failed.slice(-2).map((x) => <p key={x.id} className="error">{x.error}</p>)}
            {p.consent_at ? <small>Consent recorded by {p.consent_by}, {when(p.consent_at, tz)}</small> : (
              <label className="check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                <span>{p.name} agreed to face attendance, knows what it is used for, and can say no and be marked by hand instead.</span></label>
            )}
            <small>Use 2 to 4 clear photos looking at the camera. Photos are deleted once the face is learned; only encrypted numbers stay.</small>
            <div className="row">
              <label className={`btn ${!p.consent_at && !consent ? "off" : ""}`} aria-disabled={!p.consent_at && !consent}
                style={!p.consent_at && !consent ? { opacity: 0.5 } : undefined}>
                {busy ? "Sending" : "Add photos"}
                <input type="file" accept="image/jpeg,image/png" multiple hidden disabled={busy || (!p.consent_at && !consent)}
                  onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} /></label>
              {p.consent_at && <Button tone="danger" onClick={async () => {
                if (confirm(`Delete the face data of ${p.name}? Attendance records stay.`))
                  await run(async () => { await api(`/people/${p.id}/faces`, "DELETE"); await reload(); }, "Face data deleted");
              }}>Delete face data</Button>}
            </div>
          </section>
        )}
      </div>
    </Dialog>
  );
}

function People() {
  const { can } = useMe();
  const q = useQuery({ queryKey: ["people"], queryFn: () => api<Person[]>("/people") });
  const [open, setOpen] = useState<Person | "new" | null>(null);
  return (
    <div className="stack">
      {can("admin") && <div className="row end"><Button tone="main" onClick={() => setOpen("new")}>Add a person</Button></div>}
      <Load q={q}>
        {(people) => people.length ? (
          <div className="table-wrap"><table>
            <thead><tr><th>Name</th><th>Code</th><th>Department</th><th>Face</th><th /></tr></thead>
            <tbody>{people.map((p) => (
              <tr key={p.id}><td>{p.name}{!p.active && <span className="soft"> (left)</span>}</td><td>{p.code}</td><td>{p.department}</td>
                <td>{p.faces ? "Learned" : p.pending ? "Waiting for the connector" : p.failed.length ? "Photo not usable" : "None"}</td>
                <td>{can("admin") && <Button small tone="quiet" onClick={() => setOpen(p)}>Open</Button>}</td></tr>
            ))}</tbody></table></div>
        ) : <Empty title="No people yet"><p>Add your staff here to keep attendance.</p></Empty>}
      </Load>
      {open && <PersonDialog person={open === "new" ? null : open} onClose={() => setOpen(null)} />}
    </div>
  );
}

export default function Attendance() {
  const [tab, setTab] = useState<"days" | "people">("days");
  return (
    <>
      <div className="head"><div><h1>Attendance</h1></div>
        <Tabs label="Section" value={tab} onChange={setTab} options={[["days", "Register"], ["people", "People"]]} /></div>
      {tab === "days" ? <Register /> : <People />}
    </>
  );
}
