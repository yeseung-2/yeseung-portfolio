"use client";

import { useState } from "react";
import { useChat } from "@/components/chat/ChatProvider";
import { containerClass, sectionClass } from "@/components/layout/container";
import { SUGGESTED_QUESTIONS, validateQuestion } from "@/lib/chat/types";
import { mockChat } from "@/lib/mode";

export function AiIntro() {
  const { ask, openChat, pending } = useChat();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(question: string) {
    const field = validateQuestion(question);
    if (field) {
      setError(field);
      return;
    }
    setError(null);
    setValue("");
    openChat();
    void ask(question);
  }

  return (
    <section aria-labelledby="ask-ai" className={`${containerClass} ${sectionClass}`}>
      <div className="grid grid-cols-1 gap-12 md:grid-cols-12 md:gap-x-8">
        <div className="md:col-span-5">
          <h2 id="ask-ai" lang="en" className="type-title">
            Ask beyond the résumé.
          </h2>
          <p className="mt-6 max-w-md text-muted">
            {mockChat
              ? "지금은 개발용 모의 응답만 사용합니다."
              : "경험, 프로젝트, 역량에 대해 물어보세요. AI가 공개된 문서에서 근거를 찾아 출처와 함께 답합니다. 근거가 부족하면 직접 문의할 수 있습니다."}
          </p>
        </div>
        <div className="md:col-span-7">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit(value);
            }}
          >
            <label htmlFor="home-question" className="sr-only">
              질문
            </label>
            <div className="flex items-end gap-4 border-b-2 border-ink focus-within:border-accent">
              <input
                id="home-question"
                value={value}
                autoComplete="off"
                placeholder="무엇이 궁금하신가요?"
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? "home-question-error" : undefined}
                onChange={(event) => {
                  setValue(event.target.value);
                  setError(null);
                }}
                className="type-title min-w-0 flex-1 bg-transparent py-3 outline-none placeholder:text-muted/70"
              />
              <button type="submit" disabled={pending} className="shrink-0 py-4 font-medium hover:text-link disabled:opacity-40">
                Ask
              </button>
            </div>
            {error ? (
              <p id="home-question-error" role="alert" className="mt-3 text-sm text-danger">
                {error}
              </p>
            ) : null}
          </form>
          <ul className="mt-8 space-y-1">
            {SUGGESTED_QUESTIONS.map((question) => (
              <li key={question}>
                <button type="button" disabled={pending} onClick={() => submit(question)} className="py-1.5 text-left text-muted hover:text-ink disabled:opacity-40">
                  {question}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
