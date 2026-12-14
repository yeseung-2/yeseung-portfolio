function readDetail(data: unknown): string {
  if (typeof data !== "object" || !data || !("detail" in data)) return "request_failed";
  const detail = data.detail;
  if (typeof detail === "object" && detail && "code" in detail) {
    const reasons = "reasons" in detail && Array.isArray(detail.reasons) ? detail.reasons.join(", ") : "";
    return reasons ? `${String(detail.code)}: ${reasons}` : String(detail.code);
  }
  return String(detail);
}

export async function adminRequest<T>(path: string, csrf: string | null, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body) headers.set("Content-Type", "application/json");
  if (csrf && init.method && init.method !== "GET") headers.set("X-CSRF-Token", csrf);
  const response = await fetch(`/backend${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  const text = await response.text();
  const data = text ? (JSON.parse(text) as T & { detail?: string }) : ({} as T);
  if (!response.ok) {
    throw new Error(readDetail(data));
  }
  return data;
}
