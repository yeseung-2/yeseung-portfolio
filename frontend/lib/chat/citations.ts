export type ResolvedCitation = {
  id: string;
  title: string;
  category: string;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export async function resolvePublicCitations(
  ids: string[],
  signal: AbortSignal,
): Promise<ResolvedCitation[]> {
  const response = await fetch("/backend/api/v1/public/citations/resolve", {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ids }),
    signal,
    cache: "no-store",
  });
  if (!response.ok) throw new Error("citation_resolve_failed");
  const payload: unknown = await response.json();
  if (!isRecord(payload) || !Array.isArray(payload.citations)) {
    throw new Error("citation_resolve_invalid");
  }
  const citations: ResolvedCitation[] = [];
  for (const item of payload.citations) {
    if (!isRecord(item)) throw new Error("citation_resolve_invalid");
    const { id, title, category } = item;
    if (typeof id !== "string" || typeof title !== "string" || typeof category !== "string") {
      throw new Error("citation_resolve_invalid");
    }
    if (!id.trim() || !title.trim() || !category.trim()) throw new Error("citation_resolve_invalid");
    citations.push({ id, title, category });
  }
  return citations;
}
