import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { containerClass } from "@/components/layout/container";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { loadPublicProfile, loadPublicProjectsChecked, loadPublicTimeline } from "@/lib/content/dynamic";
import { orderProjects } from "@/lib/content/order";
import { publishedActivities } from "@/lib/content/timeline";
import type { Skill } from "@/types/portfolio";

export const metadata: Metadata = {
  title: "Résumé",
  description: "Education, experience, projects, and skills of Yeseung Koo.",
};

type Entry = { id: string; title: string; organization: string; period: string; summary: string; href?: string };

export default function ResumePage() {
  return (
    <main className={`${containerClass} pb-28 md:pb-40`}>
      <Suspense fallback={<div className="min-h-dvh" aria-hidden="true" />}>
        <Resume />
      </Suspense>
    </main>
  );
}

function Block({ title, entries }: { title: string; entries: Entry[] }) {
  if (entries.length === 0) return null;
  return (
    <section className="grid grid-cols-1 gap-6 border-t border-ink py-8 md:grid-cols-12 md:gap-x-8 md:py-10">
      <h2 className="text-xl font-semibold tracking-tight md:col-span-3">{title}</h2>
      <ul className="space-y-8 md:col-span-9">
        {entries.map((entry) => (
          <li key={entry.id} className="grid gap-x-8 gap-y-1 break-inside-avoid sm:grid-cols-[1fr_auto]">
            <h3 className="text-lg font-semibold">
              {entry.href ? (
                <Link href={entry.href} className="hover:text-link">
                  {entry.title}
                </Link>
              ) : (
                entry.title
              )}
            </h3>
            {entry.period ? <p className="tabular-nums text-muted">{entry.period}</p> : null}
            {entry.organization ? <p className="sm:col-span-2">{entry.organization}</p> : null}
            {entry.summary ? <p className="max-w-2xl text-muted sm:col-span-2">{entry.summary}</p> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function SkillBlock({ skills }: { skills: Skill[] }) {
  if (skills.length === 0) return null;
  const groups = new Map<string, string[]>();
  for (const skill of skills) groups.set(skill.group, [...(groups.get(skill.group) ?? []), skill.label]);
  return (
    <section className="grid grid-cols-1 gap-6 border-t border-ink py-8 md:grid-cols-12 md:gap-x-8 md:py-10">
      <h2 className="text-xl font-semibold tracking-tight md:col-span-3">기술</h2>
      <dl className="space-y-4 md:col-span-9">
        {[...groups].map(([group, labels]) => (
          <div key={group || "skills"} className="grid gap-1 sm:grid-cols-[10rem_1fr]">
            <dt className={group ? "font-semibold" : "sr-only"}>{group || "기술"}</dt>
            <dd className={group ? "" : "sm:col-span-2"}>{labels.join(", ")}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

async function Resume() {
  const [{ resume, graph }, { available, projects: projectList }, profile] = await Promise.all([
    loadPublicTimeline(),
    loadPublicProjectsChecked(),
    loadPublicProfile(),
  ]);
  const profileRecord = profile ?? null;
  const content = { ...resume, graph, available, projects: projectList, profile: profileRecord };
  const projects: Entry[] = orderProjects(projectList).map((project) => ({
    id: project.slug,
    title: project.title,
    organization: project.role ?? "",
    period: "",
    summary: project.summary,
    href: `/work/${project.slug}`,
  }));
  const awards: Entry[] = content.awards.map((award) => ({ ...award, organization: award.issuer }));
  const activities: Entry[] = publishedActivities({
    origin: "api",
    available,
    profile: profile ?? null,
    projects: projectList,
    ...resume,
    values: [],
    graph,
    settings: { contactLinks: [] },
  });
  const count = content.education.length + content.experience.length + projects.length + activities.length + awards.length + content.skills.length;

  return (
    <>
      <header className="grid grid-cols-1 gap-6 pb-12 pt-14 md:grid-cols-12 md:items-end md:gap-x-8 md:pb-16 md:pt-24">
        <h1 className="type-display md:col-span-7">{content.profile?.displayName ?? "Yeseung Koo"}</h1>
        {content.profile?.summary ? <p className="text-muted md:col-span-5">{content.profile.summary}</p> : null}
      </header>
      <Block title="교육" entries={content.education} />
      <Block title="경력" entries={content.experience} />
      <Block title="프로젝트" entries={projects} />
      <Block title="활동" entries={activities} />
      <Block title="수상" entries={awards} />
      <SkillBlock skills={content.skills} />
      {count === 0 ? (
        <div className="border-t border-ink pt-8">
          <Notice>{content.available ? "이력을 정리하고 있습니다. 검수를 마친 항목부터 공개합니다." : UNAVAILABLE}</Notice>
        </div>
      ) : null}
    </>
  );
}
