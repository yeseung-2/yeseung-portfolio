"use client";

import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { StatusMark } from "@/components/studio/StatusMark";
import { CASE_SECTIONS, composeCaseStudy, MAX_DESCRIPTION, parseCaseStudy, type CaseStudy } from "@/lib/content/case-study";
import { adminRequest } from "@/lib/studio/api";

type Outcome = { text: string; scope: string; verified: boolean };
type Project = {
  slug: string;
  title: string;
  summary: string;
  description: string | null;
  role: string | null;
  stage: string | null;
  document_ids: string[];
  skills: string[];
  image_url: string | null;
  links: { label: string; href: string }[];
  outcomes: Outcome[];
  display_order: number;
  featured: boolean;
  public_enabled: boolean;
  consistency_errors: string[];
};

// Lists are edited as text and split when saving, so separators can be typed.
type Draft = {
  slug: string;
  title: string;
  summary: string;
  study: CaseStudy;
  role: string;
  stage: string;
  documents: string;
  skills: string;
  imageUrl: string;
  personal: string;
  team: string;
  linkLabel: string;
  linkHref: string;
  otherLinks: Project["links"];
  displayOrder: number;
  featured: boolean;
};

const lines = (value: string, separator: string) => value.split(separator).map((item) => item.trim()).filter(Boolean);

function toDraft(project: Project | null): Draft {
  const texts = (scope: string) =>
    (project?.outcomes ?? []).filter((item) => item.scope === scope).map((item) => item.text).join("\n");
  return {
    slug: project?.slug ?? "",
    title: project?.title ?? "",
    summary: project?.summary ?? "",
    study: parseCaseStudy(project?.description ?? null),
    role: project?.role ?? "",
    stage: project?.stage ?? "",
    documents: (project?.document_ids ?? []).join(", "),
    skills: (project?.skills ?? []).join(", "),
    imageUrl: project?.image_url ?? "",
    personal: texts("personal"),
    team: texts("team"),
    linkLabel: project?.links[0]?.label ?? "",
    linkHref: project?.links[0]?.href ?? "",
    otherLinks: project?.links.slice(1) ?? [],
    displayOrder: project?.display_order ?? 0,
    featured: project?.featured ?? false,
  };
}

function toPayload(draft: Draft) {
  const outcomes = (value: string, scope: string) => lines(value, "\n").map((text) => ({ text, scope, verified: true }));
  return {
    slug: draft.slug.trim(),
    title: draft.title,
    summary: draft.summary,
    description: composeCaseStudy(draft.study) || null,
    role: draft.role || null,
    stage: draft.stage || null,
    document_ids: lines(draft.documents, ","),
    skills: lines(draft.skills, ","),
    image_url: draft.imageUrl || null,
    outcomes: [...outcomes(draft.personal, "personal"), ...outcomes(draft.team, "team")],
    links: [...(draft.linkHref ? [{ label: draft.linkLabel || "Link", href: draft.linkHref }] : []), ...draft.otherLinks],
    display_order: draft.displayOrder,
    featured: draft.featured,
  };
}

function Field({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: React.ReactNode }) {
  return (
    <label className={`block text-sm ${wide ? "md:col-span-2" : ""}`}>
      <span className="font-medium">{label}</span>
      {hint ? <span className="ml-2 text-muted">{hint}</span> : null}
      <span className="mt-1 block">{children}</span>
    </label>
  );
}

const FIELD = "field w-full";

export default function PortfolioAdminPage() {
  const { csrf } = useAdmin();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [draft, setDraft] = useState<Draft>(() => toDraft(null));
  const [editing, setEditing] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    adminRequest<{ projects: Project[] }>("/api/v1/admin/portfolio", csrf)
      .then((payload) => {
        if (!cancelled) setProjects(payload.projects);
      })
      .catch(() => {
        if (!cancelled) setError("프로젝트 목록을 읽지 못했습니다.");
      });
    return () => {
      cancelled = true;
    };
  }, [csrf, revision]);

  function set<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function open(project: Project | null) {
    setDraft(toDraft(project));
    setEditing(project?.slug ?? null);
    setMessage("");
    setError("");
  }

  const length = composeCaseStudy(draft.study).length;
  const tooLong = length > MAX_DESCRIPTION;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (tooLong) return;
    setError("");
    setMessage("");
    const payload = toPayload(draft);
    try {
      const saved = await adminRequest<Project>(`/api/v1/admin/portfolio/${payload.slug}`, csrf, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      setDraft(toDraft(saved));
      setEditing(saved.slug);
      setMessage(saved.public_enabled ? "저장했습니다. 공개 화면에 표시됩니다." : `저장했지만 공개하지 않습니다: ${saved.consistency_errors.join(", ")}`);
      setRevision((value) => value + 1);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "save_failed");
    }
  }

  return (
    <div className="max-w-6xl">
      <h1 className="text-2xl font-semibold tracking-tight">프로젝트 표시</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted">
        Work와 프로젝트 상세에 보이는 내용입니다. 연결한 문서가 게시되어 있어야 공개됩니다. 비워 둔 항목은 공개 화면에 나타나지 않습니다.
      </p>
      <div className="mt-8 grid grid-cols-1 gap-10 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <nav aria-label="프로젝트">
          <button type="button" onClick={() => open(null)} className="btn w-full">
            새 프로젝트
          </button>
          <ul className="mt-3">
            {(projects ?? []).map((project) => (
              <li key={project.slug}>
                <button type="button" aria-pressed={editing === project.slug} onClick={() => open(project)} className="tab w-full py-2 text-left">
                  <span className="block">{project.title || project.slug}</span>
                  <StatusMark tone={project.public_enabled ? "done" : "idle"}>{project.public_enabled ? "공개" : "보류"}</StatusMark>
                </button>
              </li>
            ))}
          </ul>
          {projects?.length === 0 ? <p className="mt-3 text-sm text-muted">등록한 프로젝트가 없습니다.</p> : null}
        </nav>
        <form onSubmit={(event) => void save(event)} className="min-w-0 space-y-10">
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <h2 className="text-base font-semibold md:col-span-2">기본 정보</h2>
            <Field label="제목">
              <input required value={draft.title} onChange={(event) => set("title", event.target.value)} className={FIELD} />
            </Field>
            <Field label="주소" hint="/work/ 뒤에 붙습니다">
              <input
                required
                pattern="[a-z0-9\-]{1,80}"
                title="영문 소문자, 숫자, 하이픈"
                value={draft.slug}
                disabled={editing !== null}
                onChange={(event) => set("slug", event.target.value)}
                className={FIELD}
              />
            </Field>
            <Field label="한 줄 소개" hint={`${draft.summary.length}/280`} wide>
              <textarea maxLength={280} rows={2} value={draft.summary} onChange={(event) => set("summary", event.target.value)} className={FIELD} />
            </Field>
            <Field label="개인 역할">
              <input maxLength={240} value={draft.role} onChange={(event) => set("role", event.target.value)} className={FIELD} />
            </Field>
            <Field label="단계">
              <input maxLength={80} value={draft.stage} onChange={(event) => set("stage", event.target.value)} className={FIELD} />
            </Field>
            <Field label="연결된 문서 ID" hint="쉼표로 구분">
              <input required value={draft.documents} onChange={(event) => set("documents", event.target.value)} className={FIELD} />
            </Field>
            <Field label="활용 역량" hint="쉼표로 구분">
              <input value={draft.skills} onChange={(event) => set("skills", event.target.value)} className={FIELD} />
            </Field>
            <Field label="이미지 주소" hint="HTTPS 주소만" wide>
              <input value={draft.imageUrl} onChange={(event) => set("imageUrl", event.target.value)} className={FIELD} />
            </Field>
          </section>
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <h2 className="text-base font-semibold md:col-span-2">성과</h2>
            <Field label="개인 기여" hint="한 줄에 하나">
              <textarea rows={3} value={draft.personal} onChange={(event) => set("personal", event.target.value)} className={FIELD} />
            </Field>
            <Field label="팀 전체 성과" hint="한 줄에 하나">
              <textarea rows={3} value={draft.team} onChange={(event) => set("team", event.target.value)} className={FIELD} />
            </Field>
          </section>
          <section className="space-y-4">
            <div className="flex items-baseline justify-between">
              <h2 className="text-base font-semibold">Case study</h2>
              <p className={`text-sm tabular-nums ${tooLong ? "text-danger" : "text-muted"}`}>
                전체 {length}/{MAX_DESCRIPTION}자
              </p>
            </div>
            <Field label="Project Overview" hint="개요">
              <textarea
                rows={3}
                value={draft.study.overview}
                onChange={(event) => set("study", { ...draft.study, overview: event.target.value })}
                className={FIELD}
              />
            </Field>
            {CASE_SECTIONS.map(({ title, hint }) => (
              <Field key={title} label={title} hint={hint}>
                <textarea
                  rows={3}
                  value={draft.study.sections[title] ?? ""}
                  onChange={(event) =>
                    set("study", { ...draft.study, sections: { ...draft.study.sections, [title]: event.target.value } })
                  }
                  className={FIELD}
                />
              </Field>
            ))}
          </section>
          <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <h2 className="text-base font-semibold md:col-span-2">표시 설정</h2>
            <Field label="링크 이름">
              <input value={draft.linkLabel} onChange={(event) => set("linkLabel", event.target.value)} className={FIELD} />
            </Field>
            <Field label="공개 링크">
              <input value={draft.linkHref} onChange={(event) => set("linkHref", event.target.value)} className={FIELD} />
            </Field>
            <Field label="표시 순서">
              <input type="number" value={draft.displayOrder} onChange={(event) => set("displayOrder", Number(event.target.value))} className={FIELD} />
            </Field>
            <label className="flex items-center gap-2 self-end pb-2 text-sm">
              <input type="checkbox" checked={draft.featured} onChange={(event) => set("featured", event.target.checked)} />
              Home의 Selected Work에 표시
            </label>
          </section>
          <div className="sticky bottom-0 flex flex-wrap items-center gap-4 border-t border-line bg-paper py-4">
            <button type="submit" disabled={tooLong} className="btn btn-primary">
              표시 내용 저장
            </button>
            {tooLong ? <p className="text-sm text-danger">Case study를 {MAX_DESCRIPTION}자 이하로 줄여 주세요.</p> : null}
            {message ? <p role="status" className="text-sm">{message}</p> : null}
            {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
          </div>
        </form>
      </div>
    </div>
  );
}
