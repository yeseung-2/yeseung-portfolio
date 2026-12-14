import { SiteFooter } from "@/components/layout/SiteFooter";
import { loadRequestPortfolio } from "@/lib/content/dynamic";

export async function DynamicFooter() {
  const content = await loadRequestPortfolio();
  return (
    <SiteFooter
      contactLinks={content.settings.contactLinks}
      showSyntheticNote={content.projects.some((project) => project.synthetic)}
    />
  );
}
