"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { adminRequest } from "@/lib/studio/api";

type Assessment = {
  already_managed: boolean;
  approval_errors: string[];
  checks: Record<string, boolean>;
};

const CHECKS = [
  { id: "source_id", label: "원천 문서 ID" },
  { id: "retrieval_transform", label: "본문 변환 결과" },
  { id: "existing_note", label: "기존 Note" },
  { id: "existing_chunk", label: "기존 Chunk" },
  { id: "relations", label: "관계" },
  { id: "approval_record", label: "게시 승인 기록" },
] as const;

export function RetrievalLink({ documentId, activity }: { documentId: string; activity: number }) {
  const { csrf } = useAdmin();
  const [assessment, setAssessment] = useState<Assessment | null>(null);

  useEffect(() => {
    let cancelled = false;
    adminRequest<Assessment>(`/api/v1/admin/knowledge/${documentId}/link-retrieval`, csrf)
      .then((value) => {
        if (!cancelled) setAssessment(value);
      })
      .catch(() => {
        if (!cancelled) setAssessment(null);
      });
    return () => {
      cancelled = true;
    };
  }, [activity, csrf, documentId]);

  if (!assessment || (!assessment.checks.existing_note && !assessment.already_managed)) return null;

  return (
    <section className="border-t border-line pt-6">
      <h2 className="text-base font-semibold">기존 검색 데이터</h2>
      {assessment.already_managed ? (
        <p className="mt-2 text-sm text-muted">관리 시스템이 소유한 검색 데이터입니다. 게시해야 검색됩니다.</p>
      ) : (
        <>
          <p className="mt-2 text-sm text-muted">
            이전 방식으로 만든 검색 데이터가 있습니다. 아래 항목이 모두 일치하면 게시할 때 함께 연결합니다.
          </p>
          <ul className="mt-3 space-y-2 text-sm">
            {CHECKS.map((check) => (
              <li key={check.id}>
                {check.label} · {assessment.checks[check.id] ? "일치" : "확인 필요"}
              </li>
            ))}
          </ul>
          {assessment.approval_errors.length > 0 ? (
            <p className="mt-3 text-sm text-muted">승인에 필요한 항목: {assessment.approval_errors.join(", ")}</p>
          ) : null}
        </>
      )}
    </section>
  );
}
