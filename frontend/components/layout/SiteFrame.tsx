import { Suspense } from "react";
import { AskButton } from "@/components/chat/AskButton";
import { DynamicFooter } from "@/components/content/DynamicFooter";
import { SiteFooter } from "@/components/layout/SiteFooter";
import { SiteHeader } from "@/components/layout/SiteHeader";

export function SiteFrame({ children }: { children: React.ReactNode }) {
  return (
    <>
      <SiteHeader />
      <div id="content" className="flex min-h-0 flex-1 flex-col overflow-x-clip">
        {children}
      </div>
      <Suspense fallback={<SiteFooter contactLinks={[]} showSyntheticNote={false} />}>
        <DynamicFooter />
      </Suspense>
      <AskButton />
    </>
  );
}
