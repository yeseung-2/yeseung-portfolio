"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useChat } from "@/components/chat/ChatProvider";
import { containerClass } from "@/components/layout/container";
import { SITE_LINKS } from "@/components/layout/links";

export function SiteHeader() {
  const pathname = usePathname();
  const { openChat } = useChat();
  const [menuPath, setMenuPath] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const menuOpen = menuPath === pathname;
  const closeMenu = useCallback(() => setMenuPath(null), []);

  useEffect(() => {
    if (!menuOpen) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeMenu();
        return;
      }
      if (event.key !== "Tab") return;
      const items = dialogRef.current?.querySelectorAll<HTMLElement>("a[href], button:not([disabled])");
      if (!items || items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, [closeMenu, menuOpen]);

  return (
    <header className="screen-only sticky top-0 z-40 bg-paper">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-5 focus:top-3 focus:z-50 focus:bg-paper focus:px-3 focus:py-2"
      >
        본문으로 이동
      </a>
      <div className={`${containerClass} flex h-16 items-center justify-between`}>
        <Link href="/" className="text-xl font-semibold tracking-[-0.04em]" aria-current={pathname === "/" ? "page" : undefined}>
          yeseung.
        </Link>
        <nav aria-label="주요" className="hidden md:block">
          <ul className="flex items-center gap-8 text-[0.9375rem]">
            {SITE_LINKS.map((link) => {
              const current = pathname === link.href || pathname.startsWith(`${link.href}/`);
              return (
                <li key={link.href}>
                  <Link
                    href={link.href}
                    aria-current={current ? "page" : undefined}
                    className={`border-b-2 py-1 transition-colors ${current ? "border-accent" : "border-transparent text-muted hover:text-ink"}`}
                  >
                    {link.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        <button
          type="button"
          className="-mr-2 px-2 py-2 text-[0.9375rem] font-medium md:hidden"
          aria-expanded={menuOpen}
          aria-controls="mobile-nav"
          onClick={() => setMenuPath(pathname)}
        >
          Menu
        </button>
      </div>
      {menuOpen ? (
        <div
          id="mobile-nav"
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-label="메뉴"
          className="fixed inset-0 z-40 flex flex-col overflow-y-auto bg-paper px-5 pb-8 md:hidden"
        >
          <div className="flex h-16 shrink-0 items-center justify-between">
            <Link href="/" className="text-xl font-semibold tracking-[-0.04em]" onClick={closeMenu}>
              yeseung.
            </Link>
            <button ref={closeRef} type="button" className="-mr-2 px-2 py-2 text-[0.9375rem] font-medium" onClick={closeMenu}>
              Close
            </button>
          </div>
          <nav aria-label="모바일" className="my-auto py-10">
            <ul className="space-y-3">
              {SITE_LINKS.map((link) => (
                <li key={link.href}>
                  <Link href={link.href} onClick={closeMenu} className="type-display">
                    {link.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <button
            type="button"
            className="flex shrink-0 items-center justify-between bg-ink px-5 py-4 font-medium text-paper"
            onClick={() => {
              closeMenu();
              openChat();
            }}
          >
            Ask AI
            <span className="size-2 bg-accent" aria-hidden="true" />
          </button>
        </div>
      ) : null}
    </header>
  );
}
