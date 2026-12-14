import { containerClass, sectionClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import type { TimelineItem } from "@/lib/content/timeline";

const KIND = { Education: "교육", Experience: "경험", Award: "수상", Activity: "활동" } as const;

export function Journey({ available, items }: { available: boolean; items: TimelineItem[] }) {
  return (
    <section aria-labelledby="journey" className={`${containerClass} ${sectionClass}`}>
      <div className="grid grid-cols-1 gap-12 md:grid-cols-12 md:gap-x-8">
        <div className="md:col-span-4">
          <div className="md:sticky md:top-28">
            <h2 id="journey" lang="en" className="type-title">
              Journey
            </h2>
            <div className="mt-8">
              <ArrowLink href="/resume">Résumé</ArrowLink>
            </div>
          </div>
        </div>
        <div className="md:col-span-8">
          {items.length === 0 ? (
            <div className="border-t border-ink pt-8">
              <Notice>{available ? "교육, 경험, 수상 이력을 정리하고 있습니다." : UNAVAILABLE}</Notice>
            </div>
          ) : (
            <ol className="border-t border-ink">
              {items.map((item, index) => {
                const repeated = item.year !== null && items[index - 1]?.year === item.year;
                return (
                  <li key={item.id} className="grid gap-x-8 gap-y-1 border-b border-line py-6 sm:grid-cols-[6rem_1fr]">
                    <p className={`text-lg font-semibold tabular-nums ${repeated ? "sm:invisible" : ""}`}>
                      {item.year ?? <span className="text-sm font-normal text-muted">{KIND[item.kind]}</span>}
                    </p>
                    <div>
                      <h3 className="text-xl font-semibold tracking-tight md:text-2xl">{item.title}</h3>
                      {item.year || item.organization ? (
                        <p className="mt-1 text-sm text-muted">
                          {[item.year ? KIND[item.kind] : "", item.organization, item.period].filter(Boolean).join(" · ")}
                        </p>
                      ) : null}
                      {item.summary ? <p className="mt-3 max-w-2xl text-muted">{item.summary}</p> : null}
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      </div>
    </section>
  );
}
