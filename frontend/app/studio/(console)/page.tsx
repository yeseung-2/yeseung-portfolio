"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAdmin } from "@/components/studio/AdminFrame";
import { adminRequest } from "@/lib/studio/api";

type Meta = {
  runtime: string;
  local_admin_enabled: boolean;
  persistence: string;
  live_neo4j_writes: boolean;
  image_upload: boolean;
  weights_loaded: boolean;
  cache_limit: string;
};

const TASKS = [
  { href: "/studio/publish", title: "검수·게시", detail: "본문을 확인하고 승인한 문서를 한꺼번에 게시합니다." },
  { href: "/studio/knowledge", title: "지식 문서", detail: "Markdown 본문과 공개 설정을 편집합니다." },
  { href: "/studio/portfolio", title: "프로젝트 표시", detail: "Work에 보이는 사례, 개인 기여, 이미지를 관리합니다." },
  { href: "/studio/inquiries", title: "문의", detail: "방문자가 남긴 문의에 답합니다." },
] as const;

export default function StudioHomePage() {
  const { csrf } = useAdmin();
  const [meta, setMeta] = useState<Meta | null>(null);

  useEffect(() => {
    adminRequest<Meta>("/api/v1/admin/meta", csrf).then(setMeta).catch(() => setMeta(null));
  }, [csrf]);

  const facts = meta
    ? [
        ["실행 모드", meta.runtime],
        ["저장소", meta.persistence],
        ["운영 Neo4j 쓰기", meta.live_neo4j_writes ? "허용" : "중지"],
        ["로컬 검수 API", meta.local_admin_enabled ? "사용" : "중지"],
        ["임베딩 모델", meta.weights_loaded ? "메모리에 있음" : "첫 질문이나 게시 때 불러옴"],
        ["이미지 업로드", meta.image_upload ? "사용" : "없음. 주소만 저장"],
      ]
    : [];

  return (
    <div className="max-w-5xl">
      <h1 className="text-2xl font-semibold tracking-tight">개요</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted">
        초안을 저장해도 공개 화면과 검색은 바뀌지 않습니다. 검증을 통과해 게시한 문서만 공개됩니다.
      </p>
      <div className="mt-8 grid grid-cols-1 gap-10 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <ul className="divide-y divide-line border-y border-line">
          {TASKS.map((task) => (
            <li key={task.href}>
              <Link href={task.href} className="block py-4 hover:text-link">
                <span className="text-base font-semibold">{task.title}</span>
                <span className="mt-0.5 block text-sm text-muted">{task.detail}</span>
              </Link>
            </li>
          ))}
        </ul>
        <section aria-labelledby="system">
          <h2 id="system" className="text-base font-semibold">
            시스템
          </h2>
          <dl className="mt-3 space-y-2 text-sm">
            {facts.map(([label, value]) => (
              <div key={label} className="flex justify-between gap-4">
                <dt className="text-muted">{label}</dt>
                <dd className="text-right">{value}</dd>
              </div>
            ))}
          </dl>
          {meta?.cache_limit ? <p className="mt-4 text-sm text-muted">게시할 때 이미 처리 중이던 질문은 이전 내용으로 답할 수 있습니다.</p> : null}
        </section>
      </div>
    </div>
  );
}
