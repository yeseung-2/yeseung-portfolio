"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { StatusMark, type StatusTone } from "@/components/studio/StatusMark";
import { categoryLabel } from "@/lib/content/categories";
import { adminRequest } from "@/lib/studio/api";

type Row = {
  id: string;
  type: string;
  title: string;
  review_status: string | null;
  disposition: string | null;
  published: boolean;
};

const STATES = [
  { id: "all", label: "전체" },
  { id: "published", label: "게시됨" },
  { id: "draft", label: "미게시" },
] as const;

const DISPOSITIONS: Record<string, { tone: StatusTone; label: string }> = {
  approve: { tone: "waiting", label: "게시 승인" },
  hold: { tone: "stopped", label: "보류" },
  exclude: { tone: "stopped", label: "제외" },
};

function rowStatus(row: Row): { tone: StatusTone; label: string } {
  if (row.published) return { tone: "done", label: "게시됨" };
  return DISPOSITIONS[row.disposition ?? ""] ?? { tone: "idle", label: row.review_status === "source_reviewed" ? "원천 확인" : "검수 전" };
}

export default function KnowledgeListPage() {
  const { csrf } = useAdmin();
  const [query, setQuery] = useState("");
  const [documentType, setDocumentType] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [state, setState] = useState<(typeof STATES)[number]["id"]>("all");
  const [types, setTypes] = useState<string[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    adminRequest<{ document_types: string[] }>("/api/v1/admin/meta", csrf)
      .then((meta) => setTypes(meta.document_types))
      .catch(() => undefined);
  }, [csrf]);

  useEffect(() => {
    let cancelled = false;
    const params = new URLSearchParams();
    if (query) params.set("q", query);
    if (documentType) params.set("type", documentType);
    adminRequest<{ documents: Row[] }>(`/api/v1/admin/knowledge?${params.toString()}`, csrf)
      .then((payload) => {
        if (cancelled) return;
        setRows(payload.documents);
        setStatus("ready");
      })
      .catch(() => {
        if (cancelled) return;
        setRows([]);
        setStatus("error");
      });
    return () => {
      cancelled = true;
    };
  }, [csrf, query, documentType]);

  const shown = rows.filter((row) => state === "all" || row.published === (state === "published"));

  return (
    <div className="max-w-5xl">
      <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">지식 문서</h1>
          <p className="mt-2 text-sm text-muted">서버에 저장된 초안입니다. 게시 전 내용은 공개 API에 나가지 않습니다.</p>
        </div>
        <Link href="/studio/knowledge/new" className="btn btn-primary">
          새 문서
        </Link>
      </div>
      <div className="mt-6 flex flex-col gap-3 md:flex-row md:items-center">
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="ID 또는 제목"
          aria-label="문서 검색"
          className="field md:w-72"
        />
        <select value={documentType} onChange={(event) => setDocumentType(event.target.value)} aria-label="문서 유형" className="field">
          <option value="">전체 유형</option>
          {types.map((type) => (
            <option key={type} value={type}>
              {categoryLabel(type)}
            </option>
          ))}
        </select>
        <div role="group" aria-label="게시 상태" className="flex gap-1 md:ml-auto">
          {STATES.map((item) => (
            <button key={item.id} type="button" aria-pressed={state === item.id} onClick={() => setState(item.id)} className="tab">
              {item.label}
            </button>
          ))}
        </div>
      </div>
      {status === "ready" ? <p className="mt-6 text-sm text-muted">문서 {shown.length}개</p> : null}
      <ul className="mt-2 divide-y divide-line border-y border-line">
        {shown.map((row) => {
          const mark = rowStatus(row);
          return (
            <li key={row.id}>
              <Link
                href={`/studio/knowledge/${row.id}`}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 py-3 hover:bg-surface md:grid-cols-[8rem_minmax(0,1fr)_8rem_7rem] md:px-2"
              >
                <span className="font-mono text-xs text-muted max-md:order-3">{row.id}</span>
                <span className="font-medium max-md:order-1">{row.title || "제목 없음"}</span>
                <span className="text-sm text-muted max-md:order-4">{categoryLabel(row.type)}</span>
                <span className="max-md:order-2">
                  <StatusMark tone={mark.tone}>{mark.label}</StatusMark>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
      {status === "loading" ? <p className="mt-4 text-sm text-muted">불러오는 중</p> : null}
      {status === "error" ? <p className="mt-4 text-sm text-danger">문서를 읽지 못했습니다. 데이터베이스 연결을 확인해 주세요.</p> : null}
      {status === "ready" && shown.length === 0 ? <p className="mt-4 text-sm text-muted">표시할 문서가 없습니다.</p> : null}
    </div>
  );
}
