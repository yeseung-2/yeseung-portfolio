"use client";

import { useCallback, useEffect, useId, useState, type KeyboardEvent } from "react";

import { ReviewActions } from "@/components/studio/review/ReviewActions";
import { ReviewDocumentDetail } from "@/components/studio/review/ReviewDocumentDetail";
import { ReviewDocumentList } from "@/components/studio/review/ReviewDocumentList";

import {
  FILTERS,
  summarize,
  matchesQuery,
  readJson,
  type Row,
  type Detail,
  type Summary,
} from "@/lib/studio/review";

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

  const applyList = useCallback((payload: Awaited<ReturnType<typeof loadList>>) => {
    setRows(payload.documents);
    setSummary(payload.summary);
    setTypes(payload.types);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void loadList()
      .then((payload) => {
        if (cancelled) return;
        applyList(payload);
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
  }, [applyList, loadList]);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    void readJson<Detail>(`/local-admin/review/documents/${selected}`)
      .then((payload) => {
        if (cancelled) return;
        setDetail(payload);
        setChecked(payload.accepted_decisions);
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
      applyList(await loadList());
      const index = queue.findIndex((row) => row.document_id === currentId);
      const next =
        advance === "next-unreviewed"
          ? [...queue.slice(index + 1), ...queue.slice(0, Math.max(index, 0))].find(
              (row) => row.document_id !== currentId && row.disposition == null,
            )
          : undefined;
      if (next) {
        setSelected(next.document_id);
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
          <ReviewDocumentList rows={shown} selected={selected} onSelect={setSelected} />
        </div>

        <section aria-live="polite" className="flex min-h-0 min-w-0 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 md:px-6">
            {visible ? (
              <ReviewDocumentDetail
                key={visible.document_id}
                visible={visible}
                checked={checked}
                onToggle={(decision) =>
                  setChecked((current) =>
                    current.includes(decision) ? current.filter((item) => item !== decision) : [...current, decision],
                  )
                }
              />
            ) : (
              <p className="text-sm text-muted">문서를 선택하면 추가 확인 항목과 본문이 표시됩니다.</p>
            )}
          </div>
          {visible ? (
            <div className="shrink-0 border-t border-line bg-paper px-4 py-3 md:px-6">
              <ReviewActions
                canPrevious={selectedIndex > 0}
                canNext={selectedIndex >= 0 && selectedIndex < shown.length - 1}
                approveReady={approveReady}
                onMove={move}
                onSave={(disposition, advance) => void save(disposition, advance)}
              />
            </div>
          ) : null}
        </section>
      </div>
    </main>
  );
}
