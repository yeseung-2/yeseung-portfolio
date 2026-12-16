/** Knowledge editor form state and its conversion to the admin API body. */

export type Relation = {
  relation_key: string;
  other_id: string;
  relation_type: string;
  direction: string;
  status: string;
  basis: string;
};

export type DocumentForm = {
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

export const EMPTY: DocumentForm = {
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

export function payload(form: DocumentForm, creating: boolean) {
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
