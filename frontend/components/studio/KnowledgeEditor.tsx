"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { DocumentHistory } from "@/components/studio/DocumentHistory";
import { RetrievalLink } from "@/components/studio/RetrievalLink";
import { DocumentSettings } from "@/components/studio/knowledge/DocumentSettings";
import { RelationEditor } from "@/components/studio/knowledge/RelationEditor";
import { SafeMarkdown } from "@/components/content/SafeMarkdown";
import { StatusMark } from "@/components/studio/StatusMark";
import { adminRequest } from "@/lib/studio/api";
import { EMPTY, payload, type Relation, type DocumentForm } from "@/lib/studio/knowledge-form";

export function KnowledgeEditor({ documentId }: { documentId: string }) {
  const creating = documentId === "new";
  const { csrf } = useAdmin();
  const router = useRouter();
  const [form, setForm] = useState<DocumentForm>(EMPTY);
  const [types, setTypes] = useState<string[]>(["projects"]);
  const [relationTypes, setRelationTypes] = useState<string[]>(["RELATED_TO"]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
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
        <DocumentSettings form={form} types={types} creating={creating} update={update} />
      </div>
      <div className="mt-12 grid max-w-5xl gap-10">
      {!creating ? (
        <RelationEditor
          documentId={form.id}
          csrf={csrf}
          relations={form.relations}
          relationTypes={relationTypes}
          onChanged={refreshStored}
          onError={setError}
        />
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
