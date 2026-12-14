import Link from "next/link";

export function ExplorerHeader({ children }: { children?: React.ReactNode }) {
  return (
    <header className="z-20 grid shrink-0 grid-cols-[1fr_auto] items-center gap-x-6 gap-y-3 px-5 py-4 md:grid-cols-[1fr_minmax(16rem,26rem)_1fr]">
      <h1 lang="en" className="text-lg font-semibold tracking-tight">
        Knowledge Explorer
      </h1>
      <div className="max-md:order-3 max-md:col-span-2">{children}</div>
      <Link href="/" className="text-sm text-muted hover:text-ink md:justify-self-end">
        ← Portfolio
      </Link>
    </header>
  );
}
