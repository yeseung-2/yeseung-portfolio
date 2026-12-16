"use client";

import { useState } from "react";
import { adminRequest } from "@/lib/studio/api";
import type { Relation } from "@/lib/studio/knowledge-form";

export function RelationEditor({
  documentId,
  csrf,
  relations,
  relationTypes,
  onChanged,
  onError,
}: {
  documentId: string;
  csrf: string;
  relations: Relation[];
  relationTypes: string[];
  onChanged: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const [targetId, setTargetId] = useState("");
  const [relationType, setRelationType] = useState("");
  const [direction, setDirection] = useState("outgoing");
  const [basis, setBasis] = useState("");
  const chosenType = relationType || relationTypes[0] || "RELATED_TO";
  const path = `/api/v1/admin/knowledge/${documentId}/relations`;

  async function addRelation() {
    onError("");
    await adminRequest(path, csrf, {
      method: "POST",
      body: JSON.stringify({
        target_id: targetId,
        relation_type: chosenType,
        direction,
        basis,
        status: "source_reviewed",
      }),
    });
    await onChanged();
    setBasis("");
    setTargetId("");
  }

  async function removeRelation(relationKey: string) {
    await adminRequest(`${path}/${encodeURIComponent(relationKey)}`, csrf, { method: "DELETE" });
    await onChanged();
  }

  return (
    <section className="border-t border-line pt-6">
      <h2 className="text-base font-semibold">관계</h2>
      <ul className="mt-3 space-y-2 text-sm">
        {relations.map((relation) => (
          <li key={relation.relation_key} className="flex flex-wrap items-center gap-2">
            <span>
              {relation.direction} · {relation.relation_type} · {relation.other_id}
            </span>
            <button type="button" onClick={() => void removeRelation(relation.relation_key)} className="text-link">
              삭제
            </button>
          </li>
        ))}
      </ul>
      <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-4">
        <input value={targetId} onChange={(event) => setTargetId(event.target.value)} placeholder="대상 ID" aria-label="관계 대상" className="field" />
        <select value={chosenType} onChange={(event) => setRelationType(event.target.value)} aria-label="관계 유형" className="field">
          {relationTypes.map((type) => (
            <option key={type}>{type}</option>
          ))}
        </select>
        <select value={direction} onChange={(event) => setDirection(event.target.value)} aria-label="관계 방향" className="field">
          <option value="outgoing">나가는 관계</option>
          <option value="incoming">들어오는 관계</option>
        </select>
        <input value={basis} onChange={(event) => setBasis(event.target.value)} placeholder="근거" aria-label="관계 근거" className="field" />
      </div>
      <button type="button" onClick={() => void addRelation()} className="btn mt-3">
        관계 추가
      </button>
    </section>
  );
}
