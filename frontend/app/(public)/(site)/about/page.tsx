import type { Metadata } from "next";
import { Suspense } from "react";
import { ThinkingProcess } from "@/components/content/ThinkingProcess";
import { containerClass, sectionClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { PageIntro } from "@/components/ui/PageIntro";
import { loadPublicProfile, loadPublicValues } from "@/lib/content/dynamic";
import { loadPortfolioContent } from "@/lib/content/repository";
import { mockContent } from "@/lib/mode";

export const metadata: Metadata = {
  title: "About",
  description: "Yeseung Koo, Thinking Partner.",
};

const FIELDS = [
  { name: "Strategy", text: "비즈니스 문제를 발견하고 구조화해 우선순위와 방향을 정합니다." },
  { name: "Data", text: "데이터를 분석해 가설을 확인하고 판단의 근거를 만듭니다." },
  { name: "Technology", text: "필요한 기술을 활용해 해결책을 실제로 작동하게 만듭니다." },
] as const;

export default function AboutPage() {
  return (
    <main>
      <div className={containerClass}>
        <PageIntro title="Thinking Partner." />
        <Suspense fallback={<div className="min-h-64" aria-hidden="true" />}>
          <Introduction />
        </Suspense>
        <section aria-labelledby="fields" className={sectionClass}>
          <h2 id="fields" className="type-title mb-12">
            관심 분야
          </h2>
          <dl className="border-t border-ink">
            {FIELDS.map((field) => (
              <div key={field.name} className="grid grid-cols-1 gap-2 border-b border-line py-8 md:grid-cols-12 md:gap-x-8">
                <dt lang="en" className="type-title md:col-span-5">
                  {field.name}
                </dt>
                <dd className="type-lead text-muted md:col-span-6 md:col-start-7">{field.text}</dd>
              </div>
            ))}
          </dl>
        </section>
      </div>
      <section aria-labelledby="approach" className="bg-surface">
        <div className={`${containerClass} ${sectionClass}`}>
          <h2 id="approach" className="type-title mb-14 md:mb-24">
            문제를 푸는 방식
          </h2>
          <ThinkingProcess />
        </div>
      </section>
      <div className={containerClass}>
        <Suspense fallback={<div className="min-h-64" aria-hidden="true" />}>
          <Values />
        </Suspense>
        <div className="flex flex-wrap gap-10 pb-24 text-lg md:pb-36">
          <ArrowLink href="/work">Work</ArrowLink>
          <ArrowLink href="/resume">Résumé</ArrowLink>
        </div>
      </div>
    </main>
  );
}

async function Introduction() {
  const profile = await loadPublicProfile();
  const available = mockContent ? (await loadPortfolioContent()).available : profile !== undefined;
  return (
    <section aria-label="소개" className="grid grid-cols-1 gap-8 border-t border-ink pt-8 md:grid-cols-12 md:gap-x-8">
      <h2 className="text-lg font-semibold md:col-span-4">{profile?.displayName ?? "Yeseung Koo"}</h2>
      <div className="md:col-span-8">
        {profile?.summary ? (
          <p className="type-title !font-medium !leading-[1.4]">{profile.summary}</p>
        ) : (
          <Notice>{available ? "개인 소개는 검수를 마친 뒤 공개합니다." : UNAVAILABLE}</Notice>
        )}
      </div>
    </section>
  );
}

async function Values() {
  const values = await loadPublicValues();
  if (values.length === 0) return <div className="pt-20 md:pt-32" />;
  return (
    <section aria-labelledby="values" className={sectionClass}>
      <h2 id="values" className="type-title mb-12">
        핵심 가치관
      </h2>
      <ul className="grid grid-cols-1 gap-x-8 gap-y-14 md:grid-cols-2">
        {values.map((value, index) => (
          <li key={value.id} className={index % 2 === 1 ? "md:mt-24" : ""}>
            <h3 className="type-title">{value.title}</h3>
            {value.summary ? <p className="mt-4 max-w-md text-muted">{value.summary}</p> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
