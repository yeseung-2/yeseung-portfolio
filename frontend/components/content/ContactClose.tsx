import { containerClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { isPublicHref } from "@/lib/content/sanitize";
import type { ContactLink } from "@/types/portfolio";

export function ContactClose({ links }: { links: ContactLink[] }) {
  const shown = links.filter((link) => isPublicHref(link.href));
  return (
    <section aria-labelledby="contact" className={`${containerClass} pb-24 pt-8 md:pb-36`}>
      <div className="border-t border-ink pt-8 md:pt-12">
        <h2 id="contact" lang="en" className="type-display max-w-[12ch]">
          Let’s think it through.
        </h2>
        <ul className="mt-10 flex flex-wrap gap-x-10 gap-y-5 text-lg md:mt-16">
          {shown.map((link) => (
            <li key={link.href}>
              <a href={link.href} rel="noreferrer" className="border-b border-current pb-1 font-medium hover:text-link">
                {link.label}
              </a>
            </li>
          ))}
          <li>
            <ArrowLink href="/contact">Contact</ArrowLink>
          </li>
        </ul>
      </div>
    </section>
  );
}
