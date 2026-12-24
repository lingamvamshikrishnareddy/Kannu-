/** What the server sends. Used by the website and the phone app. */
export type Role = "viewer" | "operator" | "admin" | "owner";
export type Severity = "low" | "medium" | "high";
export type AlertStatus = "new" | "confirmed" | "dismissed";

export interface Me {
  user: { id: string; name: string; email: string; role: Role };
  organization: {
    id: string; name: string; timezone: string; retention_days: number; shift_start: string; grace_minutes: number;
  };
  email_enabled: boolean;
}

export interface Param {
  key: string;
  label: string;
  type: "number" | "choice" | "multi" | "text";
  default: number | string | string[];
  min?: number;
  max?: number;
  unit?: string;
  hint?: string;
  options?: Record<string, string>;
}
export interface Kind {
  group: string;
  label: string;
  help: string;
  shape: "area" | "line" | "lane" | "none";
  severity: Severity;
  params: Param[];
  trial: boolean;
}
export interface Catalog {
  kinds: Record<string, Kind>;
  groups: Record<string, string>;
  brands: Record<string, string>;
}

export type Point = [number, number];
export type ParamValue = number | string | string[];
export interface Rule {
  id: string;
  camera_id: string;
  name: string;
  kind: string;
  enabled: boolean;
  severity: Severity;
  zone: Point[];
  params: Record<string, ParamValue>;
  schedule: { days: number[]; start: string; end: string } | null;
  cooldown_seconds: number;
}
export interface Camera {
  id: string;
  name: string;
  channel: number;
  enabled: boolean;
  attendance: "off" | "in" | "out" | "both";
  status: "waiting" | "online" | "offline";
  status_detail: string;
  last_frame_at: string | null;
  has_snapshot: boolean;
  snapshot_key: string;
  levels: Record<string, { count: number; capacity: number }>;
  recorder: { id: string; name: string; agent_id: string };
  rules: Rule[];
}
export interface Agent {
  id: string;
  name: string;
  paired: boolean;
  online: boolean;
  version: string;
  platform: string;
  last_seen_at: string | null;
  stats: { cameras?: number; detect_ms?: number | null; analysis_fps?: number | null; waiting_uploads?: number };
}
export interface Recorder {
  id: string;
  agent_id: string;
  name: string;
  brand: string;
  brand_label: string;
  host: string;
  port: number;
  username: string;
  has_password: boolean;
  cameras: { id: string; name: string; channel: number }[];
}
export interface Alert {
  id: string;
  camera_id: string | null;
  rule_id: string | null;
  kind: string;
  severity: Severity;
  title: string;
  detail: string;
  source: string;
  status: AlertStatus;
  note: string;
  handled_by: string;
  handled_at: string | null;
  occurred_at: string;
  has_snapshot: boolean;
}
export interface AlertPage {
  items: Alert[];
  total: number;
  page: number;
  pages: number;
  counts: Record<AlertStatus, number>;
}
export interface Overview {
  day: string;
  day_start: string;
  day_end: string;
  alerts: Pick<Alert, "id" | "camera_id" | "source" | "kind" | "title" | "severity" | "status" | "occurred_at">[];
  open_alerts: number;
  cameras: { total: number; online: number; offline: number };
  footfall: { entered: number; exited: number };
  attendance: { expected: number; present: number; late: number };
}
export interface Insights {
  start: string;
  end: string;
  days: { day: string; alerts: number; entered: number; exited: number; vehicles: number }[];
  hours: { hour: number; alerts: number; entered: number; exited: number; vehicles: number }[];
  kinds: [string, number][];
  cameras: [string, number][];
  status: Partial<Record<AlertStatus, number>>;
}
export interface Person {
  id: string;
  name: string;
  code: string;
  department: string;
  active: boolean;
  consent_at: string | null;
  consent_by: string;
  faces: number;
  pending: number;
  failed: { id: string; error: string }[];
}
export interface AttendanceRow {
  day: string;
  person_id: string;
  name: string;
  code: string;
  department: string;
  status: "present" | "late" | "absent";
  first_in: string | null;
  last_out: string | null;
  minutes: number;
  late_minutes: number;
  marks: number;
  source: string;
}
export interface Mark {
  id: string;
  direction: "in" | "out" | "both";
  source: string;
  manual: boolean;
  score: number | null;
  note: string;
  occurred_at: string;
}
export interface EntryCheck {
  id: string;
  gate: string;
  reason: "random" | "alarm" | "request";
  result: string;
  subject: string;
  note: string;
  guard: string;
  has_photo: boolean;
  created_at: string;
  decided_at: string | null;
}
export interface EntryPage {
  items: EntryCheck[];
  counts: Record<string, number>;
  people: number;
  page: number;
  pages: number;
  results: Record<string, string>;
}
export interface Member {
  id: string;
  name: string;
  email: string;
  role: Role;
  active: boolean;
  pending: boolean;
  last_login_at: string | null;
}
export interface Channel {
  id: string;
  kind: "email" | "webhook";
  name: string;
  target: string;
  min_severity: Severity;
  kinds: string[];
  moment: "raised" | "confirmed";
  enabled: boolean;
  last: { status: string; error: string; at: string } | null;
}

export const RANK: Role[] = ["viewer", "operator", "admin", "owner"];
export const can = (role: Role, need: Role) => RANK.indexOf(role) >= RANK.indexOf(need);
export const SEVERITY: Record<Severity, string> = { low: "Low", medium: "Medium", high: "High" };
export const FRAME_HEADER = 32;

/** The calendar day in the organization's own time zone, as YYYY-MM-DD. */
export function dayIn(timezone: string, when: Date = new Date()): string {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(when).map((x) => [x.type, x.value]),
  );
  return `${p.year}-${p.month}-${p.day}`;
}
export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
export function clock(iso: string | null, timezone: string, seconds = false): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone, hour: "2-digit", minute: "2-digit", ...(seconds && { second: "2-digit" }),
  }).format(new Date(iso));
}
export function dayLabel(day: string, long = false): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC", weekday: "short", day: "numeric", month: long ? "long" : "short",
  }).format(new Date(`${day}T12:00:00Z`));
}
export function when(iso: string, timezone: string): string {
  const day = dayIn(timezone, new Date(iso));
  const today = dayIn(timezone);
  const name = day === today ? "Today" : day === addDays(today, -1) ? "Yesterday" : dayLabel(day);
  return `${name}, ${clock(iso, timezone)}`;
}
export function duration(minutes: number): string {
  return minutes ? `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min` : "";
}
