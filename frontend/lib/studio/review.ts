/** Local review workspace: labels, row types, and the local admin request helper. */

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export const FILTERS = [
  { id: "all", label: "전체" },
  { id: "unreviewed", label: "미검수" },
  { id: "reviewed", label: "검수 완료" },
  { id: "pii", label: "개인정보 확인 필요" },
  { id: "relations", label: "관계 확인 필요" },
  { id: "held", label: "보류 및 제외" },
] as const;

export const REASONS: Record<string, string> = {
  publication_category_confirmation: "공개 범주 확인",
  third_party_anonymization_review: "제3자 익명화 확인",
  pii_removal_required: "개인정보 제거",
  relation_verification: "관계 확인",
};

export const DECISIONS: Record<string, string> = {
  confirm_publication_categories: "공개 범주 확인",
  attest_third_party_anonymization: "제3자 익명화 확인",
  approve_pii_removal: "개인정보 제거본 승인",
  approve_display_publication: "표시 게시 승인",
  complete_source_review: "원천 검수 완료",
  keep_private_exclude_cloud: "클라우드 제외 유지",
  verify_relations: "관계 검증",
};

export const STATUS_LABELS: Record<string, string> = {
  source_reviewed: "원천 검수 완료",
  review_pending: "검수 보류",
  draft: "초안",
  hold: "보류",
  approve: "승인",
  approved: "승인",
  exclude: "제외",
  excluded: "제외",
};

export const WITHHELD_LABELS: Record<string, string> = {
  cloud_excluded: "클라우드 이전 제외",
  display_sensitive: "표시 전용 민감정보",
};

export type Row = {
  document_id: string;
  title: string;
  document_type: string;
  legacy_approval: string | null;
  review_status: string | null;
  additional_checks: string[];
  restricted_pattern_codes: string[];
  disposition: string | null;
  publication_ready: boolean;
  required_decisions: string[];
};

export type Relation = {
  relation_type: string;
  source_id: string;
  target_id: string;
  status: string;
  basis: string | null;
  basis_withheld: boolean;
};

export type Detail = Row & {
  admin_publication_approval: null;
  review_body: string | null;
  body_withheld: string | null;
  cleanup_before?: string | null;
  cleanup_after?: string | null;
  publication_category_candidates: string[];
  publication_categories_confirmed?: boolean;
  third_party_review_required: boolean;
  relations: Relation[];
  rag_eligible: boolean;
  regex_is_not_complete: boolean;
  accepted_decisions: string[];
  review_reasons: string[];
};

export type Summary = {
  total: number;
  unreviewed: number;
  approved: number;
  held: number;
  excluded: number;
};

export function statusLabel(value: string | null | undefined, empty: string) {
  if (!value) return empty;
  return STATUS_LABELS[value] ?? value;
}

export function summarize(documents: Row[]): Summary {
  const summary: Summary = { total: documents.length, unreviewed: 0, approved: 0, held: 0, excluded: 0 };
  for (const row of documents) {
    if (row.disposition === "approve") summary.approved += 1;
    else if (row.disposition === "hold") summary.held += 1;
    else if (row.disposition === "exclude") summary.excluded += 1;
    else summary.unreviewed += 1;
  }
  return summary;
}

export function matchesQuery(row: Row, query: string) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return row.document_id.toLowerCase().includes(needle) || row.title.toLowerCase().includes(needle);
}

export async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}
