#!/usr/bin/env node
/**
 * Counts public API HTTP calls when page loaders run (no Next.js server).
 * Usage: PORTFOLIO_CONTENT_API_URL=https://... node scripts/measure-public-fetch.mjs
 */

const base = (process.env.PORTFOLIO_CONTENT_API_URL || process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");
if (!base) {
  console.error("Set PORTFOLIO_CONTENT_API_URL");
  process.exit(1);
}

const counts = new Map();
const timings = [];

const originalFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const url = String(input);
  if (url.includes("/api/v1/public/")) {
    const path = url.split("/api/v1/public/")[1]?.split("?")[0] ?? url;
    counts.set(path, (counts.get(path) ?? 0) + 1);
    const start = performance.now();
    const response = await originalFetch(input, init);
    timings.push({ path, ms: performance.now() - start });
    return response;
  }
  return originalFetch(input, init);
};

async function loadFull() {
  counts.clear();
  timings.length = 0;
  const root = `${base}/api/v1/public`;
  const paths = ["profile", "projects", "resume", "values", "graph", "contact"];
  await Promise.all(paths.map((path) => fetch(`${root}/${path}`, { headers: { Accept: "application/json" } })));
  return { label: "full snapshot (6 endpoints, parallel)", total: [...counts.values()].reduce((a, b) => a + b, 0), counts: Object.fromEntries(counts) };
}

async function loadHome() {
  counts.clear();
  timings.length = 0;
  const root = `${base}/api/v1/public`;
  await Promise.all(
    ["projects", "resume", "graph", "contact"].map((path) => fetch(`${root}/${path}`, { headers: { Accept: "application/json" } })),
  );
  return { label: "home bundle", total: [...counts.values()].reduce((a, b) => a + b, 0), counts: Object.fromEntries(counts) };
}

async function loadExplore() {
  counts.clear();
  timings.length = 0;
  await fetch(`${base}/api/v1/public/graph`, { headers: { Accept: "application/json" } });
  return { label: "explore", total: 1, counts: Object.fromEntries(counts) };
}

async function loadContact() {
  counts.clear();
  timings.length = 0;
  await fetch(`${base}/api/v1/public/contact`, { headers: { Accept: "application/json" } });
  return { label: "contact", total: 1, counts: Object.fromEntries(counts) };
}

const results = [];
for (const fn of [loadFull, loadHome, loadExplore, loadContact]) {
  const row = await fn();
  results.push({ ...row, parallelWallMs: Math.round(Math.max(...timings.map((t) => t.ms), 0)) });
}

console.log(JSON.stringify({ base, results }, null, 2));