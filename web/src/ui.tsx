import { type FormEvent, type ReactNode, createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { SEVERITY, type Severity } from "../../shared/types";
import { message } from "./api";

export function Button({
  children, tone = "plain", busy, small, ...rest
}: { tone?: "main" | "plain" | "danger" | "quiet"; busy?: boolean; small?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" {...rest} disabled={busy || rest.disabled} aria-busy={busy}
      className={`btn ${tone} ${small ? "small" : ""} ${rest.className ?? ""}`}>
      {children}
    </button>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

/** A form that shows its own error and blocks double sending. */
export function Form({ onSubmit, children, submit, extra }: {
  onSubmit: () => Promise<unknown>; children: ReactNode; submit: string; extra?: ReactNode;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function send(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSubmit();
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={send} className="form">
      {children}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="form-end">
        {extra}
        <Button type="submit" tone="main" busy={busy}>{submit}</Button>
      </div>
    </form>
  );
}

export function Dialog({ title, onClose, children, wide }: {
  title: string; onClose: () => void; children: ReactNode; wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    if (!d.open) d.showModal();
  }, []);
  return (
    <dialog ref={ref} className={wide ? "wide" : ""} onCancel={(e) => { e.preventDefault(); onClose(); }}
      aria-label={title}>
      <header><h2>{title}</h2><Button tone="quiet" small onClick={onClose}>Close</Button></header>
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}

export const Severe = ({ level }: { level: Severity }) => <span className={`sev ${level}`}>{SEVERITY[level]}</span>;

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children}</div>;
}

export function Load<T>({ q, children }: {
  q: { data?: T; error: unknown; isPending: boolean; refetch: () => unknown }; children: (data: T) => ReactNode;
}) {
  if (q.data !== undefined) return <>{children(q.data)}</>;
  if (q.error) return <Empty title={message(q.error)}><Button onClick={() => q.refetch()}>Try again</Button></Empty>;
  return <p className="loading" role="status">Loading</p>;
}

type Say = (text: string, bad?: boolean) => void;
const Toasts = createContext<Say>(() => {});
export const useSay = () => useContext(Toasts);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; text: string; bad?: boolean }[]>([]);
  const say = useCallback<Say>((text, bad) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x.slice(-2), { id, text, bad }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), bad ? 8000 : 4000);
  }, []);
  return (
    <Toasts.Provider value={say}>
      {children}
      <div className="toasts" role="status">{items.map((i) => <p key={i.id} className={i.bad ? "bad" : ""}>{i.text}</p>)}</div>
    </Toasts.Provider>
  );
}

/** Runs an action, reports failure, and never leaves a rejected promise behind. */
export function useRun() {
  const say = useSay();
  return useCallback(async (fn: () => Promise<unknown>, done?: string) => {
    try {
      await fn();
      if (done) say(done);
      return true;
    } catch (e) {
      say(message(e), true);
      return false;
    }
  }, [say]);
}

export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (n: number) => void }) {
  if (pages < 2) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <Button small disabled={page <= 1} onClick={() => onPage(page - 1)}>Newer</Button>
      <span>Page {page} of {pages}</span>
      <Button small disabled={page >= pages} onClick={() => onPage(page + 1)}>Older</Button>
    </nav>
  );
}

export function Tabs<T extends string>({ value, options, onChange, label }: {
  value: T; options: [T, string][]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="tabs" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}
