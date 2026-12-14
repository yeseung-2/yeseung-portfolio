import { PublicShell } from "@/components/layout/PublicShell";
import { SiteFrame } from "@/components/layout/SiteFrame";
import { containerClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { PageIntro } from "@/components/ui/PageIntro";

export default function NotFound() {
  return (
    <PublicShell>
      <SiteFrame>
        <main className={`${containerClass} pb-24`}>
          <PageIntro title="Page not found.">요청한 페이지가 없습니다.</PageIntro>
          <ArrowLink href="/">Home</ArrowLink>
        </main>
      </SiteFrame>
    </PublicShell>
  );
}
