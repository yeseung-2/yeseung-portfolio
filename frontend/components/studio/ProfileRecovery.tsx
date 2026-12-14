"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { adminRequest } from "@/lib/studio/api";

type Relation = { source_id: string; relation_type: string; target_id: string };
type Candidate = {
  title: string;
  body: string;
  source: string[];
  findings: { body_removed: string[]; remaining: string[]; source_removed: number; scope_removed: boolean; metadata_dropped: string[] };
  relations: Relation[];
  relations_skipped: { relation_type: string; reason: string }[];
};

export function ProfileRecovery() {
  const { csrf } = useAdmin();
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [state, setState] = useState<"loading" | "missing" | "review" | "saved">("loading");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [restore, setRestore] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    adminRequest<{ candidate: Candidate | null; saved: boolean }>("/api/v1/admin/profile-recovery", csrf)
      .then((payload) => {
        setCandidate(payload.candidate);
        setTitle(payload.candidate?.title ?? "");
        setBody(payload.candidate?.body ?? "");
        setState(payload.saved ? "saved" : payload.candidate ? "review" : "missing");
      })
      .catch(() => setError("정화본을 읽지 못했습니다."));
  }, [csrf]);

  async function save() {
    setPending(true);
    setError("");
    try {
      await adminRequest("/api/v1/admin/profile-recovery", csrf, {
        method: "POST",
        body: JSON.stringify({ title, body, confirm_reviewed: true, restore_relations: restore }),
      });
      setState("saved");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "save_failed");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">프로필 복구</h1>
      {state === "missing" ? <p className="mt-3 text-sm text-muted">준비된 정화본이 없습니다.</p> : null}
      {state === "saved" ? (
        <p className="mt-3 text-sm text-muted">
          PRO-001이 초안으로 저장되어 있습니다.{" "}
          <Link href="/studio/publish" className="text-link">
            검수·게시에서 승인하기
          </Link>
        </p>
      ) : null}
      {state === "review" && candidate ? (
        <div className="mt-4 space-y-4 text-sm">
          <p className="text-muted">
            소개 화면에만 표시되고 AI 검색에는 쓰이지 않습니다. 저장해도 게시되지 않습니다.
          </p>
          <ul className="list-disc space-y-1 pl-5">
            <li>본문에서 제거: {candidate.findings.body_removed.join(", ") || "없음"}</li>
            <li>남은 민감정보 패턴: {candidate.findings.remaining.join(", ") || "없음"}</li>
            <li>제거한 출처 {candidate.findings.source_removed}개 · 옮기지 않은 메타데이터 {candidate.findings.metadata_dropped.join(", ")}</li>
          </ul>
          <label className="block">
            이름
            <input value={title} onChange={(event) => setTitle(event.target.value)} className="field mt-1 w-full" />
          </label>
          <label className="block">
            소개 본문
            <textarea value={body} onChange={(event) => setBody(event.target.value)} rows={10} className="field mt-1 w-full font-mono" />
          </label>
          <details>
            <summary>
              관계 복구 계획: {candidate.relations.length}개 복구, {candidate.relations_skipped.length}개 제외
            </summary>
            <ul className="mt-2 space-y-1">
              {candidate.relations.map((relation) => (
                <li key={`${relation.source_id}-${relation.relation_type}-${relation.target_id}`}>
                  {relation.source_id} · {relation.relation_type} · {relation.target_id}
                </li>
              ))}
            </ul>
          </details>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={restore} onChange={(event) => setRestore(event.target.checked)} />
            관리 관계도 함께 복구합니다
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
            공개해도 되는 내용만 남은 것을 확인했습니다
          </label>
          <button type="button" disabled={pending || !confirmed || !title.trim() || !body.trim()} onClick={() => void save()} className="btn btn-primary">
            초안으로 저장
          </button>
        </div>
      ) : null}
      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
    </div>
  );
}
