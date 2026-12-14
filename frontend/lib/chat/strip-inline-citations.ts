/** Remove citation note IDs from answer text; citations are shown in a separate block. */
export function stripInlineCitationMarkers(text: string, ids: string[]): string {
  if (ids.length === 0) return text;
  const idSet = new Set(ids);

  const isCitationRef = (inner: string) => {
    const parts = inner.split(",").map((part) => part.trim()).filter(Boolean);
    return parts.length > 0 && parts.every((part) => idSet.has(part));
  };

  let out = text.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (match, label: string, href: string) =>
    idSet.has(href.trim()) ? label : match,
  );

  out = out.replace(/\(\s*\[([^\[\]]+)\]\s*\)/g, (match, inner: string) =>
    isCitationRef(inner) ? "" : match,
  );

  out = out.replace(/\s*\[([^\[\]]+)\](?!\()/g, (match, inner: string) =>
    isCitationRef(inner) ? "" : match,
  );

  out = out.replace(/\s*\(([^()]+)\)/g, (match, inner: string) => {
    const trimmed = inner.trim();
    if (!trimmed || trimmed.includes("(")) return match;
    return isCitationRef(trimmed) ? "" : match;
  });

  out = out.replace(/\s*\(\s*\)/g, "");
  return out;
}