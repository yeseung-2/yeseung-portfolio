import type { PortfolioSnapshot } from "@/types/portfolio";

export type TimelineItem = {
  id: string;
  kind: "Education" | "Experience" | "Award" | "Activity";
  title: string;
  organization: string;
  period: string;
  summary: string;
  year: string | null;
};

const yearOf = (period: string) => /(?:19|20)\d{2}/.exec(period)?.[0] ?? null;

/** Published records in time order, newest first. Records without a period come last. */
export function buildTimeline(content: PortfolioSnapshot): TimelineItem[] {
  const items: Omit<TimelineItem, "year">[] = [
    ...content.education.map((item) => ({ ...item, kind: "Education" as const })),
    ...content.experience.map((item) => ({ ...item, kind: "Experience" as const })),
    ...content.awards.map((item) => ({ ...item, organization: item.issuer, kind: "Award" as const })),
    ...publishedActivities(content).map((item) => ({ ...item, kind: "Activity" as const })),
  ];
  return items
    .map((item) => ({ ...item, year: yearOf(item.period) }))
    .sort((left, right) => (right.year ?? "").localeCompare(left.year ?? ""));
}

/** Activities have no résumé endpoint. Their published titles come from the public graph. */
export function publishedActivities(content: PortfolioSnapshot) {
  return (content.graph?.nodes ?? [])
    .filter((node) => node.category === "activities")
    .map((node) => ({ id: node.id, title: node.label, organization: "", period: "", summary: node.summary ?? "" }));
}
