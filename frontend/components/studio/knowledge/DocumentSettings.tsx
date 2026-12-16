import type { DocumentForm } from "@/lib/studio/knowledge-form";

export function DocumentSettings({
  form,
  types,
  creating,
  update,
}: {
  form: DocumentForm;
  types: string[];
  creating: boolean;
  update: <K extends keyof DocumentForm>(key: K, value: DocumentForm[K]) => void;
}) {
  return (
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
  );
}
