import type { PortfolioProject } from "@/types/portfolio";

/**
 * A case study is stored in the project description as "## Heading" sections.
 * Studio writes them and the project page reads them, so the API is unchanged.
 */
export const CASE_SECTIONS = [
  { title: "Context", hint: "배경과 상황" },
  { title: "Problem Definition", hint: "해결하려는 문제" },
  { title: "Research & Analysis", hint: "조사와 분석" },
  { title: "Strategy & Solution", hint: "전략과 해결책" },
  { title: "Implementation", hint: "실행" },
  { title: "My Contribution", hint: "개인 기여" },
  { title: "Results", hint: "결과" },
  { title: "Lessons Learned", hint: "배운 점" },
] as const;

/** The public API refuses a longer description. */
export const MAX_DESCRIPTION = 2000;

export type CaseStudy = { overview: string; sections: Record<string, string> };

export function parseCaseStudy(description: string | null): CaseStudy {
  const result: CaseStudy = { overview: "", sections: {} };
  let current: string | null = null;
  for (const line of (description ?? "").split("\n")) {
    const heading = /^##\s+(.+?)\s*$/.exec(line)?.[1]?.toLowerCase();
    const section = heading && CASE_SECTIONS.find((item) => item.title.toLowerCase() === heading);
    if (section) {
      current = section.title;
      continue;
    }
    if (current === null) result.overview += `${line}\n`;
    else result.sections[current] = `${result.sections[current] ?? ""}${line}\n`;
  }
  result.overview = result.overview.trim();
  for (const key of Object.keys(result.sections)) result.sections[key] = result.sections[key].trim();
  return result;
}

export function composeCaseStudy(study: CaseStudy): string {
  const parts = [study.overview.trim()];
  for (const { title } of CASE_SECTIONS) {
    const text = study.sections[title]?.trim();
    if (text) parts.push(`## ${title}\n${text}`);
  }
  return parts.filter(Boolean).join("\n\n");
}

export function projectHighlights(project: PortfolioProject) {
  const study = parseCaseStudy(project.description);
  const first = (text: string | undefined) => text?.split(/\n\s*\n/)[0]?.trim() || null;
  return {
    problem: first(study.sections["Problem Definition"]),
    contribution: project.outcomes.find((item) => item.scope === "personal")?.text ?? project.role,
    teamResult: project.outcomes.find((item) => item.scope === "team")?.text ?? null,
  };
}
