import { CaseEntry } from "@/components/projects/CaseEntry";
import { containerClass, sectionClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { orderProjects } from "@/lib/content/order";
import type { PortfolioProject } from "@/types/portfolio";

export function SelectedWork({ available, projects }: { available: boolean; projects: PortfolioProject[] }) {
  const ordered = orderProjects(projects);
  const featured = ordered.filter((project) => project.featured);
  const shown = (featured.length > 0 ? featured : ordered).slice(0, 3);

  return (
    <section aria-labelledby="selected-work" className={`${containerClass} ${sectionClass}`}>
      <div className="mb-14 flex flex-wrap items-baseline justify-between gap-6 md:mb-24">
        <h2 id="selected-work" lang="en" className="type-title">
          Selected work
        </h2>
        {shown.length > 0 ? <ArrowLink href="/work">All work</ArrowLink> : null}
      </div>
      {shown.length > 0 ? (
        <div className="space-y-24 md:space-y-40">
          {shown.map((project, index) => (
            <CaseEntry key={project.slug} project={project} flip={index % 2 === 1} />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-1 border-t border-ink pt-8 md:grid-cols-12 md:pb-16">
          <div className="md:col-span-7 md:col-start-6">
            <Notice>{available ? "프로젝트 사례를 정리하고 있습니다. 검수를 마친 사례부터 이 자리에 공개합니다." : UNAVAILABLE}</Notice>
          </div>
        </div>
      )}
    </section>
  );
}
