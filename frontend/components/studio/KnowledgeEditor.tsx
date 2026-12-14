"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { DocumentHistory } from "@/components/studio/DocumentHistory";
import { RetrievalLink } from "@/components/studio/RetrievalLink";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { StatusMark } from "@/components/studio/StatusMark";
import { adminRequest } from "@/lib/studio/api";

type Relation = {
  relation_key: string;
  other_id: string;
  relation_type: string;
  direction: string;
  status: string;
  basis: string;
};

type DocumentForm = {
  id: string;
  type: string;
  title: string;
  body: string;
  sourceText: string;
  verification_scope: string;
  categoriesText: string;
  review_status: string;
  visibility: string;
  verified: boolean;
  approval: string;
  retrieval_policy: string;
  third_party: string;
  disposition: string;
  published_revision: number | null;
  storage_version: number | null;
  relations: Relation[];
};

const EMPTY: DocumentForm = {
  id: "",
  type: "projects",
  title: "",
  body: "",
  sourceText: "",
  verification_scope: "",
  categoriesText: "",
  review_status: "draft",
  visibility: "public",
  verified: false,
  approval: "",
  retrieval_policy: "rag",
  third_party: "",
  disposition: "",
  published_revision: null,
  storage_version: null,
  relations: [],
};

function payload(form: DocumentForm, creating: boolean) {
  return {
    id: creating ? form.id || null : form.id,
    type: form.type,
    title: form.title,
    body: form.body,
    source: form.sourceText.split("\n").map((item) => item.trim()).filter(Boolean),
    verification_scope: form.verification_scope || null,
    publication_categories: form.categoriesText.split(",").map((item) => item.trim()).filter(Boolean),
    review_status: form.review_status || null,
    visibility: form.visibility || null,
    verified: form.verified,
    approval: form.approval || null,
    retrieval_policy: form.retrieval_policy || null,
    third_party: form.third_party || null,
    disposition: form.disposition || null,
    storage_version: creating ? null : form.storage_version,
  };
}

export function KnowledgeEditor({ documentId }: { documentId: string }) {
  const creating = documentId === "new";
  const { csrf } = useAdmin();
  const router = useRouter();
  const [form, setForm] = useState<DocumentForm>(EMPTY);
  const [types, setTypes] = useState<string[]>(["projects"]);
  const [relationTypes, setRelationTypes] = useState<string[]>(["RELATED_TO"]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [targetId, setTargetId] = useState("");
  const [relationType, setRelationType] = useState("RELATED_TO");
  const [direction, setDirection] = useState("outgoing");
  const [basis, setBasis] = useState("");
  const [activity, setActivity] = useState(0);
  const [preview, setPreview] = useState(false);

  // Writes bump the stored version. The next save must send the current one.
  async function refreshStored() {
    const current = await adminRequest<{ storage_version: number; relations: Relation[] }>(
      `/api/v1/admin/knowledge/${form.id}`,
      csrf,
    );
    setForm((previous) => ({ ...previous, storage_version: current.storage_version, relations: current.relations }));
    setActivity((value) => value + 1);
  }

  useEffect(() => {
    adminRequest<{ document_types: string[]; relation_types: string[] }>("/api/v1/admin/meta", csrf)
      .then((meta) => {
        setTypes(meta.document_types);
        setRelationTypes(meta.relation_types);
        setRelationType(meta.relation_types[0] ?? "RELATED_TO");
      })
      .catch(() => undefined);
  }, [csrf]);

  useEffect(() => {
    if (creating) return;
    adminRequest<DocumentForm & { source: string[]; publication_categories: string[] }>(
      `/api/v1/admin/knowledge/${documentId}`,
      csrf,
    )
      .then((document) => {
        setForm({
          id: document.id,
          type: document.type,
          title: document.title,
          body: document.body,
          sourceText: (document.source ?? []).join("\n"),
          verification_scope: document.verification_scope ?? "",
          categoriesText: (document.publication_categories ?? []).join(", "),
          review_status: document.review_status ?? "",
          visibility: document.visibility ?? "public",
          verified: Boolean(document.verified),
          approval: document.approval ?? "",
          retrieval_policy: document.retrieval_policy ?? "rag",
          third_party: document.third_party ?? "",
          disposition: document.disposition ?? "",
          published_revision: document.published_revision,
          storage_version: document.storage_version,
          relations: document.relations ?? [],
        });
      })
      .catch(() => setError("문서를 읽지 못했습니다."));
  }, [creating, csrf, documentId]);

  function update<K extends keyof DocumentForm>(key: K, value: DocumentForm[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function save() {
    setError("");
    setMessage("");
    try {
      if (creating) {
        const created = await adminRequest<{ id: string }>("/api/v1/admin/knowledge", csrf, {
          method: "POST",
          body: JSON.stringify(payload(form, true)),
        });
        router.replace(`/studio/knowledge/${created.id}`);
        return;
      }
      const saved = await adminRequest<DocumentForm & { source: string[]; publication_categories: string[] }>(
        `/api/v1/admin/knowledge/${form.id}`,
        csrf,
        { method: "PUT", body: JSON.stringify(payload(form, false)) },
      );
      update("published_revision", saved.published_revision);
      await refreshStored();
      setMessage("초안을 서버에 저장했습니다. 임베딩과 공개 게시는 실행하지 않았습니다.");
    } catch (caught) {
      const code = caught instanceof Error ? caught.message : "save_failed";
      setError(code === "version_conflict" ? "다른 곳에서 먼저 저장된 문서입니다. 새로고침한 뒤 다시 편집해 주세요." : code);
    }
  }

  async function validate() {
    setError("");
    const result = await adminRequest<{ ok: boolean; errors: string[] }>(
      `/api/v1/admin/knowledge/${form.id}/validate`,
      csrf,
      { method: "POST" },
    );
    setMessage(result.ok ? "게시 검증을 통과했습니다." : `게시할 수 없습니다: ${result.errors.join(", ")}`);
  }

  async function publish() {
    setError("");
    try {
      const result = await adminRequest<{ embedded: boolean; published_revision: number }>(
        `/api/v1/admin/knowledge/${form.id}/publish`,
        csrf,
        { method: "POST" },
      );
      update("published_revision", result.published_revision);
      await refreshStored();
      setMessage(
        `게시했습니다. 임베딩 ${result.embedded ? "실행" : "생략"}. 개정 ${result.published_revision}.`,
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "publish_failed");
    }
  }

  async function unpublish() {
    setError("");
    try {
      await adminRequest(`/api/v1/admin/knowledge/${form.id}/unpublish`, csrf, { method: "POST" });
      update("published_revision", null);
      await refreshStored();
      setMessage("게시를 취소했습니다. 공개 API와 검색 프로젝션에서 제거됩니다.");
    } catch (caught) {
      const code = caught instanceof Error ? caught.message : "unpublish_failed";
      setError(code === "document_not_published" ? "게시된 문서가 아닙니다." : code);
    }
  }

  async function addRelation() {
    setError("");
    await adminRequest(`/api/v1/admin/knowledge/${form.id}/relations`, csrf, {
      method: "POST",
      body: JSON.stringify({
        target_id: targetId,
        relation_type: relationType,
        direction,
        basis,
        status: "source_reviewed",
      }),
    });
    await refreshStored();
    setBasis("");
    setTargetId("");
  }

  async function removeRelation(relationKey: string) {
    await adminRequest(`/api/v1/admin/knowledge/${form.id}/relations/${encodeURIComponent(relationKey)}`, csrf, {
      method: "DELETE",
    });
    await refreshStored();
  }

  return (
    <div>
      <div className="sticky top-[5.5rem] z-20 -mx-4 bg-paper px-4 pb-3 md:-mx-8 md:px-8 lg:top-0 lg:-mx-10 lg:-mt-8 lg:px-10 lg:pt-6">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
          <div className="mr-auto flex items-center gap-4">
            <Link href="/studio/knowledge" className="text-sm text-muted hover:text-ink">
              지식 문서
            </Link>
            <h1 className="text-lg font-semibold">{creating ? "새 문서" : form.id}</h1>
            {creating ? null : (
              <StatusMark tone={form.published_revision ? "done" : "idle"}>
                {form.published_revision ? `개정 ${form.published_revision} 게시됨` : "미게시"}
              </StatusMark>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {!creating ? (
              <>
                {form.published_revision ? (
                  <button type="button" onClick={() => void unpublish()} className="btn btn-danger">
                    게시 취소
                  </button>
                ) : null}
                <button type="button" onClick={() => void validate()} className="btn">
                  게시 전 검증
                </button>
              </>
            ) : null}
            <button type="button" onClick={() => void save()} className={creating ? "btn btn-primary" : "btn"}>
              임시 저장
            </button>
            {!creating ? (
              <button type="button" onClick={() => void publish()} className="btn btn-primary">
                게시
              </button>
            ) : null}
          </div>
        </div>
        {message ? <p role="status" className="mt-3 text-sm">{message}</p> : null}
        {error ? <p role="alert" className="mt-3 text-sm text-danger">{error}</p> : null}
      </div>
      <div className="mt-4 grid grid-cols-1 gap-10 xl:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="min-w-0">
          <label className="block">
            <span className="sr-only">제목</span>
            <input
              value={form.title}
              onChange={(event) => update("title", event.target.value)}
              placeholder="제목"
              className="w-full border-b border-line bg-transparent pb-3 text-2xl font-semibold tracking-tight placeholder:text-muted"
            />
          </label>
          <div role="group" aria-label="본문 보기" className="mt-4 flex gap-1">
            <button type="button" aria-pressed={!preview} onClick={() => setPreview(false)} className="tab">
              편집
            </button>
            <button type="button" aria-pressed={preview} onClick={() => setPreview(true)} className="tab">
              미리보기
            </button>
          </div>
          {preview ? (
            <div className="mt-3 min-h-[60vh] max-w-3xl">
              <SafeMarkdown source={form.body} className="text-base leading-7" />
            </div>
          ) : (
            <textarea
              aria-label="Markdown 본문"
              value={form.body}
              onChange={(event) => update("body", event.target.value)}
              className="field mt-3 block min-h-[65vh] w-full resize-y !p-5 font-mono !leading-7"
            />
          )}
        </div>
        <section aria-labelledby="document-settings" className="space-y-4">
          <h2 id="document-settings" className="text-base font-semibold">
            검수와 공개 설정
          </h2>
        <label className="block text-sm">
          검수 처분
          <select value={form.disposition} onChange={(event) => update("disposition", event.target.value)} className="field mt-1 w-full">
            <option value="">없음</option>
            <option value="approve">승인</option>
            <option value="hold">보류</option>
            <option value="exclude">제외</option>
          </select>
        </label>
        <label className="block text-sm">
          검수 상태
          <select value={form.review_status} onChange={(event) => update("review_status", event.target.value)} className="field mt-1 w-full">
            <option value="draft">draft</option>
            <option value="review_pending">review_pending</option>
            <option value="source_reviewed">source_reviewed</option>
          </select>
        </label>
        <label className="block text-sm">
          RAG 허용
          <select value={form.retrieval_policy} onChange={(event) => update("retrieval_policy", event.target.value)} className="field mt-1 w-full">
            <option value="rag">rag</option>
            <option value="display_only">display_only</option>
            <option value="excluded">excluded</option>
          </select>
        </label>
        <label className="block text-sm">
          공개 범주
          <input value={form.categoriesText} onChange={(event) => update("categoriesText", event.target.value)} className="field mt-1 w-full" />
        </label>
        <label className="block text-sm">
          검증 범위
          <input value={form.verification_scope} onChange={(event) => update("verification_scope", event.target.value)} className="field mt-1 w-full" />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.third_party === "anonymized"} onChange={(event) => update("third_party", event.target.checked ? "anonymized" : "")} />
          제3자 익명화를 확인했습니다
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.verified} onChange={(event) => update("verified", event.target.checked)} />
          검증됨
        </label>
        <label className="block text-sm">
          승인 문자열
          <input value={form.approval} onChange={(event) => update("approval", event.target.value)} className="field mt-1 w-full" />
        </label>
        <label className="block text-sm">
          유형
          <select value={form.type} onChange={(event) => update("type", event.target.value)} className="field mt-1 w-full">
            {types.map((type) => (
              <option key={type}>{type}</option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          문서 ID
          <input value={form.id} onChange={(event) => update("id", event.target.value)} disabled={!creating} className="field mt-1 w-full" />
        </label>
        <label className="block text-sm">
          출처
          <textarea value={form.sourceText} onChange={(event) => update("sourceText", event.target.value)} rows={3} className="field mt-1 w-full" />
        </label>
        </section>
      </div>
      <div className="mt-12 grid max-w-5xl gap-10">
      {!creating ? (
        <section className="border-t border-line pt-6">
          <h2 className="text-base font-semibold">관계</h2>
          <ul className="mt-3 space-y-2 text-sm">
            {form.relations.map((relation) => (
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
            <select value={relationType} onChange={(event) => setRelationType(event.target.value)} aria-label="관계 유형" className="field">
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
      ) : null}
      {!creating && form.id ? (
        <>
          <RetrievalLink documentId={form.id} activity={activity} />
          <DocumentHistory documentId={form.id} activity={activity} />
        </>
      ) : null}
      </div>
    </div>
  );
}
