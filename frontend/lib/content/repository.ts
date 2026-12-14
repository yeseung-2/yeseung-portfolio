import { cache } from "react";
import type { ContentRepository, PortfolioSnapshot } from "@/types/portfolio";
import { apiRepository } from "@/lib/content/api-repository";
import { mockRepository } from "@/lib/content/mock-repository";
import { mockContent } from "@/lib/mode";

export function getContentRepository(): ContentRepository {
  return mockContent ? mockRepository : apiRepository;
}

export const loadPortfolioContent = cache(async (): Promise<PortfolioSnapshot> => {
  return getContentRepository().load();
});
