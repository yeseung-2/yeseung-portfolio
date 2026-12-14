"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { StatusMark } from "@/components/studio/StatusMark";
import { adminRequest } from "@/lib/studio/api";

type Row = {
  id: string;
  type: string;
  title: string;
  review_status: string | null;
  legacy_approval: string | null;
  disposition: string | null;
  publication_categories: string[];
  category_candidates: string[];
  third_party_confirmed: boolean;
  errors: string[];
  ready: boolean;
  batch_blocked: string | null;
  published: boolean;
  unchanged: boolean;
  storage_version: number;
};

type Result = { id: string; status: "published" | "unchanged" | "failed"; embedded?: boolean; errors: string[] };
type Filter = "todo" | "ready" | "published" | "blocked" | "all";

const GROUP_SIZE = 8;
const FILTERS: { id: Filter; label: string }[] = [
  { id: "todo", label: "검수 필요" },
  { id: "ready", label: "게시 가능" },
  { id: "published", label: "게시됨" },
  { id: "blocked", label: "보류·제외" },
  { id: "all", label: "전체" },
];

function selectable(row: Row) {
  return row.ready && !row.unchanged;
}

function group(row: Row): Filter {
  if (row.published && row.unchanged) return "published";
  if (row.ready) return "ready";
  if (row.batch_blocked === "batch_excluded" || row.batch_blocked === "review_pending") return "blocked";
  if (row.disposition === "hold" || row.disposition === "exclude") return "blocked";
  return "todo";
}

function ReviewForm({ row, onSaved }: { row: Row; onSaved: () => Promise<void> }) {
  const { csrf } = useAdmin();
  const [body, setBody] = useState<string | null>(null);
  const [categories, setCategories] = useState(row.publication_categories);
  const [thirdParty, setThirdParty] = useState(row.third_party_confirmed);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const options = [...new Set([...row.category_candidates, ...row.publication_categories])];

  useEffect(() => {
    let cancelled = false;
    adminRequest<{ body: string }>(`/api/v1/admin/knowledge/${row.id}`, csrf)
      .then((document) => {
        if (!cancelled) setBody(document.body);
      })
      .catch(() => {
        if (!cancelled) setError("본문을 읽지 못했습니다.");
      });
    return () => {
      cancelled = true;
    };
  }, [csrf, row.id]);

  async function save(disposition: "approve" | "hold") {
    setPending(true);
    setError("");
    try {
      await adminRequest(`/api/v1/admin/knowledge/${row.id}/review`, csrf, {
        method: "PUT",
        body: JSON.stringify({
          publication_categories: categories,
          third_party_confirmed: thirdParty,
          disposition,
          storage_version: row.storage_version,
        }),
      });
      await onSaved();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "review_failed");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mt-3 rounded-md border border-line p-4">
      <div className="max-h-96 overflow-auto text-sm">{body === null ? "불러오는 중" : <SafeMarkdown source={body} />}</div>
      <fieldset className="mt-4 text-sm">
        <legend className="font-semibold">공개 범주 후보</legend>
        {options.map((category) => (
          <label key={category} className="mt-1 flex items-center gap-2">
            <input
              type="checkbox"
              checked={categories.includes(category)}
              onChange={(event) =>
                setCategories((current) =>
                  event.target.checked ? [...current, category] : current.filter((item) => item !== category),
                )
              }
            />
            {category}
          </label>
        ))}
      </fieldset>
      <label className="mt-3 flex items-center gap-2 text-sm">
        <input type="checkbox" checked={thirdParty} onChange={(event) => setThirdParty(event.target.checked)} />
        제3자 정보가 없거나 익명화된 것을 본문에서 확인했습니다
      </label>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={pending || body === null || !thirdParty || categories.length === 0}
          onClick={() => void save("approve")}
          className="btn btn-primary"
        >
          게시 승인 저장
        </button>
        <button type="button" disabled={pending} onClick={() => void save("hold")} className="btn">
          보류
        </button>
        <Link href={`/studio/knowledge/${row.id}`} className="text-sm text-link">
          편집기에서 열기
        </Link>
      </div>
      {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
    </div>
  );
}

export function PublishWorkspace() {
  const { csrf } = useAdmin();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [filter, setFilter] = useState<Filter>("todo");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [results, setResults] = useState<Result[]>([]);
  const [total, setTotal] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const payload = await adminRequest<{ documents: Row[] }>("/api/v1/admin/knowledge/review", csrf);
      setRows(payload.documents);
      const ready = new Set(payload.documents.filter(selectable).map((row) => row.id));
      setSelected((current) => current.filter((id) => ready.has(id)));
      setError("");
    } catch {
      setError("문서를 읽지 못했습니다.");
    }
  }, [csrf]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state is set after the request resolves
    void load();
  }, [load]);

  async function publish(ids: string[]) {
    setRunning(true);
    setTotal(ids.length);
    setResults([]);
    for (let start = 0; start < ids.length; start += GROUP_SIZE) {
      const part = ids.slice(start, start + GROUP_SIZE);
      let finished: Result[];
      try {
        const payload = await adminRequest<{ results: Result[] }>("/api/v1/admin/knowledge/publish-batch", csrf, {
          method: "POST",
          body: JSON.stringify({ document_ids: part }),
        });
        finished = payload.results;
      } catch (caught) {
        const code = caught instanceof Error ? caught.message : "publish_failed";
        finished = part.map((id) => ({ id, status: "failed", errors: [code] }));
      }
      setResults((current) => [...current, ...finished]);
    }
    await load();
    setRunning(false);
  }

  const needle = query.trim().toLowerCase();
  const visible = (rows ?? []).filter(
    (row) => (filter === "all" || group(row) === filter) && `${row.id} ${row.title}`.toLowerCase().includes(needle),
  );
  const choices = visible.filter(selectable).map((row) => row.id);
  const failed = results.filter((result) => result.status === "failed");

  return (
    <div className="max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">검수·게시</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted">
        문서마다 본문을 확인하고 승인을 저장해 주세요. 승인한 문서만 선택해 게시할 수 있고, 기존 검색 데이터 연결과 임베딩은 게시할 때 함께 처리합니다.
      </p>
      <div className="sticky top-[5.5rem] z-20 bg-paper py-4 lg:top-0">
      <div className="flex flex-wrap gap-1">
        {FILTERS.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={filter === item.id}
            onClick={() => setFilter(item.id)}
            className="tab"
          >
            {item.label} {(rows ?? []).filter((row) => item.id === "all" || group(row) === item.id).length}
          </button>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="ID 또는 제목"
          aria-label="검수 문서 검색"
          className="field w-full md:mr-auto md:w-64"
        />
        <button
          type="button"
          disabled={running || choices.length === 0}
          onClick={() => setSelected((current) => [...new Set([...current, ...choices])])}
          className="btn"
        >
          보이는 승인 문서 모두 선택
        </button>
        <button
          type="button"
          disabled={running || selected.length === 0}
          onClick={() => void publish(selected)}
          className="btn btn-primary"
        >
          선택한 {selected.length}개 게시
        </button>
        {failed.length > 0 && !running ? (
          <button type="button" onClick={() => void publish(failed.map((item) => item.id))} className="btn btn-danger">
            실패한 {failed.length}개 다시 시도
          </button>
        ) : null}
      </div>
      </div>
      {total > 0 ? (
        <div className="mt-4 text-sm" role="status">
          <progress className="w-full" max={total} value={results.length} />
          <p>
            {running ? "게시 중" : "완료"} {results.length}/{total} · 성공 {results.length - failed.length} · 실패 {failed.length} · 변경 없음{" "}
            {results.filter((item) => item.status === "unchanged").length}
          </p>
          <ul className="mt-1 text-danger">
            {failed.map((item) => (
              <li key={item.id}>
                {item.id}: {item.errors.join(", ")}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
      <ul className="mt-6 divide-y divide-line border-y border-line">
        {visible.map((row) => (
          <li key={row.id} className="py-3">
            <div className="flex items-start gap-3">
              <input
                type="checkbox"
                aria-label={`${row.id} 선택`}
                disabled={running || !selectable(row)}
                checked={selected.includes(row.id)}
                onChange={(event) =>
                  setSelected((current) => (event.target.checked ? [...current, row.id] : current.filter((id) => id !== row.id)))
                }
                className="mt-1"
              />
              <button type="button" aria-expanded={open === row.id} onClick={() => setOpen(open === row.id ? null : row.id)} className="flex-1 text-left">
                <span className="flex flex-wrap items-baseline justify-between gap-x-4">
                  <span>
                    <span className="font-medium">{row.title || "제목 없음"}</span>
                    <span className="ml-3 font-mono text-xs text-muted">{row.id}</span>
                  </span>
                  <StatusMark tone={row.published ? (row.unchanged ? "done" : "waiting") : "idle"}>
                    {row.published ? (row.unchanged ? "게시됨" : "게시 후 변경됨") : "미게시"}
                  </StatusMark>
                </span>
                <span className="mt-1 block text-sm text-muted">
                  {row.type} · {row.review_status ?? "검수 상태 없음"} · 기존 승인 {row.legacy_approval ?? "없음"} · 범주{" "}
                  {row.publication_categories.join(", ") || "미확인"} · 제3자 {row.third_party_confirmed ? "확인" : "미확인"}
                </span>
              </button>
            </div>
            {open === row.id ? <ReviewForm key={`${row.id}-${row.storage_version}`} row={row} onSaved={load} /> : null}
          </li>
        ))}
      </ul>
      {rows !== null && visible.length === 0 ? <p className="mt-4 text-sm text-muted">해당하는 문서가 없습니다.</p> : null}
    </div>
  );
}
