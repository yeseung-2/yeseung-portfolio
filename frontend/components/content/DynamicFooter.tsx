import { SiteFooter } from "@/components/layout/SiteFooter";
import { loadPublicFooter } from "@/lib/content/dynamic";

export async function DynamicFooter() {
  const { contactLinks, showSyntheticNote } = await loadPublicFooter();
  return <SiteFooter contactLinks={contactLinks} showSyntheticNote={showSyntheticNote} />;
}