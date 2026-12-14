import type { Metadata } from "next";
import { ChatInterface } from "@/components/chat/ChatInterface";
import { containerClass } from "@/components/layout/container";
import { mockChat } from "@/lib/mode";

export const metadata: Metadata = {
  title: "Ask AI",
  description: "Ask beyond the résumé.",
};

export default function AiPage() {
  return (
    <main className={`${containerClass} grid grid-cols-1 gap-12 pt-14 md:pt-28 lg:grid-cols-12 lg:gap-x-8`}>
      <div className="lg:col-span-5">
        <div className="lg:sticky lg:top-28">
          <h1 lang="en" className="type-title">
            Ask beyond the résumé.
          </h1>
          <p className="mt-6 max-w-md text-muted">
            {mockChat ? "지금은 개발용 모의 응답만 사용합니다." : "공개된 문서에서만 근거를 찾아 답합니다. 근거가 부족하면 직접 문의를 남길 수 있습니다."}
          </p>
          <p className="mt-3 max-w-md text-muted">질문은 한 건씩 따로 처리하고, 대화는 이번 방문 동안만 남습니다.</p>
        </div>
      </div>
      <div className="lg:col-span-7">
        <ChatInterface idPrefix="page" variant="page" />
      </div>
    </main>
  );
}
