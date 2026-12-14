"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { resolvePublicCitations, type ResolvedCitation } from "@/lib/chat/citations";
import { MOCK_SUGGESTIONS } from "@/lib/chat/mock-client";
import { CHAT_STATUS_LABELS, SUGGESTED_QUESTIONS } from "@/lib/chat/types";
import { categoryLabel } from "@/lib/content/categories";
import { useChat, type ChatMessage } from "@/components/chat/ChatProvider";
import { InquiryForm } from "@/components/inquiry/InquiryForm";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { Button } from "@/components/ui/Button";

const ERROR_COPY = {
  network: "응답을 받지 못했습니다. 연결을 확인한 뒤 다시 시도해 주세요.",
  timeout: "응답 대기 시간이 지났습니다. 다시 시도해 주세요.",
  limited: "질문이 많습니다. 잠시 뒤 다시 시도해 주세요.",
  invalid: "응답 형식을 확인하지 못했습니다.",
} as const;

/** The sources are listed under the answer, so their ids are not repeated in the text. */
function withoutCitedIds(text: string, ids: string[]): string {
  return text.replace(/\s*\[([^\[\]]+)\](?!\()/g, (match, inner: string) =>
    inner.split(",").every((part) => ids.includes(part.trim())) ? "" : match,
  );
}

function MessageView({
  message,
  latest,
  onRetry,
  pending,
}: {
  message: ChatMessage;
  latest: boolean;
  onRetry: () => void;
  pending: boolean;
}) {
  if (message.role === "user") {
    return (
      <article className="ml-auto w-fit max-w-[88%] bg-surface px-5 py-3.5">
        <h3 className="sr-only">질문</h3>
        <p className="whitespace-pre-wrap break-words">{message.text}</p>
      </article>
    );
  }

  if (message.role === "error") {
    return (
      <article role="alert">
        <p>{ERROR_COPY[message.kind]}</p>
        {latest ? (
          <div className="mt-4">
            <Button type="button" tone="ghost" onClick={onRetry} disabled={pending}>
              다시 시도
            </Button>
          </div>
        ) : null}
      </article>
    );
  }

  const { response, mode } = message;
  return (
    <article className="max-w-[42rem]">
      <h3 className="flex items-center gap-2 text-sm text-muted">
        <span className={`size-2 ${response.status === "answered" ? "bg-accent" : "bg-muted"}`} aria-hidden="true" />
        AI {CHAT_STATUS_LABELS[response.status]}
        {mode === "mock" ? " · 개발용 모의 응답" : ""}
      </h3>
      <SafeMarkdown source={withoutCitedIds(response.answer, response.citations)} className="mt-3 leading-relaxed" />
      <div className="mt-5 text-sm">
        <h4 className="font-semibold">출처</h4>
        <Citations ids={response.citations} mode={mode} requestId={response.request_id} />
      </div>
      {response.status === "insufficient_evidence" || response.status === "partial" ? (
        <InquiryForm messageId={message.id} question={message.question} aiStatus={response.status} />
      ) : null}
    </article>
  );
}

function Citations({
  ids,
  mode,
  requestId,
}: {
  ids: string[];
  mode: "mock" | "live";
  requestId: string;
}) {
  if (mode === "mock" || ids.length === 0) {
    return (
      <p className="mt-2 text-sm leading-relaxed text-muted">
        {mode === "mock" ? "모의 응답은 실제 출처를 만들지 않습니다." : "표시할 출처가 없습니다."}
      </p>
    );
  }
  return <ResolvedCitations ids={ids} requestId={requestId} />;
}

function ResolvedCitations({ ids, requestId }: { ids: string[]; requestId: string }) {
  const { closeChat } = useChat();
  const [items, setItems] = useState<ResolvedCitation[] | null>(null);
  const [failed, setFailed] = useState(false);
  const key = `${requestId}:${ids.join("\n")}`;

  useEffect(() => {
    const controller = new AbortController();
    resolvePublicCitations(ids, controller.signal)
      .then((citations) => {
        setItems(citations);
        setFailed(false);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setFailed(true);
      });
    return () => controller.abort();
  }, [ids, key]);

  if (failed) {
    return <p className="mt-2 text-sm leading-relaxed text-muted">출처를 확인하지 못했습니다.</p>;
  }
  if (!items) {
    return <p className="mt-2 text-sm leading-relaxed text-muted">출처를 확인하고 있습니다.</p>;
  }
  if (items.length === 0) {
    return <p className="mt-2 text-sm leading-relaxed text-muted">표시할 수 있는 출처가 없습니다.</p>;
  }
  return (
    <ul className="mt-1">
      {items.map((item) => (
        <li key={`${requestId}-${item.id}`}>
          <Link
            href={`/explore?node=${encodeURIComponent(item.id)}`}
            onClick={closeChat}
            className="flex items-baseline justify-between gap-4 border-b border-line py-2.5 hover:text-link"
          >
            <span className="min-w-0 break-words">{item.title}</span>
            <span className="shrink-0 text-muted">{categoryLabel(item.category)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function ChatInterface({
  idPrefix,
  variant,
}: {
  idPrefix: string;
  variant: "panel" | "page";
}) {
  const { ask, messages, mode, pending, retry } = useChat();
  const [draft, setDraft] = useState("");
  const [fieldError, setFieldError] = useState<string | null>(null);
  const errorId = useId();
  const inputId = `${idPrefix}-question`;
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Show a new message from its first line. A long answer is read from the top.
    listRef.current?.lastElementChild?.scrollIntoView({ block: "start" });
  }, [messages.length]);

  async function submit(question = draft) {
    const result = await ask(question);
    if (!result.ok) {
      setFieldError(result.field);
      return;
    }
    setFieldError(null);
    setDraft("");
  }

  return (
    <div className={variant === "panel" ? "flex min-h-0 flex-1 flex-col" : "flex flex-col gap-8"}>
      <div className={variant === "panel" ? "min-h-0 flex-1 space-y-8 overflow-y-auto px-5 py-6 md:px-8" : "space-y-8"}>
        {mode === "mock" ? (
          <div>
            <h2 className="text-sm text-muted">개발용 상태 샘플</h2>
            <p className="mt-2 max-w-xl text-sm leading-relaxed text-muted">
              추천 질문은 실제 경험이 아니라 응답 상태를 확인하는 샘플입니다.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {MOCK_SUGGESTIONS.map((item) => (
                <button
                  key={item.question}
                  type="button"
                  className="bg-surface px-3 py-2 text-sm disabled:opacity-50"
                  disabled={pending}
                  onClick={() => {
                    setDraft(item.question);
                    void submit(item.question);
                  }}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {messages.length === 0 ? (
          mode === "live" ? (
            <div>
              <h3 className="text-sm text-muted">이렇게 물어볼 수 있습니다</h3>
              <ul className="mt-2">
                {SUGGESTED_QUESTIONS.map((question) => (
                  <li key={question}>
                    <button
                      type="button"
                      disabled={pending}
                      onClick={() => void submit(question)}
                      className="w-full border-b border-line py-4 text-left text-lg font-medium hover:text-link disabled:opacity-40"
                    >
                      {question}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null
        ) : (
          <div ref={listRef} className={`space-y-8 ${variant === "page" ? "*:scroll-mt-24" : "*:scroll-mt-2"}`}>
            {messages.map((message, index) => (
              <MessageView
                key={message.id}
                message={message}
                latest={index === messages.length - 1}
                onRetry={() => void retry()}
                pending={pending}
              />
            ))}
          </div>
        )}
        {pending ? (
          <p role="status" className="flex items-center gap-2 text-sm text-muted">
            <span className="size-2 bg-accent motion-safe:animate-pulse" aria-hidden="true" />
            공개 문서에서 근거를 찾고 있습니다.
          </p>
        ) : null}
      </div>

      <form
        className={variant === "panel" ? "shrink-0 px-5 pb-4 pt-2 md:px-8" : "sticky bottom-0 bg-paper pb-6 pt-2"}
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label htmlFor={inputId} className="sr-only">
          질문
        </label>
        <div className="flex items-end gap-3 border-b-2 border-ink focus-within:border-accent">
        <textarea
          id={inputId}
          name="question"
          rows={2}
          value={draft}
          autoComplete="off"
          aria-invalid={fieldError ? true : undefined}
          aria-describedby={fieldError ? errorId : undefined}
          placeholder="무엇이 궁금하신가요?"
          className="min-w-0 flex-1 resize-none bg-transparent py-3 text-base leading-relaxed outline-none placeholder:text-muted"
          onChange={(event) => {
            setDraft(event.target.value);
            if (fieldError) setFieldError(null);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void submit();
            }
          }}
        />
          <button type="submit" disabled={pending} className="shrink-0 px-1 py-4 font-medium hover:text-link disabled:opacity-40">
            보내기
          </button>
        </div>
        {fieldError ? (
          <p id={errorId} role="alert" className="mt-2 text-sm text-danger">
            {fieldError}
          </p>
        ) : null}
      </form>
    </div>
  );
}
