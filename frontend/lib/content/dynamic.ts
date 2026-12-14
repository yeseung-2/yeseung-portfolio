import { cache } from "react";
import { connection } from "next/server";
import {
  fetchPublicContact,
  fetchPublicGraph,
  fetchPublicProfile,
  fetchPublicProjects,
  fetchPublicResume,
  fetchPublicValues,
} from "@/lib/content/api-repository";
import { loadPortfolioContent } from "@/lib/content/repository";
import { mockContent } from "@/lib/mode";
import type { ContactLink, PortfolioProject, PortfolioSnapshot, Profile, PublicGraph, Value } from "@/types/portfolio";

export const loadRequestPortfolio = cache(async () => {
  await connection();
  return loadPortfolioContent();
});

async function fromMock<T>(pick: (snapshot: PortfolioSnapshot) => T): Promise<T> {
  const snapshot = await loadPortfolioContent();
  return pick(snapshot);
}

export const loadPublicProfile = cache(async (): Promise<Profile | null | undefined> => {
  await connection();
  return mockContent ? fromMock((content) => content.profile) : fetchPublicProfile();
});

export const loadPublicProjectsChecked = cache(async () => {
  await connection();
  if (mockContent) {
    const content = await loadPortfolioContent();
    return { available: content.available, projects: content.projects };
  }
  const projects = await fetchPublicProjects();
  return { available: projects !== undefined, projects: projects ?? [] };
});

export const loadPublicContactChecked = cache(async () => {
  await connection();
  if (mockContent) {
    const content = await loadPortfolioContent();
    return { available: content.available, contactLinks: content.settings.contactLinks };
  }
  const contactLinks = await fetchPublicContact();
  return { available: contactLinks !== undefined, contactLinks: contactLinks ?? [] };
});

export const loadPublicProjects = cache(async (): Promise<PortfolioProject[]> => {
  const checked = await loadPublicProjectsChecked();
  return checked.projects;
});

export const loadPublicResume = cache(async () => {
  await connection();
  if (mockContent) {
    return fromMock((content) => ({
      experience: content.experience,
      education: content.education,
      awards: content.awards,
      skills: content.skills,
    }));
  }
  const resume = await fetchPublicResume();
  return resume ?? { experience: [], education: [], awards: [], skills: [] };
});

export const loadPublicValues = cache(async (): Promise<Value[]> => {
  await connection();
  if (mockContent) return fromMock((content) => content.values);
  return (await fetchPublicValues()) ?? [];
});

export const loadPublicGraph = cache(async (): Promise<PublicGraph | null> => {
  await connection();
  if (mockContent) return fromMock((content) => content.graph);
  return (await fetchPublicGraph()) ?? null;
});

export const loadPublicContact = cache(async (): Promise<ContactLink[]> => {
  const checked = await loadPublicContactChecked();
  return checked.contactLinks;
});

/** Journey and résumé activity rows need graph activity nodes without loading the full portfolio. */
export const loadPublicTimeline = cache(async () => {
  await connection();
  const [resume, graph] = await Promise.all([loadPublicResume(), loadPublicGraph()]);
  return { resume, graph };
});

export const loadPublicFooter = cache(async () => {
  await connection();
  const [projects, contactLinks] = await Promise.all([loadPublicProjects(), loadPublicContact()]);
  return { contactLinks, showSyntheticNote: projects.some((project) => project.synthetic) };
});

/** Home page bundle reuses cached public loaders (footer dedupes contact/projects in the same request). */
export const loadHomeContent = cache(async (): Promise<PortfolioSnapshot> => {
  await connection();
  if (mockContent) return loadPortfolioContent();
  const [projectsChecked, timeline, contactChecked] = await Promise.all([
    loadPublicProjectsChecked(),
    loadPublicTimeline(),
    loadPublicContactChecked(),
  ]);
  const available = projectsChecked.available && contactChecked.available && timeline.graph !== null;
  if (!available) {
    return {
      origin: "api",
      available: false,
      profile: null,
      projects: [],
      experience: [],
      education: [],
      awards: [],
      skills: [],
      values: [],
      graph: null,
      settings: { contactLinks: [] },
    };
  }
  return {
    origin: "api",
    available: true,
    profile: null,
    projects: projectsChecked.projects,
    ...timeline.resume,
    values: [],
    graph: timeline.graph,
    settings: { contactLinks: contactChecked.contactLinks },
  };
});