"use client";

import { useState } from "react";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { DECISIONS, REASONS, WITHHELD_LABELS, statusLabel, type Detail } from "@/lib/studio/review";

/** One document under review. Mount it with ``key={document_id}`` so the source toggle resets per document. */
export function ReviewDocumentDetail({
  visible,
  checked,
  onToggle,
}: {
  visible: Detail;
  checked: string[];
  onToggle: (decision: string) => void;
}) {
  const [showSource, setShowSource] = useState(false);
  return (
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
              onChange={() => onToggle(decision)}
            />
            {DECISIONS[decision] ?? decision}
          </label>
        ))}
      </fieldset>
    </article>
  );
}
