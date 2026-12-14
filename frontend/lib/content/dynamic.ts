import { cache } from "react";
import { connection } from "next/server";
import { loadPortfolioContent } from "@/lib/content/repository";

export const loadRequestPortfolio = cache(async () => {
  await connection();
  return loadPortfolioContent();
});
