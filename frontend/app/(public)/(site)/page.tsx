import type { Metadata } from "next";
import { Suspense } from "react";
import { ContactClose } from "@/components/content/ContactClose";
import { ThinkingProcess } from "@/components/content/ThinkingProcess";
import { AiIntro } from "@/components/home/AiIntro";
import { Hero } from "@/components/home/Hero";
import { Journey } from "@/components/home/Journey";
import { KnowledgePreview } from "@/components/home/KnowledgePreview";
import { SelectedWork } from "@/components/home/SelectedWork";
import { containerClass, sectionClass } from "@/components/layout/container";
import { loadRequestPortfolio } from "@/lib/content/dynamic";
import { buildTimeline } from "@/lib/content/timeline";

export const metadata: Metadata = {
  title: { absolute: "Yeseung Koo · Thinking Partner" },
  description: "Think deeper. Make it happen. Strategy, data, and technology.",
};

const loading = <div className="min-h-[60vh]" aria-hidden="true" />;

export default function HomePage() {
  return (
    <main>
      <Hero />
      <Suspense fallback={loading}>
        <Work />
      </Suspense>
      <section aria-labelledby="how-i-think" className="bg-surface">
        <div className={`${containerClass} ${sectionClass}`}>
          <h2 id="how-i-think" lang="en" className="type-title mb-14 md:mb-24">
            How I think
          </h2>
          <ThinkingProcess />
        </div>
      </section>
      <Suspense fallback={loading}>
        <Path />
      </Suspense>
      <AiIntro />
      <Suspense fallback={loading}>
        <Close />
      </Suspense>
    </main>
  );
}

async function Work() {
  const content = await loadRequestPortfolio();
  return <SelectedWork available={content.available} projects={content.projects} />;
}

async function Path() {
  const content = await loadRequestPortfolio();
  return (
    <>
      <Journey available={content.available} items={buildTimeline(content)} />
      <KnowledgePreview graph={content.graph} />
    </>
  );
}

async function Close() {
  const content = await loadRequestPortfolio();
  return <ContactClose links={content.settings.contactLinks} />;
}
