import { containerClass, sectionClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";

export function KnowledgePreview() {
  return (
    <section aria-labelledby="knowledge" className="border-t border-line bg-paper">
      <div className={`${containerClass} ${sectionClass}`}>
        <h2 id="knowledge" lang="en" className="type-display max-w-[14ch]">
          Knowledge Explorer
        </h2>
        <p className="type-lead mt-8 max-w-2xl text-muted">
          공개된 문서와 그 연결을 한 화면에서 살펴볼 수 있습니다. 프로젝트, 경험, 역량이 어떻게 이어지는지
          관계 그래프로 탐색하고, 필요한 문서에 대해 AI에게 질문할 수 있습니다.
        </p>
        <div className="mt-10">
          <ArrowLink href="/explore">Explore 지식 그래프</ArrowLink>
        </div>
      </div>
    </section>
  );
}