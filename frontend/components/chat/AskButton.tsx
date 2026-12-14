"use client";

import { usePathname } from "next/navigation";
import { useChat } from "@/components/chat/ChatProvider";

export function AskButton({ placement = "fixed bottom-5 right-5 md:bottom-8 md:right-8" }: { placement?: string }) {
  const { open, openChat } = useChat();
  const pathname = usePathname();
  if (open || pathname === "/ai") return null;
  return (
    <button
      type="button"
      onClick={openChat}
      className={`screen-only z-30 flex items-center gap-3 bg-ink px-5 py-3.5 text-sm font-medium text-paper ring-1 ring-paper/30 transition-transform hover:-translate-y-0.5 ${placement}`}
    >
      <span className="size-2 bg-accent" aria-hidden="true" />
      Ask AI
    </button>
  );
}
