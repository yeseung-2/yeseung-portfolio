import {
  ChatClientError,
  isChatStatus,
  type ChatClient,
  type ChatResponse,
} from "@/lib/chat/types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseChatResponse(value: unknown): ChatResponse {
  if (!isRecord(value)) throw new ChatClientError("invalid");
  if (typeof value.request_id !== "string" || value.request_id.trim().length === 0) {
    throw new ChatClientError("invalid");
  }
  if (typeof value.status !== "string" || !isChatStatus(value.status)) {
    throw new ChatClientError("invalid");
  }
  if (typeof value.answer !== "string") throw new ChatClientError("invalid");
  if (!Array.isArray(value.citations) || value.citations.some((item) => typeof item !== "string")) {
    throw new ChatClientError("invalid");
  }
  return {
    request_id: value.request_id,
    status: value.status,
    answer: value.answer,
    citations: value.citations,
  };
}

export const apiChatClient: ChatClient = {
  mode: "live",
  async ask(question, signal) {
    let response: Response;
    try {
      response = await fetch("/backend/api/v1/chat", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ question }),
        signal,
      });
    } catch (error) {
      if (signal.aborted) throw error;
      throw new ChatClientError("network");
    }
    if (response.status === 429) throw new ChatClientError("limited");
    if (!response.ok) throw new ChatClientError("network");
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      throw new ChatClientError("invalid");
    }
    return parseChatResponse(payload);
  },
};
