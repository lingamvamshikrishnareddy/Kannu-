import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";
import type { Me } from "../../shared/types";

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}
export const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");

/** Sign-in details live in the phone's own key store (Keychain, Android Keystore). */
const KEY = "pehrio.session";
export interface SessionInfo { server: string; token: string }
let session: SessionInfo | null = null;
let onLost: () => void = () => {};

export const current = () => session;
export const whenSignedOut = (fn: () => void) => { onLost = fn; };

export async function restore(): Promise<SessionInfo | null> {
  try {
    const raw = Platform.OS === "web" ? sessionStorage.getItem(KEY) : await SecureStore.getItemAsync(KEY);
    session = raw ? (JSON.parse(raw) as SessionInfo) : null;
  } catch {
    session = null; // unreadable after a phone restore: sign in again
  }
  return session;
}
async function save(s: SessionInfo | null) {
  session = s;
  if (Platform.OS === "web") return s ? sessionStorage.setItem(KEY, JSON.stringify(s)) : sessionStorage.removeItem(KEY);
  await (s ? SecureStore.setItemAsync(KEY, JSON.stringify(s)) : SecureStore.deleteItemAsync(KEY));
}

/** Accepts "cameras.shop.com" and returns "https://cameras.shop.com". Plain http only inside the building. */
export function cleanServer(input: string): string {
  let url = input.trim().replace(/\/+$/, "");
  if (!/^https?:\/\//i.test(url)) url = `https://${url}`;
  const m = /^(https?):\/\/([^/:?#]+)(:\d+)?$/i.exec(url);
  if (!m) throw new Error("Enter the address you open Pehrio with, such as cameras.example.com");
  const local = /^(localhost|10\.|127\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)|\.local$/.test(m[2]);
  if (m[1].toLowerCase() === "http" && !local) throw new Error("Use an address that starts with https://");
  return url;
}

async function call<T>(base: SessionInfo | { server: string; token?: string }, path: string, method: string, body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), form ? 60000 : 20000);
  let r: Response;
  try {
    r = await fetch(`${base.server}/api${path}`, {
      method, signal: stop.signal, credentials: Platform.OS === "web" ? "same-origin" : "omit",
      headers: {
        "X-Pehrio": "1",
        ...(base.token && { Authorization: `Bearer ${base.token}` }),
        ...(body !== undefined && !form && { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your internet connection and the address.");
  } finally {
    clearTimeout(timer);
  }
  const json = r.headers.get("content-type")?.includes("json") ? await r.json() : undefined;
  if (!r.ok) throw new ApiError(r.status, json?.detail ?? `Something went wrong (${r.status})`);
  return json as T;
}

export async function api<T = void>(path: string, method = "GET", body?: unknown): Promise<T> {
  if (!session) throw new ApiError(401, "Sign in to continue");
  try {
    return await call<T>(session, path, method, body);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      await save(null);
      onLost();
    }
    throw e;
  }
}

export async function signIn(address: string, email: string, password: string): Promise<Me> {
  const server = cleanServer(address);
  const { token, ...me } = await call<Me & { token?: string }>({ server }, "/auth/signin", "POST", { email, password, app: true });
  if (!token) throw new Error("This server is too old for the app. Update it first.");
  await save({ server, token });
  return me;
}
export async function signOut() {
  await api("/auth/signout", "POST").catch(() => {});
  await save(null);
}

export const picture = (path: string) => ({
  uri: `${session?.server}/api${path}`, headers: { Authorization: `Bearer ${session?.token}` },
});
