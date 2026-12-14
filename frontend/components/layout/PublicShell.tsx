import "@/app/portfolio.css";
import { ChatPanel } from "@/components/chat/ChatPanel";
import { ChatProvider } from "@/components/chat/ChatProvider";

export function PublicShell({ children }: { children: React.ReactNode }) {
  return (
    <ChatProvider>
      <div className="portfolio flex min-h-dvh flex-col">
        {children}
        <ChatPanel />
      </div>
    </ChatProvider>
  );
}
