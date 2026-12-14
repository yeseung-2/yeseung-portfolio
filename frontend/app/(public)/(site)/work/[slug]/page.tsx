import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { containerClass } from "@/components/layout/container";
import { ProjectImage } from "@/components/projects/ProjectImage";
import { ArrowLink } from "@/components/ui/Button";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { PageIntro } from "@/components/ui/PageIntro";
import { CASE_SECTIONS, parseCaseStudy } from "@/lib/content/case-study";
import { loadRequestPortfolio } from "@/lib/content/dynamic";
import { loadPortfolioContent } from "@/lib/content/repository";
import { isProjectSlug } from "@/lib/content/sanitize";
import { mockContent } from "@/lib/mode";

type Props = { params: Promise<{ slug: string }> };

const API_BUILD_PLACEHOLDER = "not-published";

export async function generateStaticParams() {
  if (!mockContent) return [{ slug: API_BUILD_PLACEHOLDER }];
  const content = await loadPortfolioContent();
  return content.projects
    .filter((project) => isProjectSlug(project.slug))
    .map((project) => ({ slug: project.slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  if (!isProjectSlug(slug)) return { title: "Project" };
  const content = await loadRequestPortfolio();
  const project = content.projects.find((item) => item.slug === slug);
  return { title: project?.title ?? "Project" };
}

export default function ProjectPage({ params }: Props) {
  return (
    <Suspense fallback={<main className="min-h-dvh" aria-busy="true" />}>
      <ProjectBody params={params} />
    </Suspense>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="grid grid-cols-1 gap-5 border-t border-line py-12 md:grid-cols-12 md:gap-x-8 md:py-20">
      <h2 lang="en" className="type-title md:col-span-5">
        {title}
      </h2>
      <div className="max-w-2xl md:col-span-7">{children}</div>
    </section>
  );
}

async function ProjectBody({ params }: Props) {
  const { slug } = await params;
  if (!isProjectSlug(slug) || slug === API_BUILD_PLACEHOLDER) notFound();

  const content = await loadRequestPortfolio();
  if (!content.available) {
    return (
      <main className={`${containerClass} pb-24`}>
        <PageIntro title="Project" />
        <Notice>{UNAVAILABLE}</Notice>
        <div className="mt-10">
          <ArrowLink href="/work">All work</ArrowLink>
        </div>
      </main>
    );
  }

  const project = content.projects.find((item) => item.slug === slug);
  if (!project) notFound();

  const study = parseCaseStudy(project.description);
  const personal = project.outcomes.filter((item) => item.scope === "personal");
  const team = project.outcomes.filter((item) => item.scope === "team");
  const facts = [
    { label: "역할", value: project.role },
    { label: "단계", value: project.stage },
    { label: "활용 역량", value: project.skills.join(", ") },
  ].filter((fact) => fact.value);

  // Registered facts only. A section without source text is left out.
  function extra(title: string) {
    const items = title === "My Contribution" ? personal : title === "Results" ? team : [];
    if (items.length === 0) return null;
    return (
      <div className="mt-6 first:mt-0">
        <p className="text-sm font-medium text-muted">{title === "Results" ? "팀 전체 성과" : "개인 기여"}</p>
        <ul className="mt-2 space-y-3">
          {items.map((item) => (
            <li key={item.text} className="type-lead font-medium">
              {item.text}
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <main className={`${containerClass} pb-28 md:pb-40`}>
      <header className="pb-12 pt-14 md:pb-20 md:pt-28">
        {project.synthetic ? <p className="mb-6 text-sm text-muted">개발용 합성 데이터</p> : null}
        <h1 className="type-display hero-line max-w-[16ch]">{project.title}</h1>
      </header>
      {project.imageUrl ? (
        <div className="-mx-5 mb-12 md:mx-0 md:mb-20">
          <ProjectImage src={project.imageUrl} title={project.title} eager />
        </div>
      ) : null}
      <section aria-labelledby="overview" className="grid grid-cols-1 gap-8 border-t border-ink pb-14 pt-8 md:grid-cols-12 md:gap-x-8 md:pb-24">
        <div className="md:col-span-7">
          <h2 id="overview" lang="en" className="text-lg font-semibold">
            Project Overview
          </h2>
          {project.summary ? <p className="type-title mt-6 !font-medium !leading-[1.35]">{project.summary}</p> : null}
          {study.overview ? <SafeMarkdown source={study.overview} className="mt-8 max-w-2xl" /> : null}
        </div>
        {facts.length > 0 || project.links.length > 0 ? (
          <div className="md:col-span-4 md:col-start-9">
            <dl className="space-y-6">
              {facts.map((fact) => (
                <div key={fact.label}>
                  <dt className="text-sm text-muted">{fact.label}</dt>
                  <dd className="mt-1 font-medium">{fact.value}</dd>
                </div>
              ))}
            </dl>
            {project.links.length > 0 ? (
              <ul className="mt-8 space-y-3">
                {project.links.map((link) => (
                  <li key={link.href}>
                    <a href={link.href} rel="noreferrer" target="_blank" className="border-b border-current pb-0.5 font-medium hover:text-link">
                      {link.label}
                    </a>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </section>
      {CASE_SECTIONS.map(({ title }) => {
        const text = study.sections[title];
        const facts = extra(title);
        if (!text && !facts) return null;
        return (
          <Section key={title} title={title}>
            {text ? <SafeMarkdown source={text} className="gap-4" /> : null}
            {facts}
          </Section>
        );
      })}
      <div className="border-t border-ink pt-10 text-lg">
        <ArrowLink href="/work">All work</ArrowLink>
      </div>
    </main>
  );
}
