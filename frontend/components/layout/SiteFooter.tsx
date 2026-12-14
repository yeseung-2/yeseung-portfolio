import Link from "next/link";
import { containerClass } from "@/components/layout/container";
import { SITE_LINKS } from "@/components/layout/links";
import { isPublicHref } from "@/lib/content/sanitize";
import type { ContactLink } from "@/types/portfolio";

export function SiteFooter({
  contactLinks,
  showSyntheticNote,
}: {
  contactLinks: ContactLink[];
  showSyntheticNote: boolean;
}) {
  const links = contactLinks.filter((link) => isPublicHref(link.href));

  return (
    <footer className="screen-only">
      <div className={containerClass}>
        <div className="flex flex-col gap-8 border-t border-line pb-28 pt-8 text-sm md:flex-row md:items-baseline md:justify-between md:pb-12">
          <p>
            <span className="font-semibold">Yeseung Koo</span>
            <span className="ml-3 text-muted">Thinking Partner</span>
          </p>
          <nav aria-label="바닥글" className="md:mr-36">
            <ul className="flex flex-wrap gap-x-6 gap-y-3 text-muted">
              {SITE_LINKS.map((link) => (
                <li key={link.href}>
                  <Link href={link.href} className="hover:text-ink">
                    {link.label}
                  </Link>
                </li>
              ))}
              <li>
                <Link href="/ai" className="hover:text-ink">
                  Ask AI
                </Link>
              </li>
              <li>
                <Link href="/inquiry" className="hover:text-ink">
                  문의 조회
                </Link>
              </li>
              {links.map((link) => (
                <li key={link.href}>
                  <a href={link.href} className="hover:text-ink" rel="noreferrer">
                    {link.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </div>
        {showSyntheticNote ? (
          <p className="pb-8 text-sm text-muted">표시된 프로젝트는 개발용 합성 데이터이며 실제 성과가 아닙니다.</p>
        ) : null}
      </div>
    </footer>
  );
}
