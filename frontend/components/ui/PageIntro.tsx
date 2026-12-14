import type { ReactNode } from "react";

/** Opening of every inner page: a large headline and one supporting sentence, offset to the right. */
export function PageIntro({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="pb-16 pt-14 md:pb-28 md:pt-28">
      <h1 className="type-display hero-line max-w-[14ch]">{title}</h1>
      {children ? (
        <div className="mt-8 md:mt-12 md:grid md:grid-cols-12">
          <div className="type-lead text-muted md:col-span-6 md:col-start-7">{children}</div>
        </div>
      ) : null}
    </div>
  );
}
