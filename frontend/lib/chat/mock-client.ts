import {
  CHAT_STATUSES,
  ChatClientError,
  type ChatClient,
  type ChatResponse,
  type ChatStatus,
} from "@/lib/chat/types";

const MOCK_ANSWERS: Record<ChatStatus, string> = {
  answered:
    "개발용 모의 응답입니다. 지식 베이스를 검색하지 않았고, 개인 경험이나 프로젝트 성과를 답하지 않습니다.",
  partial:
    "개발용 모의 응답입니다. 일부만 답하는 상태를 보여 주며, 확인된 사실이나 출처는 포함하지 않습니다.",
  insufficient_evidence:
    "개발용 모의 응답입니다. 근거가 부족해 답하지 않는 상태를 보여 줍니다.",
  clarification_required:
    "개발용 모의 응답입니다. 질문을 더 구체적으로 적어 달라는 상태를 보여 줍니다.",
  restricted:
    "개발용 모의 응답입니다. 비공개 정보 요청을 거절하는 상태를 보여 줍니다.",
  unrelated:
    "개발용 모의 응답입니다. 포트폴리오와 연결되지 않은 질문으로 처리하는 상태를 보여 줍니다.",
};

export const MOCK_SUGGESTIONS: { label: string; question: string }[] = [
  { label: "답변", question: "모의 상태: answered" },
  { label: "일부 답변", question: "모의 상태: partial" },
  { label: "근거 부족", question: "모의 상태: insufficient_evidence" },
  { label: "추가 확인", question: "모의 상태: clarification_required" },
  { label: "제한", question: "모의 상태: restricted" },
  { label: "범위 밖", question: "모의 상태: unrelated" },
  { label: "네트워크 오류", question: "모의 상태: network" },
  { label: "시간 초과", question: "모의 상태: timeout" },
  { label: "형식 오류", question: "모의 상태: invalid" },
];

function mockStatus(question: string): ChatStatus | "network" | "timeout" | "invalid" {
  const marker = "모의 상태:";
  const trimmed = question.trim();
  if (!trimmed.startsWith(marker)) return "answered";
  const value = trimmed.slice(marker.length).trim();
  if (value === "network" || value === "timeout" || value === "invalid") return value;
  if ((CHAT_STATUSES as readonly string[]).includes(value)) return value as ChatStatus;
  return "answered";
}

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(signal.reason);
      return;
    }
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(signal.reason);
      },
      { once: true },
    );
  });
}

export const mockChatClient: ChatClient = {
  mode: "mock",
  async ask(question, signal) {
    const status = mockStatus(question);
    if (status === "network") {
      throw new TypeError("Failed to fetch");
    }
    if (status === "invalid") {
      throw new ChatClientError("invalid");
    }
    if (status === "timeout") {
      await delay(60_000, signal);
      throw new DOMException("Timeout", "TimeoutError");
    }
    await delay(280, signal);
    const response: ChatResponse = {
      request_id: `mock-${crypto.randomUUID()}`,
      status,
      answer: MOCK_ANSWERS[status],
      citations: [],
    };
    return response;
  },
};
