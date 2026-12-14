import type { ButtonHTMLAttributes, ReactNode } from "react";
import Link from "next/link";

const base =
  "inline-flex items-center justify-center gap-3 px-6 py-3.5 text-[0.9375rem] font-medium leading-none transition-colors";

const tones = {
  accent: "bg-ink text-paper hover:bg-action hover:text-white",
  inverse: "bg-white text-[#0a0a0b] hover:bg-accent-night",
  ghost: "text-ink ring-1 ring-inset ring-ink/25 hover:ring-ink",
  ghostDark: "text-white ring-1 ring-inset ring-white/35 hover:ring-white",
} as const;

type Tone = keyof typeof tones;

export function ButtonLink({ href, children, tone = "accent" }: { href: string; children: ReactNode; tone?: Tone }) {
  return (
    <Link href={href} className={`${base} ${tones[tone]}`}>
      {children}
    </Link>
  );
}

export function Button({
  children,
  tone = "accent",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone }) {
  return (
    <button className={`${base} disabled:cursor-not-allowed disabled:opacity-40 ${tones[tone]} ${className}`} {...props}>
      {children}
    </button>
  );
}

/** Text link with an arrow. The default way to move on from a section. */
export function ArrowLink({ href, children, className = "" }: { href: string; children: ReactNode; className?: string }) {
  return (
    <Link href={href} className={`group inline-flex items-baseline gap-2 border-b border-current pb-1 font-medium ${className}`}>
      {children}
      <span aria-hidden="true" className="transition-transform group-hover:translate-x-1">
        →
      </span>
    </Link>
  );
}
