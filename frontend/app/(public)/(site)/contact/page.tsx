import type { Metadata } from "next";
import { Suspense } from "react";
import { containerClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { Notice, UNAVAILABLE } from "@/components/ui/Notice";
import { PageIntro } from "@/components/ui/PageIntro";
import { loadPublicContactChecked } from "@/lib/content/dynamic";
import { isPublicHref } from "@/lib/content/sanitize";

export const metadata: Metadata = {
  title: "Contact",
  description: "Contact Yeseung Koo.",
};

export default function ContactPage() {
  return (
    <main className={`${containerClass} pb-28 md:pb-40`}>
      <PageIntro title="Let’s think it through." />
      <Suspense fallback={<div className="min-h-48" aria-hidden="true" />}>
        <Links />
      </Suspense>
      <div className="mt-20 grid grid-cols-1 gap-8 border-t border-line pt-8 md:grid-cols-12 md:gap-x-8">
        <h2 className="text-lg font-semibold md:col-span-4">직접 문의</h2>
        <div className="md:col-span-7">
          <p className="max-w-xl text-muted">
            AI에게 질문한 뒤 근거가 부족하다는 답을 받으면 직접 문의를 남길 수 있습니다. 답변은 접수할 때 받은 번호와 조회 토큰으로 확인합니다.
          </p>
          <div className="mt-8 flex flex-wrap gap-8">
            <ArrowLink href="/ai">Ask AI</ArrowLink>
            <ArrowLink href="/inquiry">문의 조회</ArrowLink>
          </div>
        </div>
      </div>
    </main>
  );
}

async function Links() {
  const { available, contactLinks } = await loadPublicContactChecked();
  const links = contactLinks.filter((link) => isPublicHref(link.href));
  if (links.length === 0) {
    return (
      <div className="border-t border-ink pt-8">
        <Notice>{available ? "공개 연락처를 준비하고 있습니다." : UNAVAILABLE}</Notice>
      </div>
    );
  }
  return (
    <ul className="border-t border-ink">
      {links.map((link) => (
        <li key={link.href} className="border-b border-line">
          <a href={link.href} rel="noreferrer" className="type-title block py-6 hover:text-link">
            {link.label}
          </a>
        </li>
      ))}
    </ul>
  );
}
