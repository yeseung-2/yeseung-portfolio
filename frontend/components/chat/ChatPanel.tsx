"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { ChatInterface } from "@/components/chat/ChatInterface";
import { useChat } from "@/components/chat/ChatProvider";

export function ChatPanel() {
  const { closeChat, mode, open } = useChat();
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const input = panelRef.current?.querySelector<HTMLTextAreaElement>("#panel-question");
    (input ?? closeRef.current)?.focus();
    const narrow = window.matchMedia("(max-width: 767px)").matches;
    const previousOverflow = document.body.style.overflow;
    if (narrow) document.body.style.overflow = "hidden";

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeChat();
        return;
      }
      if (event.key !== "Tab" || !panelRef.current) return;
      const items = panelRef.current.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), textarea, input, [tabindex]:not([tabindex="-1"])',
      );
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previousOverflow;
      previous?.focus();
    };
  }, [closeChat, open]);

  if (!open) return null;

  return (
    <div
      ref={panelRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby="chat-panel-title"
      className="fixed inset-0 z-50 flex flex-col bg-paper text-ink shadow-2xl md:left-auto md:w-[32rem]"
    >
      <div className="flex items-start justify-between gap-4 px-5 pb-4 pt-5 md:px-8 md:pt-7">
        <div>
          <h2 id="chat-panel-title" className="text-2xl font-semibold tracking-tight">
            Ask AI
          </h2>
          <p className="mt-1 max-w-sm text-sm leading-relaxed text-muted">
            {mode === "mock"
              ? "개발용 모의 응답만 사용합니다. 실제 Chat API는 호출하지 않습니다."
              : "공개된 문서를 근거로 답합니다. 질문은 한 건씩 따로 처리합니다."}
          </p>
        </div>
        <button
          ref={closeRef}
          type="button"
          className="-mr-2 shrink-0 p-2 text-sm font-medium"
          onClick={closeChat}
        >
          닫기
        </button>
      </div>
      <ChatInterface idPrefix="panel" variant="panel" />
      <div className="flex gap-6 px-5 pb-5 text-sm text-muted md:px-8">
        <Link href="/ai" className="hover:text-ink">
          전체 화면
        </Link>
        <Link href="/inquiry" className="hover:text-ink">
          문의 조회
        </Link>
      </div>
    </div>
  );
}
