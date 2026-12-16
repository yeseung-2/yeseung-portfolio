"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { StatusMark, type StatusTone } from "@/components/studio/StatusMark";
import { adminRequest } from "@/lib/studio/api";

type ChatQuery = {
  id: string;
  question: string;
  status: string;
  citations: string[] | null;
  request_id: string | null;
  created_at: string;
};
type Page = { queries: ChatQuery[]; counts: Record<string, number>; page_size: number; retention_days: number };

const LABELS: Record<string, { label: string; tone: StatusTone }> = {
  answered: { label: "답변함", tone: "done" },
  partial: { label: "부분 답변", tone: "waiting" },
  insufficient_evidence: { label: "근거 없음", tone: "idle" },
  clarification_required: { label: "되물음", tone: "idle" },
  restricted: { label: "제한됨", tone: "idle" },
  error: { label: "오류", tone: "stopped" },
};
const ORDER = Object.keys(LABELS);

function describe(status: string) {
  return LABELS[status] ?? { label: status, tone: "idle" as StatusTone };
}

function explain(caught: unknown) {
  const code = caught instanceof Error ? caught.message : "request_failed";
  if (code === "neo4j_unavailable") return "데이터베이스에 연결하지 못했습니다.";
  if (code === "admin_session_expired") return "로그인이 만료되었습니다. 다시 로그인해 주세요.";
  return `요청을 처리하지 못했습니다. (${code})`;
}

export function ChatQueryLog() {
  const { csrf } = useAdmin();
  const [filter, setFilter] = useState<string | null>(null);
  const [skip, setSkip] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState("");
  const request = useRef(0);

  const load = useCallback(() => {
    const current = ++request.current;
    const query = new URLSearchParams({ skip: String(skip) });
    if (filter) query.set("status", filter);
    adminRequest<Page>(`/api/v1/admin/chat-queries?${query}`, csrf)
      .then((payload) => {
        if (current !== request.current) return;
        setPage(payload);
        setError("");
      })
      .catch((caught) => {
        if (current === request.current) setError(explain(caught));
      });
  }, [csrf, filter, skip]);

  useEffect(() => load(), [load]);

  const counts = page?.counts ?? {};
  const statuses = [...ORDER.filter((s) => counts[s]), ...Object.keys(counts).filter((s) => !ORDER.includes(s))];
  const all = Object.values(counts).reduce((sum, n) => sum + n, 0);
  const total = filter ? (counts[filter] ?? 0) : all;
  const size = page?.page_size ?? 50;

  return (
    <div className="max-w-4xl">
      <div className="flex items-baseline justify-between gap-4">
        <h1 className="text-2xl font-semibold tracking-tight">AI 질문</h1>
        <button type="button" onClick={load} className="btn text-sm">
          새로고침
        </button>
      </div>
      <p className="mt-2 text-sm text-muted">
        방문자가 포트폴리오 AI에 보낸 질문입니다. 이메일·전화번호는 가려서 저장하고 접속 주소는 남기지 않습니다.
        {page ? ` ${page.retention_days}일이 지나면 삭제됩니다.` : ""}
      </p>
      <div className="mt-6 flex flex-wrap gap-1">
        {[null, ...statuses].map((value) => (
          <button
            key={value ?? "all"}
            type="button"
            aria-pressed={filter === value}
            onClick={() => {
              setFilter(value);
              setSkip(0);
            }}
            className="tab"
          >
            {value ? describe(value).label : "전체"} {value ? (counts[value] ?? 0) : all}
          </button>
        ))}
      </div>
      {error ? <p role="alert" className="mt-4 text-sm text-danger">{error}</p> : null}
      <ul className="mt-6 divide-y divide-line border-y border-line">
        {(page?.queries ?? []).map((item) => {
          const status = describe(item.status);
          return (
            <li key={item.id} className="py-3">
              <div className="flex items-baseline justify-between gap-4">
                <p className="min-w-0 whitespace-pre-wrap break-words font-medium">{item.question}</p>
                <StatusMark tone={status.tone}>{status.label}</StatusMark>
              </div>
              <p className="mt-1 text-sm text-muted">
                {new Date(item.created_at).toLocaleString("ko-KR")}
                {item.citations?.length ? (
                  <>
                    {" · 인용 "}
                    {item.citations.map((id, index) => (
                      <span key={id}>
                        {index ? ", " : ""}
                        <Link href={`/studio/knowledge/${encodeURIComponent(id)}`} className="font-mono text-xs underline">
                          {id}
                        </Link>
                      </span>
                    ))}
                  </>
                ) : null}
              </p>
            </li>
          );
        })}
      </ul>
      {page && page.queries.length === 0 ? <p className="mt-4 text-sm text-muted">기록된 질문이 없습니다.</p> : null}
      {total > size ? (
        <div className="mt-4 flex gap-2 text-sm">
          <button type="button" disabled={skip === 0} onClick={() => setSkip(Math.max(0, skip - size))} className="btn">
            이전
          </button>
          <button type="button" disabled={skip + size >= total} onClick={() => setSkip(skip + size)} className="btn">
            다음
          </button>
        </div>
      ) : null}
    </div>
  );
}
