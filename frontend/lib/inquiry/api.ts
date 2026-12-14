export const MAX_INQUIRY_LENGTH = 2000;

export type InquiryReceipt = { id: string; token: string };
export type InquiryStatus = "open" | "in_progress" | "answered" | "closed";
export type VisitorInquiry = {
  id: string;
  content: string;
  status: InquiryStatus;
  created_at: string;
  answer: string | null;
  answered_at: string | null;
};

export const INQUIRY_STATUS_LABELS: Record<InquiryStatus, string> = {
  open: "접수",
  in_progress: "확인 중",
  answered: "답변 완료",
  closed: "종료",
};

const MESSAGES: Record<number, string> = {
  404: "문의 번호 또는 조회 토큰이 맞지 않습니다.",
  422: "입력 내용을 확인해 주세요.",
  429: "요청이 많습니다. 잠시 뒤 다시 시도해 주세요.",
  503: "지금은 문의를 처리할 수 없습니다. 잠시 뒤 다시 시도해 주세요.",
};

async function post<T>(path: string, body: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/backend/api/v1${path}`, {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new Error("연결을 확인한 뒤 다시 시도해 주세요.");
  }
  if (!response.ok) throw new Error(MESSAGES[response.status] ?? "요청을 처리하지 못했습니다.");
  return (await response.json()) as T;
}

export function createInquiry(content: string, aiStatus: "partial" | "insufficient_evidence") {
  return post<InquiryReceipt>("/inquiries", { content, ai_status: aiStatus, consent: true });
}

export function lookupInquiry(id: string, token: string) {
  return post<VisitorInquiry>("/inquiries/lookup", { id: id.trim(), token: token.trim() });
}
