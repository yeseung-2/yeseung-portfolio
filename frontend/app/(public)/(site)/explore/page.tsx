import type { Metadata } from "next";
import { Suspense } from "react";
import { KnowledgeExplorer } from "@/components/explore/KnowledgeExplorer";
import { ExplorerHeader } from "@/components/explore/ExplorerHeader";
import { containerClass } from "@/components/layout/container";
import { UNAVAILABLE } from "@/components/ui/Notice";
import { loadPublicGraph } from "@/lib/content/dynamic";

export const metadata: Metadata = {
  title: "Knowledge Explorer",
  description: "Explore published knowledge and how it connects.",
};

export default function ExplorePage() {
  return (
    <main className="flex min-h-0 flex-1 flex-col overflow-hidden bg-paper">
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
  const graph = await loadPublicGraph();
  if (graph && graph.nodes.length > 0) return <KnowledgeExplorer graph={graph} />;
  return (
    <>
      <ExplorerHeader />
      <div className={`${containerClass} flex flex-1 flex-col justify-end pb-28`}>
        <p lang="en" className="type-display max-w-[12ch]">
          Everything is connected.
        </p>
        <p className="type-lead mt-8 max-w-xl text-muted">
          {graph ? "아직 공개된 문서가 없습니다. 문서가 공개되면 관계를 이곳에서 탐색할 수 있습니다." : UNAVAILABLE}
        </p>
      </div>
    </>
  );
}