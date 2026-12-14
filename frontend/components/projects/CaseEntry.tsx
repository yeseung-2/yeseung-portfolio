import Link from "next/link";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { ProjectImage } from "@/components/projects/ProjectImage";
import { projectHighlights } from "@/lib/content/case-study";
import type { PortfolioProject } from "@/types/portfolio";

/** One project at full width. Labels appear only for facts that were registered. */
export function CaseEntry({ project, flip = false }: { project: PortfolioProject; flip?: boolean }) {
  const { problem, contribution, teamResult } = projectHighlights(project);
  const facts = [
    { label: "문제", text: problem },
    { label: "개인 기여", text: contribution },
    { label: "팀 성과", text: teamResult },
  ].filter((fact) => fact.text);

  return (
    <article className="rise border-t border-ink pt-6 md:pt-8">
      <Link href={`/work/${project.slug}`} className="group block">
        {project.imageUrl ? (
          <div className={`mb-8 overflow-hidden md:mb-12 ${flip ? "md:ml-[16.666%]" : "md:mr-[16.666%]"}`}>
            <ProjectImage src={project.imageUrl} title={project.title} />
          </div>
        ) : null}
        <div className="grid grid-cols-1 gap-6 md:grid-cols-12 md:gap-x-8">
          <h3 className="type-display break-words transition-colors group-hover:text-link md:col-span-8">{project.title}</h3>
          <div className="md:col-span-4 md:pt-3">
            {project.stage ? <p className="mb-3 text-sm text-muted">{project.stage}</p> : null}
            {project.summary ? <p className="type-lead">{project.summary}</p> : null}
          </div>
        </div>
      </Link>
      {facts.length > 0 ? (
        <dl className="mt-10 grid grid-cols-1 gap-8 md:mt-14 md:grid-cols-12 md:gap-x-8">
          {facts.map((fact) => (
            <div key={fact.label} className="md:col-span-4">
              <dt className="text-sm font-medium text-muted">{fact.label}</dt>
              <dd className="mt-2">
                <SafeMarkdown source={fact.text ?? ""} className="leading-relaxed" />
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {project.synthetic ? <p className="mt-6 text-sm text-muted">개발용 합성 데이터</p> : null}
    </article>
  );
}
