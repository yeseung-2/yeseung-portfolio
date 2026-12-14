import type { Metadata } from "next";
import { Suspense } from "react";
import { AskButton } from "@/components/chat/AskButton";
import { ExplorerHeader } from "@/components/explore/ExplorerHeader";
import { KnowledgeExplorer } from "@/components/explore/KnowledgeExplorer";
import { UNAVAILABLE } from "@/components/ui/Notice";
import { loadRequestPortfolio } from "@/lib/content/dynamic";

export const metadata: Metadata = {
  title: "Knowledge Explorer",
  description: "Everything is connected.",
};

export default function ExplorePage() {
  return (
    <main className="theme-night flex h-dvh flex-col overflow-hidden bg-paper text-ink">
      <Suspense
        fallback={
          <>
            <ExplorerHeader />
            <p role="status" className="grid flex-1 place-items-center text-sm text-muted">
              공개된 문서를 불러오고 있습니다.
            </p>
          </>
        }
      >
        <ExploreBody />
      </Suspense>
    </main>
  );
}

async function ExploreBody() {
  const content = await loadRequestPortfolio();
  const graph = content.available ? content.graph : null;
  if (graph && graph.nodes.length > 0) return <KnowledgeExplorer graph={graph} />;
  return (
    <>
      <ExplorerHeader />
      <div className="flex flex-1 flex-col justify-end px-5 pb-28 md:px-10">
        <p lang="en" className="type-display max-w-[12ch]">
          Everything is connected.
        </p>
        <p className="type-lead mt-8 max-w-xl text-muted">
          {content.available ? "아직 공개된 문서가 없습니다. 문서가 공개되면 관계를 이곳에서 탐색할 수 있습니다." : UNAVAILABLE}
        </p>
      </div>
      <AskButton />
    </>
  );
}
