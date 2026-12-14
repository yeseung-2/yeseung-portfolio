import { containerClass } from "@/components/layout/container";
import { ButtonLink } from "@/components/ui/Button";

export function Hero() {
  return (
    <section className={`${containerClass} flex min-h-[calc(100svh-4rem)] flex-col justify-between gap-12 pb-24 pt-10 md:pb-14 md:pt-16`}>
      <p lang="en" className="text-sm font-medium tracking-[0.08em] text-muted">
        STRATEGY · DATA · TECHNOLOGY
      </p>
      <h1 lang="en" className="type-hero">
        <span className="hero-line block">Think deeper.</span>
        <span className="hero-line block md:text-right">
          Make it happen<span className="text-accent">.</span>
        </span>
      </h1>
      <div className="grid grid-cols-1 gap-8 md:grid-cols-12 md:items-end">
        <div className="flex flex-wrap gap-3 max-md:order-2 md:col-span-6">
          <ButtonLink href="/work">View my work</ButtonLink>
          <ButtonLink href="/explore" tone="ghost">
            Explore my knowledge
          </ButtonLink>
        </div>
        <p className="type-lead md:col-span-5 md:col-start-7">
          <span className="font-semibold">Yeseung Koo, Thinking Partner.</span>{" "}
          <span className="text-muted">
            비즈니스 문제를 발견하고 구조화합니다. 데이터를 분석해 방향을 정하고, 기술로 해결합니다.
          </span>
        </p>
      </div>
    </section>
  );
}
