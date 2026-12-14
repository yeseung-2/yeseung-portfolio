"use client";

import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { getChatClient } from "@/lib/chat/client";
import type { InquiryReceipt } from "@/lib/inquiry/api";
import {
  CHAT_TIMEOUT_MS,
  ChatClientError,
  validateQuestion,
  type ChatResponse,
} from "@/lib/chat/types";

export type ChatMessage =
  | { id: string; role: "user"; text: string }
  | { id: string; role: "assistant"; question: string; response: ChatResponse; mode: "mock" | "live" }
  | { id: string; role: "error"; kind: "network" | "timeout" | "invalid" | "limited"; question: string };

export type AskResult = { ok: true } | { ok: false; field: string | null };

type ChatContextValue = {
  messages: ChatMessage[];
  pending: boolean;
  open: boolean;
  mode: "mock" | "live";
  openChat: () => void;
  closeChat: () => void;
  ask: (value: string, options?: { keepUserMessage?: boolean }) => Promise<AskResult>;
  retry: () => Promise<void>;
  // Kept for this visit so closing the panel does not lose the one-time token.
  receipts: Record<string, InquiryReceipt>;
  saveReceipt: (messageId: string, receipt: InquiryReceipt) => void;
};

const ChatContext = createContext<ChatContextValue | null>(null);

function errorKind(error: unknown, signal: AbortSignal): "network" | "timeout" | "invalid" | "limited" {
  if (error instanceof ChatClientError) return error.kind;
  if (signal.reason instanceof DOMException && signal.reason.name === "TimeoutError") return "timeout";
  if (error instanceof DOMException && error.name === "TimeoutError") return "timeout";
  return "network";
}

export function ChatProvider({ children }: { children: React.ReactNode }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pending, setPending] = useState(false);
  const [receipts, setReceipts] = useState<Record<string, InquiryReceipt>>({});
  const saveReceipt = useCallback((messageId: string, receipt: InquiryReceipt) => {
    setReceipts((current) => ({ ...current, [messageId]: receipt }));
  }, []);
  const pathname = usePathname();
  const [chatPath, setChatPath] = useState<string | null>(null);
  const open = chatPath !== null && chatPath === pathname;
  const pendingRef = useRef(false);
  const lastQuestionRef = useRef<string | null>(null);
  const mode = getChatClient().mode;
  const openChat = useCallback(() => setChatPath(pathname), [pathname]);
  const closeChat = useCallback(() => setChatPath(null), []);

  const ask = useCallback(async (value: string, options?: { keepUserMessage?: boolean }): Promise<AskResult> => {
    const field = validateQuestion(value);
    if (field) return { ok: false, field };
    if (pendingRef.current) return { ok: false, field: null };

    const question = value.trim();
    pendingRef.current = true;
    setPending(true);
    lastQuestionRef.current = question;
    if (!options?.keepUserMessage) {
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: question }]);
    }

    const client = getChatClient();
    const signal = AbortSignal.timeout(CHAT_TIMEOUT_MS);
    try {
      const response = await client.ask(question, signal);
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", question, response, mode: client.mode },
      ]);
      return { ok: true };
    } catch (error) {
      const kind = errorKind(error, signal);
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "error", kind, question }]);
      return { ok: true };
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }, []);

  const retry = useCallback(async () => {
    const question = lastQuestionRef.current;
    if (!question || pendingRef.current) return;
    setMessages((current) => {
      const last = current[current.length - 1];
      if (last?.role === "error") return current.slice(0, -1);
      return current;
    });
    await ask(question, { keepUserMessage: true });
  }, [ask]);

  const value = useMemo<ChatContextValue>(
    () => ({
      messages,
      pending,
      open,
      mode,
      openChat,
      closeChat,
      ask,
      retry,
      receipts,
      saveReceipt,
    }),
    [ask, closeChat, messages, mode, open, openChat, pending, receipts, retry, saveReceipt],
  );

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

export function useChat(): ChatContextValue {
  const value = useContext(ChatContext);
  if (!value) throw new Error("ChatProvider is required");
  return value;
}
