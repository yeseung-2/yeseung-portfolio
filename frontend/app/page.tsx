const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type HealthResponse = {
  status: string;
  service: string;
};

async function fetchHealth(): Promise<
  { ok: true; data: HealthResponse } | { ok: false; error: string }
> {
  try {
    const response = await fetch(`${API_BASE_URL}/health`, {
      cache: "no-store",
    });

    if (!response.ok) {
      return {
        ok: false,
        error: `HTTP ${response.status} ${response.statusText}`,
      };
    }

    const data = (await response.json()) as HealthResponse;
    return { ok: true, data };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, error: message };
  }
}

export default async function Home() {
  const health = await fetchHealth();

  return (
    <main className="mx-auto flex min-h-screen max-w-lg flex-col justify-center gap-6 p-8 font-sans">
      <div>
        <h1 className="text-2xl font-semibold">Yeseung Portfolio</h1>
        <p className="mt-2 text-sm text-zinc-600">
          Backend health check (Phase 01)
        </p>
      </div>

      <section className="rounded border border-zinc-200 p-4">
        <p className="text-sm text-zinc-500">API URL</p>
        <p className="font-mono text-sm">{API_BASE_URL}</p>
      </section>

      <section className="rounded border border-zinc-200 p-4">
        <p className="text-sm text-zinc-500">GET /health</p>
        {health.ok ? (
          <pre className="mt-2 overflow-x-auto rounded bg-zinc-100 p-3 text-sm">
            {JSON.stringify(health.data, null, 2)}
          </pre>
        ) : (
          <p className="mt-2 text-sm text-red-600">
            연결 실패: {health.error}
          </p>
        )}
      </section>
    </main>
  );
}