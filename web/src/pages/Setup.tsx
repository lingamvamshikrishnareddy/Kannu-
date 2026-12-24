import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type Agent, type Recorder, when } from "../../../shared/types";
import { api } from "../api";
import { useCatalog, useMe } from "../session";
import { Button, Dialog, Empty, Field, Form, Load, useRun, useSay } from "../ui";

function Pairing({ name, pairKey, onClose }: { name: string; pairKey: string; onClose: () => void }) {
  const say = useSay();
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => api<Agent[]>("/agents"), refetchInterval: 4000 });
  const online = agents.data?.some((a) => a.name === name && a.online);
  return (
    <Dialog wide title={`Install ${name}`} onClose={onClose}>
      <ol className="steps">
        <li><div className="stack"><h3>Download the connector on a computer at the site</h3>
          <p>It must be on the same network as the recorder and stay on day and night. Windows 10 or 11, or Linux.</p>
          <div><a className="btn main" href="/api/agent-package" download>Download connector</a></div></div></li>
        <li><div className="stack"><h3>Unpack it and start the installer</h3>
          <p>On Windows, right-click the file, choose Extract all, then double-click <b>install.cmd</b>. On Linux, run <code>sudo ./install.sh</code>.</p></div></li>
        <li><div className="stack"><h3>Enter this address and key when it asks</h3>
          <div className="key long">{location.origin}</div>
          <div className="key">{pairKey}</div>
          <div className="row"><Button small onClick={() => { void navigator.clipboard.writeText(pairKey).then(() => say("Key copied"), () => say("Select the key and copy it by hand", true)); }}>Copy key</Button>
            <small>Works once, within 24 hours. Shown only now.</small></div></div></li>
        <li><div><h3>{online ? "Connected" : "Waiting for it to connect"}</h3>
          <p>{online ? "Now add your recorder." : "This changes by itself, usually within a minute after the installer ends."}</p>
          {online && <Button tone="main" onClick={onClose}>Continue</Button>}</div></li>
      </ol>
    </Dialog>
  );
}

interface Probe { ok: boolean; error: string; image?: string; width?: number; height?: number }

function AddRecorder({ agents, onClose }: { agents: Agent[]; onClose: () => void }) {
  const catalog = useCatalog();
  const run = useRun();
  const queries = useQueryClient();
  const [f, set] = useState({ agent_id: agents[0].id, name: "Main recorder", brand: "hikvision", host: "", port: 554, username: "admin", password: "" });
  const [count, setCount] = useState(4);
  const [names, setNames] = useState<Record<number, string>>({});
  const [urls, setUrls] = useState<Record<number, string>>({});
  const [found, setFound] = useState<{ host: string; name: string; model: string }[] | null>(null);
  const [probe, setProbe] = useState<Probe | null>(null);
  const [busy, setBusy] = useState("");
  const custom = f.brand === "custom";
  const up = (x: Partial<typeof f>) => { set({ ...f, ...x }); setProbe(null); };
  const during = async (what: string, fn: () => Promise<void>) => { setBusy(what); await run(fn); setBusy(""); };
  return (
    <Dialog wide title="Add a recorder" onClose={onClose}>
      <Form submit="Add recorder" onSubmit={async () => {
        await api("/recorders", "POST", { ...f, cameras: Array.from({ length: count }, (_, i) => ({
          channel: i + 1, name: names[i] ?? "", stream_url: custom ? urls[i] ?? "" : "" })) });
        for (const k of ["recorders", "cameras", "overview"]) void queries.invalidateQueries({ queryKey: [k] });
        onClose();
      }}>
        <div className="cols">
          <Field label="Connector"><select value={f.agent_id} onChange={(e) => up({ agent_id: e.target.value })}>
            {agents.map((a) => <option key={a.id} value={a.id}>{a.name}{a.online ? "" : " (offline)"}</option>)}</select></Field>
          <Field label="Name"><input required maxLength={120} value={f.name} onChange={(e) => up({ name: e.target.value })} /></Field>
          <Field label="Brand"><select value={f.brand} onChange={(e) => up({ brand: e.target.value })}>
            {Object.entries(catalog.data?.brands ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        </div>
        {!custom && (
          <>
            <div className="cols">
              <Field label="Address on the site network"><input required value={f.host} placeholder="192.168.1.64" onChange={(e) => up({ host: e.target.value })} /></Field>
              <Field label="RTSP port"><input type="number" required min={1} max={65535} value={f.port} onChange={(e) => up({ port: Number(e.target.value) })} /></Field>
            </div>
            <div className="row"><Button small busy={busy === "find"} onClick={() => during("find", async () =>
              setFound((await api<{ devices: typeof found }>(`/agents/${f.agent_id}/discover`, "POST")).devices))}>
              {busy === "find" ? "Searching" : "Find recorders on the network"}</Button>
              {found && !found.length && <small>None answered. Look up the address in the recorder's network menu.</small>}</div>
            {!!found?.length && <ul className="list">{found.map((d) => <li key={d.host}><div className="grow"><strong className="num">{d.host}</strong>
              <div className="soft">{[d.name, d.model].filter(Boolean).join(", ")}</div></div><Button small onClick={() => up({ host: d.host })}>Use this</Button></li>)}</ul>}
          </>
        )}
        <div className="cols">
          <Field label="User name" hint="Best is a user that may only view"><input value={f.username} autoComplete="off" onChange={(e) => up({ username: e.target.value })} /></Field>
          <Field label="Password" hint="Stored encrypted, sent only to your connector"><input type="password" autoComplete="new-password" value={f.password} onChange={(e) => up({ password: e.target.value })} /></Field>
          <Field label="Number of cameras"><input type="number" required min={1} max={64} value={count}
            onChange={(e) => setCount(Math.min(64, Math.max(1, Number(e.target.value) || 1)))} /></Field>
        </div>
        <div className="cols" style={custom ? { gridTemplateColumns: "1fr" } : undefined}>
          {Array.from({ length: count }, (_, i) => (
            <div key={i} className="cols"><Field label={`Camera ${i + 1}`}><input maxLength={120} value={names[i] ?? ""} placeholder={["Main door", "Counter", "Kitchen", "Store room"][i] ?? ""}
              onChange={(e) => setNames({ ...names, [i]: e.target.value })} /></Field>
              {custom && <Field label="Stream address"><input required value={urls[i] ?? ""} placeholder="rtsp://192.168.1.70/stream1"
                onChange={(e) => setUrls({ ...urls, [i]: e.target.value })} /></Field>}</div>
          ))}
        </div>
        <div className="row"><Button busy={busy === "test"} disabled={custom ? !urls[0] : !f.host} onClick={() => during("test", async () => {
          setProbe(await api<Probe>("/recorders/probe", "POST", { agent_id: f.agent_id, brand: f.brand, host: f.host, port: f.port,
            username: f.username, password: f.password, channel: 1, stream_url: custom ? urls[0] : "" })); })}>
          {busy === "test" ? "Testing" : "Test camera 1"}</Button></div>
        {probe && (probe.ok ? <div className="stack"><p>It works: {probe.width} by {probe.height} pixels.</p>
          <img src={`data:image/jpeg;base64,${probe.image}`} alt="Test picture from camera 1" style={{ maxWidth: 420, width: "100%" }} /></div>
          : <p className="error" role="alert">{probe.error}</p>)}
      </Form>
    </Dialog>
  );
}

function EditRecorder({ r, onClose }: { r: Recorder; onClose: () => void }) {
  const queries = useQueryClient();
  const run = useRun();
  const [f, set] = useState({ name: r.name, host: r.host, port: r.port, username: r.username, password: "" });
  const [cam, setCam] = useState({ name: "", channel: Math.max(0, ...r.cameras.map((c) => c.channel)) + 1, stream_url: "" });
  const reload = () => { for (const k of ["recorders", "cameras", "overview"]) void queries.invalidateQueries({ queryKey: [k] }); };
  return (
    <Dialog title={r.name} onClose={onClose}>
      <div className="stack big">
        <Form submit="Save" extra={<Button tone="danger" onClick={async () => {
          if (confirm(`Remove ${r.name} with its ${r.cameras.length} cameras and their rules? Past alerts stay.`)
            && await run(() => api(`/recorders/${r.id}`, "DELETE"), "Recorder removed")) { reload(); onClose(); }
        }}>Remove recorder</Button>} onSubmit={async () => {
          await api(`/recorders/${r.id}`, "PUT", { ...f, password: f.password || null });
          reload(); onClose();
        }}>
          <Field label="Name"><input required value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} /></Field>
          {r.brand !== "custom" && <div className="cols"><Field label="Address"><input required value={f.host} onChange={(e) => set({ ...f, host: e.target.value })} /></Field>
            <Field label="RTSP port"><input type="number" required value={f.port} onChange={(e) => set({ ...f, port: Number(e.target.value) })} /></Field></div>}
          <div className="cols"><Field label="User name"><input value={f.username} autoComplete="off" onChange={(e) => set({ ...f, username: e.target.value })} /></Field>
            <Field label="New password" hint={r.has_password ? "Empty keeps the saved one" : undefined}><input type="password" autoComplete="new-password"
              value={f.password} onChange={(e) => set({ ...f, password: e.target.value })} /></Field></div>
        </Form>
        <Form submit="Add camera" onSubmit={async () => { await api(`/recorders/${r.id}/cameras`, "POST", cam); reload(); onClose(); }}>
          <h3>Add another camera</h3>
          <div className="cols"><Field label="Name"><input value={cam.name} onChange={(e) => setCam({ ...cam, name: e.target.value })} /></Field>
            <Field label="Channel"><input type="number" min={1} max={256} required value={cam.channel} onChange={(e) => setCam({ ...cam, channel: Number(e.target.value) })} /></Field></div>
          {r.brand === "custom" && <Field label="Stream address"><input required value={cam.stream_url} onChange={(e) => setCam({ ...cam, stream_url: e.target.value })} /></Field>}
        </Form>
      </div>
    </Dialog>
  );
}

function agentLine(a: Agent, tz: string): string {
  if (!a.paired) return "Not installed yet";
  if (!a.online) return `Offline${a.last_seen_at ? `. Last seen: ${when(a.last_seen_at, tz)}` : ""}`;
  const s = a.stats;
  return ["Online", a.platform, `version ${a.version}`, s.detect_ms ? `picture analysis takes ${s.detect_ms} ms` : "",
    s.waiting_uploads ? `${s.waiting_uploads} messages waiting to be sent` : ""].filter(Boolean).join(", ");
}

export default function Setup() {
  const { tz } = useMe();
  const run = useRun();
  const queries = useQueryClient();
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => api<Agent[]>("/agents"), refetchInterval: 15000 });
  const recorders = useQuery({ queryKey: ["recorders"], queryFn: () => api<Recorder[]>("/recorders") });
  const [adding, setAdding] = useState(false);
  const [pairing, setPairing] = useState<{ name: string; key: string } | null>(null);
  const [recorder, setRecorder] = useState<Recorder | "new" | null>(null);
  const [name, setName] = useState("Office computer");
  const reload = () => queries.invalidateQueries({ queryKey: ["agents"] });
  const paired = agents.data?.filter((a) => a.paired) ?? [];
  return (
    <>
      <div className="head"><div><h1>Setup</h1><p>A small program at your site, the connector, reads your recorder and analyses the
        video there. It only calls out, so your router needs no changes.</p></div></div>
      <div className="stack big">
        <section className="stack">
          <div className="row"><h2 style={{ flex: 1 }}>Connectors</h2><Button tone={agents.data?.length ? "plain" : "main"} onClick={() => setAdding(true)}>Add connector</Button></div>
          <Load q={agents}>
            {(list) => list.length ? <ul className="list">{list.map((a) => (
              <li key={a.id}><div className="grow"><strong><span className={`dot ${a.online ? "online" : a.paired ? "offline" : ""}`} />{a.name}</strong>
                <div className="soft">{agentLine(a, tz)}</div></div>
                <Button small onClick={async () => {
                  if (a.paired && !confirm("Move this connector to another computer? The current one stops as soon as the new one is paired.")) return;
                  await run(async () => setPairing({ name: a.name, key: (await api<{ pairing_key: string }>(`/agents/${a.id}/pairing-key`, "POST")).pairing_key }));
                }}>{a.paired ? "Move to another computer" : "New pairing key"}</Button>
                <Button small tone="danger" onClick={async () => {
                  if (confirm(`Remove ${a.name} with its recorders and cameras? Past alerts stay.`)) await run(async () => {
                    await api(`/agents/${a.id}`, "DELETE"); void queries.invalidateQueries();
                  }, "Connector removed");
                }}>Remove</Button></li>
            ))}</ul> : <Empty title="No connector yet"><p>Start here: add one, then install it on a computer at your site.</p></Empty>}
          </Load>
        </section>
        <section className="stack">
          <div className="row"><h2 style={{ flex: 1 }}>Recorders and cameras</h2>
            <Button disabled={!paired.length} tone={paired.length && !recorders.data?.length ? "main" : "plain"} onClick={() => setRecorder("new")}>Add recorder</Button></div>
          <Load q={recorders}>
            {(list) => list.length ? <ul className="list">{list.map((r) => (
              <li key={r.id}><div className="grow"><strong>{r.name}</strong>
                <div className="soft">{r.brand_label}{r.host && `, ${r.host}`}. {r.cameras.map((c) => c.name).join(", ")}</div></div>
                <Button small onClick={() => setRecorder(r)}>Edit</Button></li>
            ))}</ul> : <Empty title="No recorder yet"><p>{paired.length ? "Add your NVR or DVR, or single network cameras." : "This opens up once a connector is installed."}</p></Empty>}
          </Load>
        </section>
      </div>
      {adding && <Dialog title="Add a connector" onClose={() => setAdding(false)}>
        <Form submit="Continue" onSubmit={async () => {
          const r = await api<{ agent: Agent; pairing_key: string }>("/agents", "POST", { name });
          setAdding(false); setPairing({ name: r.agent.name, key: r.pairing_key }); void reload();
        }}><Field label="Name" hint="Which computer or site is it?"><input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></Field></Form>
      </Dialog>}
      {pairing && <Pairing name={pairing.name} pairKey={pairing.key} onClose={() => { setPairing(null); void reload(); }} />}
      {recorder === "new" && <AddRecorder agents={paired} onClose={() => setRecorder(null)} />}
      {recorder && recorder !== "new" && <EditRecorder r={recorder} onClose={() => setRecorder(null)} />}
    </>
  );
}
