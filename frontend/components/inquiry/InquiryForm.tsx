"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { useChat } from "@/components/chat/ChatProvider";
import { Button } from "@/components/ui/Button";
import { createInquiry, MAX_INQUIRY_LENGTH } from "@/lib/inquiry/api";

export function InquiryForm({
  messageId,
  question,
  aiStatus,
}: {
  messageId: string;
  question: string;
  aiStatus: "partial" | "insufficient_evidence";
}) {
  const { receipts, saveReceipt } = useChat();
  const receipt = receipts[messageId];
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState(question);
  const [consent, setConsent] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const inputId = useId();

  if (receipt) {
    const text = `문의 번호: ${receipt.id}\n조회 토큰: ${receipt.token}`;
    return (
      <section className="mt-5 bg-surface px-5 py-5 text-sm leading-relaxed" role="status">
        <p className="font-medium">문의를 접수했습니다.</p>
        <p className="mt-2">답변을 확인하려면 아래 두 값이 필요합니다. 조회 토큰은 다시 발급할 수 없으니 지금 보관해 주세요.</p>
        <p className="mt-3 whitespace-pre-wrap break-all font-mono text-xs">{text}</p>
        <div className="mt-4 flex flex-wrap items-center gap-4">
          <Button
            type="button"
            tone="ghost"
            onClick={() => {
              navigator.clipboard.writeText(text).then(
                () => setCopied(true),
                () => setCopied(false),
              );
            }}
          >
            {copied ? "복사했습니다" : "복사"}
          </Button>
          <Link href="/inquiry" className="text-link">
            문의 조회
          </Link>
        </div>
      </section>
    );
  }

  if (!open) {
    return (
      <div className="mt-5">
        <Button type="button" tone="ghost" onClick={() => setOpen(true)}>
          직접 문의하기
        </Button>
      </div>
    );
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (pending || !consent || !content.trim()) return;
    setPending(true);
    setError("");
    try {
      saveReceipt(messageId, await createInquiry(content, aiStatus));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "요청을 처리하지 못했습니다.");
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={(event) => void submit(event)} className="mt-5 bg-surface px-5 py-5 text-sm leading-relaxed">
      <label htmlFor={inputId} className="text-sm text-muted">
        문의 내용
      </label>
      <textarea
        id={inputId}
        rows={4}
        maxLength={MAX_INQUIRY_LENGTH}
        value={content}
        onChange={(event) => setContent(event.target.value)}
        className="mt-2 w-full resize-none border border-line bg-paper px-4 py-3 text-base"
      />
      <p className="mt-2 text-muted">
        문의 내용과 접수 시각을 답변 목적으로 저장합니다. 이름, 연락처 등 개인정보는 적지 말아 주세요. 동의하지 않으면 문의를 접수할 수 없습니다.
      </p>
      <label className="mt-3 flex items-start gap-2">
        <input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} className="mt-1" />
        문의 내용에 포함된 개인정보의 저장과 이용에 동의합니다.
      </label>
      {error ? (
        <p role="alert" className="mt-3 text-danger">
          {error}
        </p>
      ) : null}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button type="submit" disabled={pending || !consent || !content.trim()}>
          {pending ? "보내는 중" : "문의 보내기"}
        </Button>
        <Button type="button" tone="ghost" disabled={pending} onClick={() => setOpen(false)}>
          취소
        </Button>
      </div>
    </form>
  );
}
