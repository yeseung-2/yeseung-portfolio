export type EdgeEnv = {
  PORTFOLIO_CONTENT_API_URL?: string;
  EDGE_PROXY_SECRET?: string;
};

const PREFIX = "/backend";

// Only these reach the API. A visitor-supplied forwarding or edge header is dropped.
const REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "content-type",
  "cookie",
  "origin",
  "user-agent",
  "x-csrf-token",
];

export function isBackendPath(pathname: string): boolean {
  return pathname === PREFIX || pathname.startsWith(`${PREFIX}/`);
}

function failure(status: number, detail: string): Response {
  return Response.json({ detail }, { status, headers: { "Cache-Control": "private, no-store" } });
}

export async function proxyBackend(request: Request, env: EdgeEnv): Promise<Response> {
  const origin = env.PORTFOLIO_CONTENT_API_URL?.replace(/\/$/, "");
  if (!origin || !env.EDGE_PROXY_SECRET) return failure(503, "backend_not_configured");

  const url = new URL(request.url);
  const path = url.pathname.slice(PREFIX.length);
  if (path !== "/health" && !path.startsWith("/api/v1/")) return failure(404, "not_found");

  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  headers.set("X-Edge-Auth", env.EDGE_PROXY_SECRET);
  // Cloudflare sets CF-Connecting-IP and overwrites a value sent by the visitor.
  headers.set("X-Edge-Client-IP", request.headers.get("cf-connecting-ip") ?? "");

  let upstream: Response;
  try {
    upstream = await fetch(`${origin}${path}${url.search}`, {
      method: request.method,
      headers,
      body: request.method === "GET" || request.method === "HEAD" ? undefined : await request.arrayBuffer(),
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return failure(502, "backend_unreachable");
  }
  const response = new Response(upstream.body, upstream);
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}
