"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { INQUIRY_STATUS_LABELS, type InquiryStatus } from "@/lib/inquiry/api";
import { StatusMark } from "@/components/studio/StatusMark";
import { adminRequest } from "@/lib/studio/api";

type Inquiry = {
  id: string;
  content: string;
  ai_status: string | null;
  status: InquiryStatus;
  answer: string;
  answered_at: string | null;
  created_at: string;
  version: number;
};
type Page = { inquiries: Inquiry[]; counts: Partial<Record<InquiryStatus, number>>; page_size: number;
  retention: { days: number; auto_delete: boolean; expired: number };
};

const STATUSES = Object.keys(INQUIRY_STATUS_LABELS) as InquiryStatus[];
const ERRORS: Record<string, string> = {
  answer_required: "답변 완료로 바꾸려면 답변을 입력해 주세요.",
  version_conflict: "다른 곳에서 먼저 저장했습니다. 작성한 답변을 복사한 뒤 문의를 다시 열어 주세요.",
  neo4j_unavailable: "데이터베이스에 연결하지 못했습니다.",
  admin_session_expired: "로그인이 만료되었습니다. 다시 로그인해 주세요.",
};

function explain(caught: unknown) {
  const code = caught instanceof Error ? caught.message : "request_failed";
  return ERRORS[code] ?? `요청을 처리하지 못했습니다. (${code})`;
}

function Detail({ id, onSaved, onDeleted }: { id: string; onSaved: () => void; onDeleted: () => void }) {
  const { csrf } = useAdmin();
  const [item, setItem] = useState<Inquiry | null>(null);
  const [status, setStatus] = useState<InquiryStatus>("open");
  const [answer, setAnswer] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    adminRequest<Inquiry>(`/api/v1/admin/inquiries/${id}`, csrf)
      .then((found) => {
        if (cancelled) return;
        setItem(found);
        setStatus(found.status);
        setAnswer(found.answer);
      })
      .catch((caught) => {
        if (!cancelled) setError(explain(caught));
      });
    return () => {
      cancelled = true;
    };
  }, [csrf, id]);

  async function save() {
    if (!item) return;
    setPending(true);
    setError("");
    setMessage("");
    try {
      const saved = await adminRequest<Inquiry>(`/api/v1/admin/inquiries/${id}`, csrf, {
        method: "PUT",
        body: JSON.stringify({ status, answer, version: item.version }),
      });
      setItem(saved);
      setAnswer(saved.answer);
      setMessage("저장했습니다.");
      onSaved();
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setPending(false);
    }
  }

  async function remove() {
    if (!window.confirm(`${id} 문의와 답변을 영구 삭제합니다. 되돌릴 수 없습니다.`)) return;
    setPending(true);
    setError("");
    try {
      await adminRequest(`/api/v1/admin/inquiries/${id}?confirm=${encodeURIComponent(id)}`, csrf, { method: "DELETE" });
      onDeleted();
    } catch (caught) {
      setError(explain(caught));
      setPending(false);
    }
  }

  return (
    <div className="mt-3 rounded-md border border-line p-4 text-sm">
      {item ? (
        <>
          <p className="whitespace-pre-wrap break-words">{item.content}</p>
          <p className="mt-3 text-muted">AI 응답 상태: {item.ai_status ?? "기록 없음"}</p>
          <label className="mt-4 block">
            관리자 답변
            <textarea
              rows={6}
              maxLength={5000}
              value={answer}
              onChange={(event) => setAnswer(event.target.value)}
              className="field mt-1 w-full"
            />
          </label>
          <label className="mt-3 block">
            처리 상태
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value as InquiryStatus)}
              className="field ml-2"
            >
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {INQUIRY_STATUS_LABELS[value]}
                </option>
              ))}
            </select>
          </label>
          <p className="mt-2 text-muted">답변은 &lsquo;답변 완료&rsquo;나 &lsquo;종료&rsquo;로 저장했을 때만 방문자에게 보입니다.</p>
          <button type="button" disabled={pending} onClick={() => void save()} className="btn btn-primary mt-4">
            저장
          </button>
          <button type="button" disabled={pending} onClick={() => void remove()} className="btn btn-danger ml-2">
            영구 삭제
          </button>
        </>
      ) : error ? null : (
        "불러오는 중"
      )}
      {message ? <p role="status" className="mt-3 text-ink">{message}</p> : null}
      {error ? <p role="alert" className="mt-3 text-danger">{error}</p> : null}
    </div>
  );
}

export function InquiryInbox() {
  const { csrf } = useAdmin();
  const [filter, setFilter] = useState<InquiryStatus | null>(null);
  const [skip, setSkip] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState("");
  const request = useRef(0);

  const load = useCallback(() => {
    const current = ++request.current;
    const query = new URLSearchParams({ skip: String(skip) });
    if (filter) query.set("status", filter);
    adminRequest<Page>(`/api/v1/admin/inquiries?${query}`, csrf)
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
  const all = STATUSES.reduce((sum, value) => sum + (counts[value] ?? 0), 0);
  const total = filter ? (counts[filter] ?? 0) : all;
  const size = page?.page_size ?? 50;

  return (
    <div className="max-w-4xl">
      <h1 className="text-2xl font-semibold tracking-tight">문의</h1>
      <p className="mt-2 text-sm text-muted">문의와 답변은 지식베이스와 AI 검색에 들어가지 않습니다.</p>
      {page ? (
        <p className="mt-1 text-sm text-muted">
          보관 기간 설정 {page.retention.days}일 · 자동 삭제 {page.retention.auto_delete ? "허용" : "꺼짐"} · 기간이 지난 문의 {page.retention.expired}건
        </p>
      ) : null}
      <div className="mt-6 flex flex-wrap gap-1">
        {[null, ...STATUSES].map((value) => (
          <button
            key={value ?? "all"}
            type="button"
            aria-pressed={filter === value}
            onClick={() => {
              setFilter(value);
              setSkip(0);
              setOpen(null);
            }}
            className="tab"
          >
            {value ? INQUIRY_STATUS_LABELS[value] : "전체"} {value ? (counts[value] ?? 0) : all}
          </button>
        ))}
      </div>
      {error ? <p role="alert" className="mt-4 text-sm text-danger">{error}</p> : null}
      <ul className="mt-6 divide-y divide-line border-y border-line">
        {(page?.inquiries ?? []).map((item) => (
          <li key={item.id} className="py-3">
            <button type="button" aria-expanded={open === item.id} onClick={() => setOpen(open === item.id ? null : item.id)} className="w-full text-left">
              <span className="flex items-baseline justify-between gap-4">
                <span className="min-w-0 truncate font-medium">{item.content}</span>
                <StatusMark tone={item.status === "answered" ? "done" : item.status === "closed" ? "idle" : "waiting"}>
                  {INQUIRY_STATUS_LABELS[item.status]}
                </StatusMark>
              </span>
              <span className="mt-1 block text-sm text-muted">
                {new Date(item.created_at).toLocaleString("ko-KR")} · <span className="font-mono text-xs">{item.id}</span>
              </span>
            </button>
            {open === item.id ? (
              <Detail
                id={item.id}
                onSaved={load}
                onDeleted={() => {
                  setOpen(null);
                  load();
                }}
              />
            ) : null}
          </li>
        ))}
      </ul>
      {page && page.inquiries.length === 0 ? <p className="mt-4 text-sm text-muted">해당하는 문의가 없습니다.</p> : null}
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
