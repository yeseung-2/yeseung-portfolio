const TONES = {
  done: "bg-accent",
  waiting: "bg-ink",
  stopped: "bg-danger",
  idle: "bg-transparent ring-1 ring-inset ring-muted",
} as const;

export type StatusTone = keyof typeof TONES;

/** A dot and a word. The word carries the meaning, the dot only helps scanning. */
export function StatusMark({ tone, children }: { tone: StatusTone; children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap text-sm">
      <span className={`size-2 shrink-0 rounded-full ${TONES[tone]}`} aria-hidden="true" />
      {children}
    </span>
  );
}
