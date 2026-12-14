/** Empty and unavailable states. A sentence on the page, not a box. */
export function Notice({ children, tone = "muted" }: { children: React.ReactNode; tone?: "muted" | "onDark" }) {
  return <p className={`type-lead max-w-2xl ${tone === "onDark" ? "text-white/65" : "text-muted"}`}>{children}</p>;
}

export const UNAVAILABLE = "지금은 콘텐츠를 불러올 수 없습니다. 잠시 뒤 다시 방문해 주세요.";
