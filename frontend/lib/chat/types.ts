export const CHAT_STATUSES = [
  "answered",
  "partial",
  "insufficient_evidence",
  "clarification_required",
  "restricted",
  "unrelated",
] as const;

export type ChatStatus = (typeof CHAT_STATUSES)[number];

export type ChatResponse = {
  request_id: string;
  status: ChatStatus;
  answer: string;
  citations: string[];
};

export type ChatClient = {
  mode: "mock" | "live";
  ask(question: string, signal: AbortSignal): Promise<ChatResponse>;
};

export class ChatClientError extends Error {
  readonly kind: "network" | "invalid" | "limited";

  constructor(kind: "network" | "invalid" | "limited") {
    super(kind);
    this.name = "ChatClientError";
    this.kind = kind;
  }
}

export const CHAT_STATUS_LABELS: Record<ChatStatus, string> = {
  answered: "답변",
  partial: "일부 답변",
  insufficient_evidence: "근거 부족",
  clarification_required: "추가 확인 필요",
  restricted: "제한",
  unrelated: "범위 밖",
};

// Questions only. They do not claim an experience, so they fit any published set.
export const SUGGESTED_QUESTIONS = [
  "어떤 활동과 프로젝트를 했나요?",
  "문제를 어떻게 정의하고 해결했나요?",
  "팀에서 맡은 역할은 무엇이었나요?",
] as const;

export const MAX_QUESTION_LENGTH = 2000;
// The first question after a server start also loads BGE-M3, about 8 seconds.
export const CHAT_TIMEOUT_MS = 30_000;

export function validateQuestion(value: string): string | null {
  const question = value.trim();
  if (!question) return "질문을 입력해 주세요.";
  if (question.length > MAX_QUESTION_LENGTH) {
    return `질문은 ${MAX_QUESTION_LENGTH}자 이하로 입력해 주세요.`;
  }
  return null;
}

export function isChatStatus(value: string): value is ChatStatus {
  return (CHAT_STATUSES as readonly string[]).includes(value);
}
