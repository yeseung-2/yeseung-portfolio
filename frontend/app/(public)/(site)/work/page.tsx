import type { Metadata } from "next";
import { Suspense } from "react";
import { containerClass } from "@/components/layout/container";
import { CaseEntry } from "@/components/projects/CaseEntry";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { PageIntro } from "@/components/ui/PageIntro";
import { loadPublicProjectsChecked } from "@/lib/content/dynamic";
import { orderProjects } from "@/lib/content/order";

export const metadata: Metadata = {
  title: "Work",
  description: "Case studies by Yeseung Koo.",
};

export default function WorkPage() {
  return (
    <main className={`${containerClass} pb-28 md:pb-40`}>
      <PageIntro title="Ideas into impact.">문제를 어떻게 정의했고, 무엇을 했고, 무엇이 달라졌는지 기록합니다.</PageIntro>
      <Suspense fallback={<div className="min-h-[50vh]" aria-hidden="true" />}>
        <Projects />
      </Suspense>
    </main>
  );
}

async function Projects() {
  const { available, projects: raw } = await loadPublicProjectsChecked();
  const projects = orderProjects(raw);
  if (projects.length === 0) {
    return (
      <div className="min-h-[30vh] border-t border-ink pt-8">
        <Notice>{available ? "프로젝트 사례를 정리하고 있습니다. 검수를 마친 사례부터 공개합니다." : UNAVAILABLE}</Notice>
      </div>
    );
  }
  return (
    <div className="space-y-24 md:space-y-40">
      {projects.map((project, index) => (
        <CaseEntry key={project.slug} project={project} flip={index % 2 === 1} />
      ))}
    </div>
  );
}
