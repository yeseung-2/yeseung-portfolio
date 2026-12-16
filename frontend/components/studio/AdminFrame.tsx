"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { adminRequest } from "@/lib/studio/api";

type AdminState = { csrf: string };

const AdminContext = createContext<AdminState | null>(null);

export function useAdmin(): AdminState {
  const value = useContext(AdminContext);
  if (!value) throw new Error("admin_context_missing");
  return value;
}

const GROUPS = [
  {
    title: "콘텐츠",
    links: [
      { href: "/studio/knowledge", label: "지식 문서" },
      { href: "/studio/relations", label: "관계" },
      { href: "/studio/publish", label: "검수·게시" },
      { href: "/studio/review", label: "로컬 검수" },
    ],
  },
  {
    title: "공개 화면",
    links: [
      { href: "/studio/portfolio", label: "프로젝트 표시" },
      { href: "/studio/profile", label: "프로필 복구" },
    ],
  },
  {
    title: "방문자",
    links: [
      { href: "/studio/questions", label: "AI 질문" },
      { href: "/studio/inquiries", label: "문의" },
    ],
  },
];

export function AdminFrame({ children, showReview = true }: { children: React.ReactNode; showReview?: boolean }) {
  const router = useRouter();
  const pathname = usePathname();
  const [csrf, setCsrf] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    adminRequest<{ authenticated: boolean; csrf_token?: string }>("/api/v1/admin/session", null)
      .then((session) => {
        if (cancelled) return;
        if (!session.authenticated || !session.csrf_token) {
          router.replace("/studio/login");
          return;
        }
        setCsrf(session.csrf_token);
      })
      .catch(() => {
        if (!cancelled) setError("인증 상태를 확인하지 못했습니다.");
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function logout() {
    if (!csrf) return;
    await adminRequest("/api/v1/admin/session", csrf, { method: "DELETE" });
    router.replace("/studio/login");
  }

  function navLink(href: string, label: string) {
    const current = href === "/studio" ? pathname === href : pathname.startsWith(href);
    return (
      <li key={href} className="shrink-0">
        <Link href={href} aria-current={current ? "page" : undefined} className="tab flex items-center max-lg:whitespace-nowrap">
          {label}
        </Link>
      </li>
    );
  }

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15rem_minmax(0,1fr)]">
      <header className="sticky top-0 z-30 flex flex-col bg-paper max-lg:border-b max-lg:border-line lg:h-dvh lg:overflow-y-auto lg:border-r lg:border-line lg:px-3 lg:py-5">
        <div className="flex items-center justify-between px-4 pt-3 lg:px-3 lg:pt-0">
          <p className="font-semibold tracking-tight">yeseung. Studio</p>
          <button type="button" onClick={() => void logout()} className="text-sm text-muted hover:text-ink lg:hidden">
            로그아웃
          </button>
        </div>
        <nav aria-label="관리자" className="flex gap-1 overflow-x-auto px-2 py-2 lg:mt-6 lg:flex-1 lg:flex-col lg:gap-6 lg:overflow-visible lg:p-0">
          <ul className="contents lg:block">{navLink("/studio", "개요")}</ul>
          {GROUPS.map((group) => (
            <div key={group.title} className="contents lg:block">
              <p className="hidden px-3 pb-1 text-sm text-muted lg:block">{group.title}</p>
              <ul className="contents lg:block">
                {group.links
                  .filter((link) => showReview || link.href !== "/studio/review")
                  .map((link) => navLink(link.href, link.label))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="hidden flex-col items-start gap-1 lg:flex">
          <Link href="/" target="_blank" className="tab flex items-center">
            공개 사이트
          </Link>
          <button type="button" onClick={() => void logout()} className="tab">
            로그아웃
          </button>
        </div>
      </header>
      <main className="min-w-0 px-4 py-6 md:px-8 lg:px-10 lg:py-8">
        {error ? <p role="alert" className="text-sm text-danger">{error}</p> : null}
        {csrf ? <AdminContext.Provider value={{ csrf }}>{children}</AdminContext.Provider> : error ? null : <p className="text-sm text-muted">인증 확인 중</p>}
      </main>
    </div>
  );
}
