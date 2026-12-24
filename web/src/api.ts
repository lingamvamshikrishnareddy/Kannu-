
export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function api<T = void>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method,
      headers: { "X-Pehrio": "1", ...(body !== undefined && !form && { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your internet connection.");
  }
  const json = r.headers.get("content-type")?.includes("json") ? await r.json() : undefined;
  if (!r.ok) throw new ApiError(r.status, json?.detail ?? `Something went wrong (${r.status})`);
  return json as T;
}

export const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");
