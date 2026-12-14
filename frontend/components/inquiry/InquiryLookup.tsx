"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { INQUIRY_STATUS_LABELS, lookupInquiry, type VisitorInquiry } from "@/lib/inquiry/api";

const FIELD = "mt-2 w-full border border-line bg-paper px-4 py-3 text-base";

export function InquiryLookup() {
  const [id, setId] = useState("");
  const [token, setToken] = useState("");
  const [found, setFound] = useState<VisitorInquiry | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    setFound(null);
    try {
      setFound(await lookupInquiry(id, token));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "요청을 처리하지 못했습니다.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div>
      <form onSubmit={(event) => void submit(event)} className="space-y-4">
        <label className="block text-sm">
          문의 번호
          <input value={id} maxLength={40} autoComplete="off" onChange={(event) => setId(event.target.value)} className={FIELD} />
        </label>
        <label className="block text-sm">
          조회 토큰
          <input type="password" value={token} maxLength={100} autoComplete="off" onChange={(event) => setToken(event.target.value)} className={FIELD} />
        </label>
        <Button type="submit" disabled={pending || !id.trim() || !token.trim()}>
          {pending ? "확인 중" : "조회"}
        </Button>
      </form>
      {error ? (
        <p role="alert" className="mt-6 text-danger">
          {error}
        </p>
      ) : null}
      {found ? (
        <article className="mt-10 space-y-6" aria-live="polite">
          <p className="text-sm text-muted">
            {found.id} · {INQUIRY_STATUS_LABELS[found.status]} · {new Date(found.created_at).toLocaleString("ko-KR")}
          </p>
          <section className="bg-surface px-5 py-5">
            <h2 className="text-sm text-muted">내 문의</h2>
            <p className="mt-2 whitespace-pre-wrap break-words">{found.content}</p>
          </section>
          {found.answer ? (
            <section className="border-t-4 border-accent bg-surface px-5 py-5">
              <h2 className="text-sm font-semibold text-link">구예승 본인 답변 · AI 답변 아님</h2>
              <p className="mt-2 whitespace-pre-wrap break-words">{found.answer}</p>
              {found.answered_at ? (
                <p className="mt-3 text-sm text-muted">{new Date(found.answered_at).toLocaleString("ko-KR")}</p>
              ) : null}
            </section>
          ) : (
            <p className="text-muted">
              {found.status === "closed" ? "답변 없이 종료된 문의입니다." : "아직 답변이 등록되지 않았습니다."}
            </p>
          )}
        </article>
      ) : null}
    </div>
  );
}
