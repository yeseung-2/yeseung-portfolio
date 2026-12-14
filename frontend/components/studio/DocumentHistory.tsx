"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { adminRequest } from "@/lib/studio/api";

type HistoryEntry = { action: string; at?: string; title?: string; revision: number | null };
type Revision = { revision: number; title: string; published?: boolean; content_hash: string };

const ACTIONS: Record<string, string> = {
  source_transfer: "원천 이전",
  create: "생성",
  draft: "초안 저장",
  publish: "게시",
  unpublish: "게시 취소",
  relation_add: "관계 추가",
  relation_delete: "관계 삭제",
  link_existing_retrieval: "검색 데이터 연결",
};

export function DocumentHistory({ documentId, activity }: { documentId: string; activity: number }) {
  const { csrf } = useAdmin();
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      adminRequest<{ history: HistoryEntry[] }>(`/api/v1/admin/knowledge/${documentId}/history`, csrf),
      adminRequest<{ revisions: Revision[] }>(`/api/v1/admin/knowledge/${documentId}/revisions`, csrf),
    ])
      .then(([past, saved]) => {
        if (cancelled) return;
        setHistory(past.history);
        setRevisions(saved.revisions);
        setFailed(false);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [activity, csrf, documentId]);

  return (
    <section className="border-t border-line pt-6">
      <h2 className="text-base font-semibold">수정 이력</h2>
      {failed ? <p className="mt-2 text-sm text-danger">수정 이력을 읽지 못했습니다.</p> : null}
      <ol className="mt-3 space-y-1 text-sm">
        {history.map((entry, index) => (
          <li key={`${index}-${entry.action}`}>
            {ACTIONS[entry.action] ?? entry.action}
            <span className="ml-2 text-muted">{entry.at ? new Date(entry.at).toLocaleString("ko-KR") : "시각 기록 없음"}</span>
          </li>
        ))}
      </ol>
      <h3 className="mt-4 text-sm font-semibold">개정</h3>
      <ul className="mt-2 space-y-1 text-sm">
        {revisions.map((revision) => (
          <li key={revision.revision}>
            개정 {revision.revision} · {revision.published === false ? "미게시" : "게시"} ·{" "}
            <span className="font-mono text-xs">{revision.content_hash.slice(0, 12)}</span>
          </li>
        ))}
        {revisions.length === 0 ? <li className="text-muted">게시 개정이 없습니다.</li> : null}
      </ul>
    </section>
  );
}
