import { containerClass } from "@/components/layout/container";
import { ArrowLink } from "@/components/ui/Button";
import { PageIntro } from "@/components/ui/PageIntro";

export default function ProjectNotFound() {
  return (
    <main className={`${containerClass} pb-24`}>
      <PageIntro title="Project not found.">요청한 프로젝트가 없거나 더 이상 공개되지 않습니다.</PageIntro>
      <ArrowLink href="/work">All work</ArrowLink>
    </main>
  );
}
