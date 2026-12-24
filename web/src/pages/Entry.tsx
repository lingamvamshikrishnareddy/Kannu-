import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { addDays, dayIn, type EntryCheck, type EntryPage, when } from "../../../shared/types";
import { api } from "../api";
import { useMe } from "../session";
import { Button, Dialog, Empty, Field, Form, Load, Pager, useRun } from "../ui";

const WHY = { random: "Random draw", alarm: "Detector alarm", request: "Guard's request" };
const ADVICE: Record<string, string> = {
  drugs: "Don't open, taste or test it. Put it aside, keep other people away and call the police.",
  weapon: "Keep your distance, don't try to take it by force, and call the police.",
};

function CheckDialog({ check, results, onClose }: { check: EntryCheck; results: Record<string, string>; onClose: () => void }) {
  const [f, set] = useState({ result: "cleared", subject: "", note: "" });
  const [photo, setPhoto] = useState<File | null>(null);
  const found = f.result !== "cleared";
  return (
    <Dialog title="Record the check" onClose={onClose}>
      <Form submit="Save result" onSubmit={async () => {
        if (photo && found) {
          const form = new FormData();
          form.append("photo", photo);
          await api(`/entry-checks/${check.id}/photo`, "POST", form);
        }
        await api(`/entry-checks/${check.id}/decide`, "POST", f);
        onClose();
      }}>
        <p>Ask politely, check the bag or pockets the way your rules allow, then record what you found. {WHY[check.reason]}.</p>
        <Field label="Result"><select value={f.result} onChange={(e) => set({ ...f, result: e.target.value })}>
          {Object.entries(results).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        {ADVICE[f.result] && <p className="note">{ADVICE[f.result]}</p>}
        {found && <>
          <Field label="What was found"><textarea required minLength={3} maxLength={2000} value={f.note}
            onChange={(e) => set({ ...f, note: e.target.value })} /></Field>
          <Field label="Person's name" hint="Leave empty if you don't need it">
            <input maxLength={120} value={f.subject} onChange={(e) => set({ ...f, subject: e.target.value })} /></Field>
          <Field label="Photo of the item"><input type="file" accept="image/jpeg,image/png" capture="environment"
            onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} /></Field>
        </>}
        <small>{found ? "The result can't be changed after saving." : "Nothing about a cleared person is kept."}</small>
      </Form>
    </Dialog>
  );
}

export default function Entry() {
  const { tz } = useMe();
  const run = useRun();
  const queries = useQueryClient();
  const today = dayIn(tz);
  const [gate, setGate] = useState(() => { try { return localStorage.getItem("gate") ?? ""; } catch { return ""; } });
  const [oneIn, setOneIn] = useState(10);
  const [days, setDays] = useState(1);
  const [page, setPage] = useState(1);
  const [last, setLast] = useState<"idle" | "pass" | "pick">("idle");
  const [open, setOpen] = useState<EntryCheck | null>(null);
  const range = `start=${addDays(today, 1 - days)}&end=${today}`;
  const q = useQuery({ queryKey: ["entry", range, page], queryFn: () => api<EntryPage>(`/entry-checks?${range}&page=${page}`) });
  const reload = () => queries.invalidateQueries({ queryKey: ["entry"] });
  const draw = () => run(async () => {
    try { localStorage.setItem("gate", gate); } catch { /* fine without */ }
    const r = await api<{ picked: boolean; check: EntryCheck | null }>("/entry-checks/draw", "POST", { gate, one_in: oneIn });
    setLast(r.picked ? "pick" : "pass");
    if (r.check) setOpen(r.check);
    void reload();
  });
  const start = (reason: "alarm" | "request") => run(async () => {
    setOpen(await api<EntryCheck>("/entry-checks", "POST", { gate, reason }));
    void reload();
  });
  return (
    <>
      <div className="head"><div><h1>Entry checks</h1>
        <p>For gutka, tobacco, drugs and weapons at the door, the way airports do it. The app picks people at random, so
          nobody is singled out. A trained person checks and records the result.</p></div></div>
      <div className="split">
        <section className="stack">
          <div className={`pick ${last === "pick" ? "yes" : ""}`} role="status" aria-live="assertive">
            <b>{last === "pick" ? "Please check this person" : last === "pass" ? "May go in" : "Ready"}</b>
            {last === "idle" ? "Press Next person each time someone arrives." : last === "pass" ? "Not picked." : "Picked by the random draw."}
          </div>
          <Button tone="main" onClick={draw} style={{ justifyContent: "center", minHeight: 60, fontSize: "1.2rem" }}>Next person</Button>
          <div className="cols">
            <Button onClick={() => start("alarm")}>Detector went off</Button>
            <Button onClick={() => start("request")}>Other reason to check</Button>
          </div>
          <div className="cols">
            <Field label="Gate"><input maxLength={80} value={gate} placeholder="Main gate" onChange={(e) => setGate(e.target.value)} /></Field>
            <Field label="Check one in" hint="people on average"><input type="number" min={1} max={1000} value={oneIn}
              onChange={(e) => setOneIn(Math.max(1, Number(e.target.value) || 1))} /></Field>
          </div>
        </section>
        <section className="stack">
          <div className="row"><h2 style={{ flex: 1 }}>Results</h2>
            <select aria-label="Period" value={days} style={{ width: 150 }} onChange={(e) => { setDays(Number(e.target.value)); setPage(1); }}>
              <option value={1}>Today</option><option value={7}>7 days</option><option value={30}>30 days</option></select>
            <a className="btn small" href={`/api/entry-checks/export.csv?${range}`}>Download</a></div>
          <Load q={q}>
            {(d) => (
              <>
                <p className="soft num">{d.people} people, {d.people - (d.counts.passed ?? 0)} checked</p>
                {d.items.length ? <ul className="list">
                  {d.items.map((e) => (
                    <li key={e.id}><div className="grow"><strong>{e.result === "open" ? "Not finished" : d.results[e.result] ?? e.result}</strong>
                      <div className="soft">{when(e.created_at, tz)}{e.gate && `, ${e.gate}`}, {e.guard}{e.subject && `. ${e.subject}`}{e.note && `. ${e.note}`}</div></div>
                      {e.has_photo && <a href={`/api/entry-checks/${e.id}/photo`} target="_blank" rel="noreferrer">Photo</a>}
                      {e.result === "open" && <Button small onClick={() => setOpen(e)}>Finish</Button>}</li>
                  ))}</ul> : <Empty title="No checks yet" />}
                <Pager page={d.page} pages={d.pages} onPage={setPage} />
              </>
            )}
          </Load>
        </section>
      </div>
      {open && q.data && <CheckDialog check={open} results={q.data.results} onClose={() => { setOpen(null); setLast("idle"); void reload(); }} />}
    </>
  );
}
