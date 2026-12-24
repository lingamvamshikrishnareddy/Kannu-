import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import type { Me } from "../../../shared/types";
import { api } from "../api";
import { Field, Form } from "../ui";

function Gate({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="gate">
      <div className="gate-side">
        <div className="brand"><img src="/icon.svg" alt="" />Pehrio</div>
        <div>
          <h1>Your cameras already see it. Now you will too.</h1>
          <p>Pehrio watches the CCTV you have for theft, fire, falls and more, and keeps attendance. The video is
            analysed on your own computer at the site.</p>
        </div>
        <small>An aid for your staff. Not a replacement for fire alarms, guards or medical monitors.</small>
      </div>
      <div className="gate-form"><h1>{title}</h1>{children}</div>
    </div>
  );
}

function useEnter() {
  const queries = useQueryClient();
  const go = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  return (me: Me) => {
    queries.clear();
    queries.setQueryData(["me"], me);
    void go(from?.startsWith("/") ? from : "/", { replace: true });
  };
}
const useOptions = () =>
  useQuery({ queryKey: ["options"], queryFn: () => api<{ signup: boolean; email_enabled: boolean }>("/auth/options") });

export function SignIn() {
  const enter = useEnter();
  const options = useOptions();
  const [f, set] = useState({ email: "", password: "" });
  return (
    <Gate title="Sign in">
      <Form submit="Sign in" onSubmit={async () => enter(await api<Me>("/auth/signin", "POST", f))}
        extra={<Link to="/forgot">Forgot password?</Link>}>
        <Field label="Email"><input type="email" required autoComplete="username" value={f.email}
          onChange={(e) => set({ ...f, email: e.target.value })} /></Field>
        <Field label="Password"><input type="password" required autoComplete="current-password" value={f.password}
          onChange={(e) => set({ ...f, password: e.target.value })} /></Field>
      </Form>
      {options.data?.signup && <p>New here? <Link to="/signup">Create an account</Link></p>}
    </Gate>
  );
}

export function SignUp() {
  const enter = useEnter();
  const [f, set] = useState({ organization: "", name: "", email: "", password: "" });
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const input = (key: keyof typeof f, type = "text", auto = "") => (
    <input type={type} required autoComplete={auto} minLength={key === "password" ? 10 : 1} value={f[key]}
      onChange={(e) => set({ ...f, [key]: e.target.value })} />
  );
  return (
    <Gate title="Create an account">
      <Form submit="Create account"
        onSubmit={async () => enter(await api<Me>("/auth/signup", "POST", { ...f, timezone }))}>
        <Field label="Business name">{input("organization", "text", "organization")}</Field>
        <Field label="Your name">{input("name", "text", "name")}</Field>
        <Field label="Email">{input("email", "email", "username")}</Field>
        <Field label="Password" hint="At least 10 characters">{input("password", "password", "new-password")}</Field>
      </Form>
      <p>Already have one? <Link to="/signin">Sign in</Link></p>
    </Gate>
  );
}

export function Forgot() {
  const options = useOptions();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  return (
    <Gate title="New password">
      {options.data && !options.data.email_enabled ? (
        <p>This server can't send email. Ask an admin of your team for a password link: they find it in Settings, Team.</p>
      ) : sent ? <p role="status">{sent}</p> : (
        <Form submit="Send link" onSubmit={async () =>
          setSent((await api<{ message: string }>("/auth/forgot", "POST", { email })).message)}>
          <Field label="Email"><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        </Form>
      )}
      <p><Link to="/signin">Back to sign in</Link></p>
    </Gate>
  );
}

export function SetPassword() {
  const enter = useEnter();
  // The token sits behind the #, which browsers never send to servers or put into logs.
  const [token] = useState(() => location.hash.slice(1));
  const [password, setPassword] = useState("");
  return (
    <Gate title="Choose a password">
      {token ? (
        <Form submit="Save and sign in"
          onSubmit={async () => enter(await api<Me>("/auth/set-password", "POST", { token, password }))}>
          <Field label="New password" hint="At least 10 characters">
            <input type="password" required minLength={10} autoComplete="new-password" value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </Field>
        </Form>
      ) : <p>This link is not complete. Open it again from the message you received.</p>}
    </Gate>
  );
}
