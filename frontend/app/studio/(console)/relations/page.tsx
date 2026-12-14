"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { adminRequest } from "@/lib/studio/api";

type Relation = {
  relation_key: string;
  source_id: string;
  target_id: string;
  relation_type: string;
  direction: string;
  status: string;
  basis: string;
};

export default function RelationsPage() {
  const { csrf } = useAdmin();
  const [rows, setRows] = useState<Relation[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [relationType, setRelationType] = useState("RELATED_TO");
  const [direction, setDirection] = useState("outgoing");
  const [basis, setBasis] = useState("");
  const [types, setTypes] = useState<string[]>(["RELATED_TO"]);
  const [error, setError] = useState("");

  function load() {
    adminRequest<{ relations: Relation[] }>("/api/v1/admin/relations", csrf)
      .then((payload) => setRows(payload.relations))
      .catch(() => setRows([]));
  }

  useEffect(() => {
    adminRequest<{ relations: Relation[] }>("/api/v1/admin/relations", csrf)
      .then((payload) => setRows(payload.relations))
      .catch(() => setRows([]));
    adminRequest<{ relation_types: string[] }>("/api/v1/admin/meta", csrf)
      .then((meta) => setTypes(meta.relation_types))
      .catch(() => undefined);
  }, [csrf]);

  async function add(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await adminRequest(`/api/v1/admin/knowledge/${sourceId}/relations`, csrf, {
        method: "POST",
        body: JSON.stringify({ target_id: targetId, relation_type: relationType, direction, basis, status: "source_reviewed" }),
      });
      setBasis("");
      load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "relation_failed");
    }
  }

  async function remove(relation: Relation) {
    await adminRequest(`/api/v1/admin/knowledge/${relation.source_id}/relations/${encodeURIComponent(relation.relation_key)}`, csrf, {
      method: "DELETE",
    });
    load();
  }

  return (
    <div className="max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">관계</h1>
      <p className="mt-2 text-sm text-muted">근거는 관리자 화면에만 있고 공개 API에는 전달되지 않습니다.</p>
      <form onSubmit={(event) => void add(event)} className="mt-6 grid grid-cols-1 gap-2 md:grid-cols-5">
        <input value={sourceId} onChange={(event) => setSourceId(event.target.value)} placeholder="기준 문서" aria-label="기준 문서" className="field" />
        <input value={targetId} onChange={(event) => setTargetId(event.target.value)} placeholder="대상 문서" aria-label="대상 문서" className="field" />
        <select value={relationType} onChange={(event) => setRelationType(event.target.value)} aria-label="관계 유형" className="field">
          {types.map((type) => (
            <option key={type}>{type}</option>
          ))}
        </select>
        <select value={direction} onChange={(event) => setDirection(event.target.value)} aria-label="방향" className="field">
          <option value="outgoing">나가는 관계</option>
          <option value="incoming">들어오는 관계</option>
        </select>
        <input value={basis} onChange={(event) => setBasis(event.target.value)} placeholder="근거" aria-label="근거" className="field" />
        <button type="submit" className="btn btn-primary md:col-span-5 md:w-fit">
          관계 추가
        </button>
      </form>
      {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
      <p className="mt-6 text-sm text-muted">관계 {rows.length}개</p>
      <ul className="mt-2 divide-y divide-line border-y border-line">
        {rows.map((relation) => (
          <li key={relation.relation_key} className="flex flex-col gap-1 py-3 text-sm md:flex-row md:items-center md:justify-between">
            <span>
              {relation.source_id} · {relation.relation_type} · {relation.target_id}
              {relation.status === "source_reviewed" ? null : ` · ${relation.status}`}
            </span>
            <button type="button" onClick={() => void remove(relation)} className="text-link">
              삭제
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
