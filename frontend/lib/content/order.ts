import type { PortfolioProject } from "@/types/portfolio";

export function orderProjects(projects: PortfolioProject[]): PortfolioProject[] {
  return [...projects].sort((left, right) => {
    if (left.featured !== right.featured) return left.featured ? -1 : 1;
    if (left.displayOrder !== right.displayOrder) return left.displayOrder - right.displayOrder;
    return left.slug.localeCompare(right.slug);
  });
}
