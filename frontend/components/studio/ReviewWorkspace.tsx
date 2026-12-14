"use client";

import { useCallback, useEffect, useId, useState, type KeyboardEvent } from "react";

import { SafeMarkdown } from "@/components/content/SafeMarkdown";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

const FILTERS = [
  { id: "all", label: "전체" },
  { id: "unreviewed", label: "미검수" },
  { id: "reviewed", label: "검수 완료" },
  { id: "pii", label: "개인정보 확인 필요" },
  { id: "relations", label: "관계 확인 필요" },
  { id: "held", label: "보류 및 제외" },
] as const;

const REASONS: Record<string, string> = {
  publication_category_confirmation: "공개 범주 확인",
  third_party_anonymization_review: "제3자 익명화 확인",
  pii_removal_required: "개인정보 제거",
  relation_verification: "관계 확인",
};

const DECISIONS: Record<string, string> = {
  confirm_publication_categories: "공개 범주 확인",
  attest_third_party_anonymization: "제3자 익명화 확인",
  approve_pii_removal: "개인정보 제거본 승인",
  approve_display_publication: "표시 게시 승인",
  complete_source_review: "원천 검수 완료",
  keep_private_exclude_cloud: "클라우드 제외 유지",
  verify_relations: "관계 검증",
};

const STATUS_LABELS: Record<string, string> = {
  source_reviewed: "원천 검수 완료",
  review_pending: "검수 보류",
  draft: "초안",
  hold: "보류",
  approve: "승인",
  approved: "승인",
  exclude: "제외",
  excluded: "제외",
};

const WITHHELD_LABELS: Record<string, string> = {
  cloud_excluded: "클라우드 이전 제외",
  display_sensitive: "표시 전용 민감정보",
};

type Row = {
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

type Relation = {
  relation_type: string;
  source_id: string;
  target_id: string;
  status: string;
  basis: string | null;
  basis_withheld: boolean;
};

type Detail = Row & {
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

type Summary = {
  total: number;
  unreviewed: number;
  approved: number;
  held: number;
  excluded: number;
};

function statusLabel(value: string | null | undefined, empty: string) {
  if (!value) return empty;
  return STATUS_LABELS[value] ?? value;
}

function summarize(documents: Row[]): Summary {
  const summary: Summary = { total: documents.length, unreviewed: 0, approved: 0, held: 0, excluded: 0 };
  for (const row of documents) {
    if (row.disposition === "approve") summary.approved += 1;
    else if (row.disposition === "hold") summary.held += 1;
    else if (row.disposition === "exclude") summary.excluded += 1;
    else summary.unreviewed += 1;
  }
  return summary;
}

function matchesQuery(row: Row, query: string) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return row.document_id.toLowerCase().includes(needle) || row.title.toLowerCase().includes(needle);
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

export function ReviewWorkspace() {
  const listId = useId();
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["id"]>("all");
  const [documentType, setDocumentType] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [types, setTypes] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [checked, setChecked] = useState<string[]>([]);
  const [showSource, setShowSource] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const loadList = useCallback(async () => {
    const params = new URLSearchParams({ review_filter: filter });
    if (documentType) params.set("document_type", documentType);
    const filtered = await readJson<{ documents: Row[] }>(`/local-admin/review/documents?${params}`);
    const allDocuments =
      filter === "all" && !documentType
        ? filtered.documents
        : (await readJson<{ documents: Row[] }>("/local-admin/review/documents?review_filter=all")).documents;
    return {
      documents: filtered.documents,
      summary: summarize(allDocuments),
      types: Array.from(new Set(allDocuments.map((row) => row.document_type))).sort(),
    };
  }, [documentType, filter]);

  useEffect(() => {
    let cancelled = false;
    void loadList()
      .then((payload) => {
        if (cancelled) return;
        setRows(payload.documents);
        setSummary(payload.summary);
        setTypes(payload.types);
        setError("");
      })
      .catch(() => {
        if (!cancelled) {
          setError("검수 API에 연결하지 못했습니다. 로컬 서버가 127.0.0.1에 떠 있는지 확인하세요.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [loadList]);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    void readJson<Detail>(`/local-admin/review/documents/${selected}`)
      .then((payload) => {
        if (cancelled) return;
        setDetail(payload);
        setChecked(payload.accepted_decisions);
        setShowSource(false);
      })
      .catch(() => {
        if (!cancelled) setError("문서를 불러오지 못했습니다.");
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const visible = selected && detail?.document_id === selected ? detail : null;
  const shown = rows.filter((row) => matchesQuery(row, query));
  const selectedIndex = shown.findIndex((row) => row.document_id === selected);
  const blocked = visible
    ? visible.review_reasons.some((reason) => reason === "private" || reason === "review_pending")
    : false;
  const approveReady =
    !!visible && !blocked && visible.required_decisions.every((decision) => checked.includes(decision));
  const reviewedCount = summary ? summary.total - summary.unreviewed : 0;
  const progress = summary && summary.total > 0 ? Math.round((reviewedCount / summary.total) * 100) : 0;

  async function createManifest() {
    setMessage("");
    setError("");
    try {
      const result = await readJson<{ approved_rag: number }>("/local-admin/review/manifest", {
        method: "POST",
      });
      setMessage(`승인 기록 파일을 이 기기에 저장했습니다. RAG 승인 ${result.approved_rag}건.`);
    } catch {
      setError("모든 문서의 승인, 보류, 제외가 끝나기 전에는 승인 기록 파일을 만들지 않습니다.");
    }
  }

  async function save(disposition: "approve" | "hold" | "exclude", advance: "stay" | "next-unreviewed" = "stay") {
    if (!visible) return;
    const currentId = visible.document_id;
    const queue = shown;
    setMessage("");
    setError("");
    try {
      await readJson(`/local-admin/review/documents/${currentId}`, {
        method: "PUT",
        body: JSON.stringify({
          disposition,
          accepted_decisions: disposition === "approve" ? checked : [],
        }),
      });
    } catch {
      setError("이 결정으로는 저장할 수 없습니다.");
      return;
    }
    try {
      const payload = await loadList();
      setRows(payload.documents);
      setSummary(payload.summary);
      setTypes(payload.types);
      if (advance === "next-unreviewed") {
        const index = queue.findIndex((row) => row.document_id === currentId);
        const next = [...queue.slice(index + 1), ...queue.slice(0, Math.max(index, 0))].find(
          (row) => row.document_id !== currentId && row.disposition == null,
        );
        if (next) {
          setSelected(next.document_id);
        } else {
          const refreshed = await readJson<Detail>(`/local-admin/review/documents/${currentId}`);
          setDetail(refreshed);
          setChecked(refreshed.accepted_decisions);
        }
      } else {
        const refreshed = await readJson<Detail>(`/local-admin/review/documents/${currentId}`);
        setDetail(refreshed);
        setChecked(refreshed.accepted_decisions);
      }
      setMessage("검수 기록을 이 기기에 저장했습니다.");
    } catch {
      setError("저장은 되었으나 목록을 다시 읽지 못했습니다.");
    }
  }

  function move(offset: number) {
    if (shown.length === 0) return;
    const index = selectedIndex < 0 ? 0 : selectedIndex;
    const nextIndex = Math.min(shown.length - 1, Math.max(0, index + offset));
    setSelected(shown[nextIndex]?.document_id ?? null);
  }

  function onListKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (shown.length === 0) return;
    const index = Math.max(0, shown.findIndex((row) => row.document_id === selected));
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setSelected(shown[Math.min(shown.length - 1, index + 1)]?.document_id ?? null);
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setSelected(shown[Math.max(0, index - 1)]?.document_id ?? null);
    }
  }

  return (
    <main lang="ko" className="mx-auto flex h-dvh max-w-6xl flex-col overflow-hidden bg-paper text-ink">
      <header className="flex shrink-0 flex-col gap-3 border-b border-line px-4 py-4 md:px-6">
        <div className="flex flex-col gap-2 md:flex-row md:items-start md:justify-between">
          <div>
            <p className="text-xs font-medium tracking-wide text-link">Yeseung Studio</p>
            <h1 className="text-2xl font-semibold">지식 검수</h1>
            <p className="mt-1 max-w-3xl text-sm text-muted">
              기존 승인 기록은 유지됩니다. 아래 항목만 문서별로 확인합니다. 정규식 결과는 개인정보 보호가
              끝났다는 뜻이 아닙니다.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void createManifest()}
            className="btn btn-accent"
          >
            승인 기록 파일 생성
          </button>
        </div>
        <div>
          <p className="text-sm">
            전체 {summary?.total ?? "…"} · 미검수 {summary?.unreviewed ?? "…"} · 승인 {summary?.approved ?? "…"} ·
            보류 {summary?.held ?? "…"} · 제외 {summary?.excluded ?? "…"}
          </p>
          <div
            className="mt-2 h-1.5 overflow-hidden rounded bg-line"
            role="progressbar"
            aria-label="검수 진행률"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
          >
            <div className="h-full bg-accent" style={{ width: `${progress}%` }} />
          </div>
          <p className="mt-1 text-xs text-muted">진행률 {progress}%</p>
        </div>
        <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
          <div role="toolbar" aria-label="검수 필터" className="flex flex-wrap gap-2">
            {FILTERS.map((item) => (
              <button
                key={item.id}
                type="button"
                aria-pressed={filter === item.id}
                onClick={() => setFilter(item.id)}
                className="tab"
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <label className="text-sm">
              검색
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="문서 ID 또는 제목"
                aria-label="문서 ID 또는 제목 검색"
                className="field ml-2"
              />
            </label>
            <label className="text-sm">
              문서 유형
              <select
                value={documentType}
                onChange={(event) => setDocumentType(event.target.value)}
                className="field ml-2"
              >
                <option value="">전체 유형</option>
                {types.map((type) => (
                  <option key={type} value={type}>
                    {type}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        {message ? <p className="text-sm text-link">{message}</p> : null}
      </header>

      <div className="grid grid-cols-1 min-h-0 flex-1 grid-rows-[minmax(0,38%)_minmax(0,1fr)] md:grid-cols-[300px_minmax(0,1fr)] md:grid-rows-1">
        <div
          id={listId}
          role="listbox"
          aria-label="문서 목록"
          tabIndex={0}
          onKeyDown={onListKeyDown}
          className="min-h-0 overflow-y-auto border-b border-line md:border-r md:border-b-0"
        >
          {shown.length === 0 ? <p className="px-3 py-4 text-sm text-muted">검색 결과가 없습니다.</p> : null}
          {shown.map((row) => (
            <button
              key={row.document_id}
              type="button"
              role="option"
              aria-selected={selected === row.document_id}
              onClick={() => setSelected(row.document_id)}
              className={`block w-full border-b border-neutral-100 px-3 py-3 text-left ${
                selected === row.document_id ? "bg-surface" : "bg-paper"
              }`}
            >
              <span className="block font-mono text-xs text-muted">{row.document_id}</span>
              <span className="block text-sm font-medium">{row.title}</span>
              <span className="mt-1 block text-xs text-muted">
                {row.document_type}
                {row.additional_checks.length > 0 ? " · 추가 확인" : ""}
                {" · "}
                {statusLabel(row.disposition, "미검수")}
              </span>
            </button>
          ))}
        </div>

        <section aria-live="polite" className="flex min-h-0 min-w-0 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 md:px-6">
            {visible ? (
              <article className="flex flex-col gap-4">
                <div>
                  <h2 className="text-base font-semibold">{visible.title}</h2>
                  <p className="mt-1 font-mono text-sm text-muted">
                    {visible.document_id} · {visible.document_type}
                  </p>
                </div>
                <dl className="grid gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="text-muted">기존 승인</dt>
                    <dd>{visible.legacy_approval ?? "없음"}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">검수 상태</dt>
                    <dd>{statusLabel(visible.review_status, "없음")}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">이번 검수</dt>
                    <dd>{statusLabel(visible.disposition, "미검수")}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">신규 발행 승인</dt>
                    <dd>{visible.admin_publication_approval ?? "아직 없음"}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">현재 발행 게이트</dt>
                    <dd>{visible.rag_eligible ? "충족" : "추가 확인 전"}</dd>
                  </div>
                </dl>
                <div>
                  <h3 className="text-sm font-medium">추가 확인</h3>
                  {visible.additional_checks.length === 0 ? (
                    <p className="text-sm text-muted">이 문서는 신규 검색 승인 대상이 아닙니다.</p>
                  ) : (
                    <ul className="mt-1 list-disc pl-5 text-sm">
                      {visible.additional_checks.map((item) => (
                        <li key={item}>{REASONS[item] ?? item}</li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <h3 className="text-sm font-medium">확정된 공개 범주</h3>
                  <p className="text-sm">
                    {visible.publication_categories_confirmed
                      ? visible.publication_category_candidates.join(", ") || "확정된 범주 없음"
                      : "아직 확정되지 않았습니다."}
                  </p>
                </div>
                <div>
                  <h3 className="text-sm font-medium">공개 범주 후보</h3>
                  <p className="text-sm">{visible.publication_category_candidates.join(", ") || "없음"}</p>
                </div>
                {visible.cleanup_before && visible.cleanup_after ? (
                  <div>
                    <h3 className="text-sm font-medium">민감정보 제거 비교</h3>
                    <p className="text-sm text-muted">이 비교는 로컬 검수 화면에만 표시됩니다.</p>
                    <div className="mt-2 grid grid-cols-1 gap-3 md:grid-cols-2">
                      <pre className="overflow-auto whitespace-pre-wrap rounded-md border border-line p-3 text-sm">
                        {visible.cleanup_before}
                      </pre>
                      <pre className="overflow-auto whitespace-pre-wrap rounded-md border border-line p-3 text-sm">
                        {visible.cleanup_after}
                      </pre>
                    </div>
                  </div>
                ) : null}
                <div>
                  <h3 className="text-sm font-medium">개인정보 검사</h3>
                  <p className="text-sm">
                    {visible.restricted_pattern_codes.join(", ") || "패턴 없음"}
                    {visible.regex_is_not_complete ? " · 정규식만으로 완료로 보지 않습니다." : ""}
                  </p>
                </div>
                <div>
                  <h3 className="text-sm font-medium">제3자 정보</h3>
                  <p className="text-sm">
                    {visible.third_party_review_required
                      ? "익명화 확인은 자동으로 선택되지 않습니다."
                      : "추가 선언 항목 없음"}
                  </p>
                </div>
                <div>
                  <div className="flex items-center justify-between gap-3">
                    <h3 className="text-sm font-medium">본문</h3>
                    {visible.review_body ? (
                      <button
                        type="button"
                        onClick={() => setShowSource((current) => !current)}
                        className="text-sm text-link"
                      >
                        {showSource ? "읽기 보기" : "원문 보기"}
                      </button>
                    ) : null}
                  </div>
                  {visible.body_withheld ? (
                    <p className="text-sm text-muted">
                      본문을 화면에 두지 않습니다. ({WITHHELD_LABELS[visible.body_withheld] ?? visible.body_withheld})
                    </p>
                  ) : showSource ? (
                    <pre className="mt-2 overflow-auto whitespace-pre-wrap rounded-md border border-line p-3 text-sm">
                      {visible.review_body}
                    </pre>
                  ) : (
                    <div className="mt-2 rounded-md border border-line p-3">
                      <SafeMarkdown source={visible.review_body ?? ""} />
                    </div>
                  )}
                </div>
                <div>
                  <h3 className="text-sm font-medium">관계</h3>
                  <ul className="mt-1 flex flex-col gap-2 text-sm">
                    {visible.relations.map((relation) => (
                      <li key={`${relation.source_id}-${relation.relation_type}-${relation.target_id}`}>
                        <span className="font-mono">
                          {relation.source_id} {relation.relation_type} {relation.target_id}
                        </span>
                        <span className="text-muted"> · {statusLabel(relation.status, "상태 없음")}</span>
                        <span className="block text-ink">
                          {relation.basis_withheld ? "근거는 표시하지 않습니다." : relation.basis}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
                <fieldset className="flex flex-col gap-2 pb-2">
                  <legend className="text-sm font-medium">이번 검수에서 확인한 항목</legend>
                  {visible.required_decisions.map((decision) => (
                    <label key={decision} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={checked.includes(decision)}
                        onChange={() =>
                          setChecked((current) =>
                            current.includes(decision)
                              ? current.filter((item) => item !== decision)
                              : [...current, decision],
                          )
                        }
                      />
                      {DECISIONS[decision] ?? decision}
                    </label>
                  ))}
                </fieldset>
              </article>
            ) : (
              <p className="text-sm text-muted">문서를 선택하면 추가 확인 항목과 본문이 표시됩니다.</p>
            )}
          </div>
          {visible ? (
            <div className="shrink-0 border-t border-line bg-paper px-4 py-3 md:px-6">
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={selectedIndex <= 0}
                  onClick={() => move(-1)}
                  className="btn"
                >
                  이전 문서
                </button>
                <button
                  type="button"
                  disabled={selectedIndex < 0 || selectedIndex >= shown.length - 1}
                  onClick={() => move(1)}
                  className="btn"
                >
                  다음 문서
                </button>
                <button
                  type="button"
                  disabled={!approveReady}
                  onClick={() => void save("approve", "next-unreviewed")}
                  className="btn btn-primary"
                >
                  승인하고 다음 미검수
                </button>
                <button
                  type="button"
                  disabled={!approveReady}
                  onClick={() => void save("approve")}
                  className="btn btn-accent"
                >
                  승인
                </button>
                <button
                  type="button"
                  onClick={() => void save("hold")}
                  className="btn"
                >
                  보류
                </button>
                <button
                  type="button"
                  onClick={() => void save("exclude")}
                  className="btn"
                >
                  제외
                </button>
              </div>
            </div>
          ) : null}
        </section>
      </div>
    </main>
  );
}
