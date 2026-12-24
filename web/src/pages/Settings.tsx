import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type Channel, type Me, type Member, type Role, type Severity, when } from "../../../shared/types";
import { api } from "../api";
import { useCatalog, useMe } from "../session";
import { Button, Dialog, Empty, Field, Form, Load, Pager, Tabs, useRun, useSay } from "../ui";

const ROLES: Record<Role, string> = {
  owner: "Owner", admin: "Admin: sets up everything", operator: "Operator: handles alerts, attendance and entry checks", viewer: "Viewer: only looks",
};

function Organization() {
  const { organization: o } = useMe();
  const queries = useQueryClient();
  const say = useSay();
  const [f, set] = useState({ name: o.name, timezone: o.timezone, retention_days: o.retention_days, shift_start: o.shift_start, grace_minutes: o.grace_minutes });
  return (
    <div className="panel" style={{ maxWidth: 640 }}>
      <Form submit="Save" onSubmit={async () => { queries.setQueryData(["me"], await api<Me>("/organization", "PUT", f)); say("Saved"); }}>
        <Field label="Business name"><input required maxLength={120} value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
        <Field label="Time zone"><select value={f.timezone} onChange={(e) => set({ ...f, timezone: e.target.value })}>
          {[...new Set([f.timezone, "UTC", ...Intl.supportedValuesOf("timeZone")])].map((z) => <option key={z}>{z}</option>)}</select></Field>
        <div className="cols">
          <Field label="Work starts at"><input type="time" required value={f.shift_start} onChange={(e) => set({ ...f, shift_start: e.target.value })} /></Field>
          <Field label="Late after" hint="minutes of grace"><input type="number" required min={0} max={240} value={f.grace_minutes} onChange={(e) => set({ ...f, grace_minutes: Number(e.target.value) })} /></Field>
          <Field label="Keep alerts and pictures" hint="days, then they are deleted"><input type="number" required min={1} max={365} value={f.retention_days} onChange={(e) => set({ ...f, retention_days: Number(e.target.value) })} /></Field>
        </div>
      </Form>
    </div>
  );
}

function Team() {
  const { user, tz } = useMe();
  const run = useRun();
  const say = useSay();
  const queries = useQueryClient();
  const q = useQuery({ queryKey: ["team"], queryFn: () => api<Member[]>("/team") });
  const [adding, setAdding] = useState(false);
  const [link, setLink] = useState("");
  const [f, set] = useState({ name: "", email: "", role: "operator" });
  const reload = () => queries.invalidateQueries({ queryKey: ["team"] });
  const editable = (m: Member) => m.id !== user.id && m.role !== "owner" && (m.role !== "admin" || user.role === "owner");
  const options = (user.role === "owner" ? ["admin", "operator", "viewer"] : ["operator", "viewer"]) as Role[];
  return (
    <div className="stack">
      <div className="row end"><Button tone="main" onClick={() => setAdding(true)}>Invite someone</Button></div>
      <Load q={q}>{(list) => <ul className="list">{list.map((m) => (
        <li key={m.id}><div className="grow"><strong>{m.name}</strong>{!m.active && <span className="soft"> (turned off)</span>}
          <div className="soft">{m.email}. {m.pending ? "Has not opened the invite yet" : m.last_login_at ? `Last signed in: ${when(m.last_login_at, tz)}` : ""}</div></div>
          {editable(m) ? <>
            <select aria-label={`Role of ${m.name}`} value={m.role} style={{ width: 130 }} onChange={(e) =>
              run(async () => { await api(`/team/${m.id}`, "PATCH", { role: e.target.value }); await reload(); }, "Role changed")}>
              {options.map((r) => <option key={r} value={r}>{ROLES[r].split(":")[0]}</option>)}</select>
            <Button small onClick={() => run(async () => setLink((await api<{ link: string }>(`/team/${m.id}/link`, "POST")).link))}>Password link</Button>
            <Button small onClick={() => run(async () => { await api(`/team/${m.id}`, "PATCH", { active: !m.active }); await reload(); })}>{m.active ? "Turn off" : "Turn on"}</Button>
            <Button small tone="danger" onClick={async () => { if (confirm(`Remove ${m.name}?`)) await run(async () => { await api(`/team/${m.id}`, "DELETE"); await reload(); }, "Removed"); }}>Remove</Button>
          </> : <span className="soft">{ROLES[m.role].split(":")[0]}</span>}</li>
      ))}</ul>}</Load>
      {adding && <Dialog title="Invite someone" onClose={() => setAdding(false)}>
        <Form submit="Make invite link" onSubmit={async () => {
          const r = await api<{ link: string }>("/team", "POST", f);
          setAdding(false); setLink(r.link); set({ name: "", email: "", role: "operator" }); void reload();
        }}>
          <Field label="Name"><input required maxLength={120} value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
          <Field label="Email"><input type="email" required value={f.email} onChange={(e) => set({ ...f, email: e.target.value })} /></Field>
          <Field label="Role"><select value={f.role} onChange={(e) => set({ ...f, role: e.target.value })}>{options.map((r) => <option key={r} value={r}>{ROLES[r]}</option>)}</select></Field>
        </Form></Dialog>}
      {link && <Dialog title="Send them this link" onClose={() => setLink("")}>
        <div className="stack"><p>They choose their own password with it. It works once, within 72 hours, and is shown only now.</p>
          <div className="key long">{link}</div>
          <div className="row end"><Button tone="main" onClick={() => void navigator.clipboard.writeText(link).then(() => say("Link copied"), () => say("Select the link and copy it by hand", true))}>Copy link</Button></div></div></Dialog>}
    </div>
  );
}

const EMPTY = { kind: "email" as Channel["kind"], name: "", target: "", min_severity: "medium" as Severity, kinds: [] as string[], moment: "raised" as Channel["moment"], enabled: true };

function Notifications() {
  const run = useRun();
  const queries = useQueryClient();
  const catalog = useCatalog();
  const q = useQuery({ queryKey: ["channels"], queryFn: () => api<{ channels: Channel[]; email_enabled: boolean }>("/channels") });
  const [open, setOpen] = useState<Channel | "new" | null>(null);
  const [f, set] = useState(EMPTY);
  const [secret, setSecret] = useState("");
  const reload = () => queries.invalidateQueries({ queryKey: ["channels"] });
  const show = (c: Channel | "new") => { setOpen(c); set(c === "new" ? EMPTY : c); };
  return (
    <Load q={q}>
      {(d) => (
        <div className="stack">
          <div className="row"><p className="soft" style={{ flex: 1 }}>Send alerts by email, or to another system: a WhatsApp or SMS service, a siren, a door controller or a guard company.</p>
            <Button tone="main" onClick={() => show("new")}>Add</Button></div>
          {!d.email_enabled && <p className="note">Email is not set up on this server yet. Whoever runs it needs to fill in the SMTP settings.</p>}
          {d.channels.length ? <ul className="list">{d.channels.map((c) => (
            <li key={c.id}><div className="grow"><strong>{c.name}</strong>{!c.enabled && <span className="soft"> (off)</span>}
              <div className="soft" style={{ overflowWrap: "anywhere" }}>{c.target}. {c.moment === "confirmed" ? "After a person confirms" : "Right away"}
                {c.kinds.length ? `, ${c.kinds.map((k) => catalog.data?.kinds[k]?.label ?? k).join(", ")}` : ", every kind"}, from {c.min_severity}</div>
              {c.last?.error && <div className="state absent">Last try failed: {c.last.error}</div>}</div>
              <Button small onClick={() => run(() => api(`/channels/${c.id}/test`, "POST"), "Test sent")}>Send test</Button>
              <Button small onClick={() => show(c)}>Edit</Button></li>
          ))}</ul> : <Empty title="Nobody is notified yet"><p>Alerts show here and in the phone app. Add an email or a webhook to reach others.</p></Empty>}
          {open && <Dialog title={open === "new" ? "Add notifications" : "Edit notifications"} onClose={() => setOpen(null)}>
            <Form submit="Save" extra={open !== "new" && <Button tone="danger" onClick={async () => {
              if (confirm(`Remove ${open.name}?`) && await run(() => api(`/channels/${open.id}`, "DELETE"), "Removed")) { setOpen(null); void reload(); }
            }}>Remove</Button>} onSubmit={async () => {
              const { kind, name, target, min_severity, kinds, moment, enabled } = f;
              const body = { kind, name, target, min_severity, kinds, moment, enabled };
              const r = await api<{ secret?: string }>(open === "new" ? "/channels" : `/channels/${open.id}`, open === "new" ? "POST" : "PUT", body);
              setOpen(null); void reload(); if (r.secret) setSecret(r.secret);
            }}>
              {open === "new" && <Field label="Send by"><select value={f.kind} onChange={(e) => set({ ...f, kind: e.target.value as Channel["kind"] })}>
                <option value="email">Email</option><option value="webhook">Webhook, to another system</option></select></Field>}
              <Field label="Name"><input required maxLength={120} value={f.name} placeholder={f.kind === "email" ? "Shop manager" : "Side door"} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
              <Field label={f.kind === "email" ? "Email" : "Web address"}><input type={f.kind === "email" ? "email" : "url"} required value={f.target}
                placeholder={f.kind === "webhook" ? "https://" : ""} onChange={(e) => set({ ...f, target: e.target.value })} /></Field>
              <Field label="When"><select value={f.moment} onChange={(e) => set({ ...f, moment: e.target.value as Channel["moment"] })}>
                <option value="raised">Right away</option><option value="confirmed">Only after a person confirms the alert</option></select></Field>
              {f.kind === "webhook" && <p className="note">For doors and sirens, choose "after a person confirms". A camera can be wrong, and
                doors people need to get out in a fire must never lock.</p>}
              <Field label="From importance"><select value={f.min_severity} onChange={(e) => set({ ...f, min_severity: e.target.value as Severity })}>
                <option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></Field>
              <Field label="Kinds of alert" hint="None picked means every kind. Hold Ctrl or Cmd to pick several."><select multiple size={7} value={f.kinds}
                onChange={(e) => set({ ...f, kinds: [...e.target.selectedOptions].map((o) => o.value) })}>
                {Object.entries(catalog.data?.kinds ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select></Field>
              <label className="check"><input type="checkbox" checked={f.enabled} onChange={(e) => set({ ...f, enabled: e.target.checked })} />On</label>
            </Form></Dialog>}
          {secret && <Dialog title="Signing secret" onClose={() => setSecret("")}><div className="stack">
            <p>The other system can use this to check that messages really come from Pehrio. It is shown only now.</p><div className="key long">{secret}</div></div></Dialog>}
        </div>
      )}
    </Load>
  );
}

function Audit() {
  const { tz } = useMe();
  const [page, setPage] = useState(1);
  const q = useQuery({ queryKey: ["audit", page], queryFn: () =>
    api<{ pages: number; items: { id: string; at: string; actor: string; action: string; target: string; ip: string }[] }>(`/audit?page=${page}`) });
  return <Load q={q}>{(d) => <><div className="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>What</th><th>From</th></tr></thead>
    <tbody>{d.items.map((a) => <tr key={a.id}><td>{when(a.at, tz)}</td><td>{a.actor}</td><td className="wrap">{a.action} {a.target}</td><td>{a.ip}</td></tr>)}</tbody></table></div>
    <Pager page={page} pages={d.pages} onPage={setPage} /></>}</Load>;
}

function Password() {
  const say = useSay();
  const [f, set] = useState({ current: "", password: "" });
  return <div className="panel" style={{ maxWidth: 440 }}><Form submit="Change password" onSubmit={async () => {
    await api("/auth/change-password", "POST", f); set({ current: "", password: "" }); say("Password changed. Other devices were signed out.");
  }}>
    <Field label="Current password"><input type="password" required autoComplete="current-password" value={f.current} onChange={(e) => set({ ...f, current: e.target.value })} /></Field>
    <Field label="New password" hint="At least 10 characters"><input type="password" required minLength={10} autoComplete="new-password" value={f.password} onChange={(e) => set({ ...f, password: e.target.value })} /></Field>
  </Form></div>;
}

type Tab = "org" | "team" | "notify" | "audit" | "me";
export default function Settings() {
  const { can } = useMe();
  const admin = can("admin");
  const [tab, setTab] = useState<Tab>(admin ? "org" : "me");
  const tabs: [Tab, string][] = [...(admin ? [["org", "Business"], ["team", "Team"], ["notify", "Notifications"], ["audit", "Activity log"]] as [Tab, string][] : []), ["me", "Password"]];
  async function leave() { await api("/auth/signout", "POST").catch(() => {}); location.assign("/signin"); }
  return (
    <>
      <div className="head"><div><h1>{admin ? "Settings" : "Account"}</h1></div><Button onClick={leave}>Sign out</Button></div>
      <div className="stack"><Tabs label="Section" value={tab} onChange={setTab} options={tabs} />
        {tab === "org" && <Organization />}{tab === "team" && <Team />}{tab === "notify" && <Notifications />}{tab === "audit" && <Audit />}{tab === "me" && <Password />}</div>
    </>
  );
}
