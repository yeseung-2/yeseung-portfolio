import type {
  Award,
  ContactLink,
  ContentRepository,
  Education,
  Experience,
  PortfolioProject,
  PortfolioSnapshot,
  Profile,
  ProjectLink,
  ProjectOutcome,
  PublicGraph,
  PublicGraphEdge,
  PublicGraphNode,
  Skill,
  Value,
} from "@/types/portfolio";
import { orderProjects } from "@/lib/content/order";
import { isProjectSlug, isPublicHref, isPublicImageSrc } from "@/lib/content/sanitize";

function unavailable(): PortfolioSnapshot {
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

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readText(value: unknown, allowEmpty = false): string | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  if (!text && !allowEmpty) return null;
  return text;
}

function readNullableText(value: unknown): string | null | undefined {
  if (value === null || value === undefined) return null;
  return readText(value) ?? undefined;
}

function readList<T>(value: unknown, readItem: (item: unknown) => T | undefined): T[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const items: T[] = [];
  for (const item of value) {
    const parsed = readItem(item);
    if (!parsed) return undefined;
    items.push(parsed);
  }
  return items;
}

function isGraphHref(value: string): boolean {
  if (value.includes(" ") || value.includes("\n") || value.includes("\r")) return false;
  return value.startsWith("/work/") || value.startsWith("https://");
}

function readProfile(value: unknown): Profile | null | undefined {
  if (!isRecord(value) || !("profile" in value)) return undefined;
  if (value.profile === null) return null;
  if (!isRecord(value.profile)) return undefined;
  const displayName = readText(value.profile.display_name);
  const summary = readText(value.profile.summary, true);
  if (!displayName || summary === null) return undefined;
  return { displayName, summary };
}

function readOutcome(value: unknown): ProjectOutcome | undefined {
  if (!isRecord(value)) return undefined;
  const text = readText(value.text);
  if (!text || (value.scope !== "personal" && value.scope !== "team")) return undefined;
  return { text, scope: value.scope };
}

function readProjectLink(value: unknown): ProjectLink | undefined {
  if (!isRecord(value)) return undefined;
  const label = readText(value.label);
  const href = readText(value.href);
  if (!label || !href || !isPublicHref(href)) return undefined;
  return { label, href };
}

function readProject(value: unknown): PortfolioProject | undefined {
  if (!isRecord(value)) return undefined;
  const slug = readText(value.slug);
  const title = readText(value.title);
  const summary = readText(value.summary, true);
  const description = readNullableText(value.description);
  const role = readNullableText(value.role);
  const stage = readNullableText(value.stage);
  const documentIds = readList(value.document_ids, (item) => readText(item) ?? undefined);
  const outcomes = readList(value.outcomes, readOutcome);
  const skills = readList(value.skills, (item) => readText(item) ?? undefined);
  const links = readList(value.links, readProjectLink);
  if (
    !slug ||
    !isProjectSlug(slug) ||
    !title ||
    summary === null ||
    description === undefined ||
    role === undefined ||
    stage === undefined ||
    !documentIds ||
    !outcomes ||
    !skills ||
    !links ||
    typeof value.display_order !== "number" ||
    typeof value.featured !== "boolean" ||
    typeof value.synthetic !== "boolean"
  ) {
    return undefined;
  }
  let imageUrl: string | null = null;
  if (value.image_url !== null) {
    if (typeof value.image_url !== "string" || !isPublicImageSrc(value.image_url)) return undefined;
    imageUrl = value.image_url;
  }
  return {
    slug,
    title,
    summary,
    description,
    role,
    stage,
    documentIds,
    outcomes,
    skills,
    imageUrl,
    links,
    displayOrder: value.display_order,
    featured: value.featured,
    synthetic: value.synthetic,
  };
}

function readExperience(value: unknown): Experience | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const title = readText(value.title);
  const organization = readText(value.organization, true);
  const period = readText(value.period, true);
  const summary = readText(value.summary, true);
  if (!id || !title || organization === null || period === null || summary === null) return undefined;
  return { id, title, organization, period, summary };
}

function readEducation(value: unknown): Education | undefined {
  return readExperience(value);
}

function readAward(value: unknown): Award | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const title = readText(value.title);
  const issuer = readText(value.issuer, true);
  const period = readText(value.period, true);
  const summary = readText(value.summary, true);
  if (!id || !title || issuer === null || period === null || summary === null) return undefined;
  return { id, title, issuer, period, summary };
}

function readSkill(value: unknown): Skill | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const label = readText(value.label);
  const group = readText(value.group, true);
  if (!id || !label || group === null) return undefined;
  return { id, label, group };
}

function readValue(value: unknown): Value | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const title = readText(value.title);
  const summary = readText(value.summary, true);
  if (!id || !title || summary === null) return undefined;
  return { id, title, summary };
}

function readNode(value: unknown): PublicGraphNode | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const label = readText(value.label);
  const category = readText(value.category);
  const summary = readNullableText(value.summary);
  if (!id || !label || !category || summary === undefined) return undefined;
  if (value.href === null || value.href === undefined) return { id, label, category, summary, href: null };
  if (typeof value.href !== "string" || !isGraphHref(value.href)) return undefined;
  return { id, label, category, summary, href: value.href };
}

function readEdge(value: unknown): PublicGraphEdge | undefined {
  if (!isRecord(value)) return undefined;
  const id = readText(value.id);
  const source = readText(value.source);
  const target = readText(value.target);
  const relationType = readText(value.relation_type);
  const description = readNullableText(value.description);
  if (!id || !source || !target || !relationType || description === undefined) return undefined;
  return { id, source, target, relationType, label: relationType, description };
}

function readGraph(value: unknown): PublicGraph | undefined {
  if (!isRecord(value) || typeof value.synthetic !== "boolean") return undefined;
  const nodes = readList(value.nodes, readNode);
  const edges = readList(value.edges, readEdge);
  if (!nodes || !edges) return undefined;
  const ids = new Set(nodes.map((node) => node.id));
  if (edges.some((edge) => !ids.has(edge.source) || !ids.has(edge.target))) return undefined;
  return { nodes, edges, synthetic: value.synthetic };
}

function readLinks(value: unknown): ContactLink[] | undefined {
  if (!isRecord(value)) return undefined;
  return readList(value.contact_links, readProjectLink);
}

function readProjects(value: unknown): PortfolioProject[] | undefined {
  if (!isRecord(value)) return undefined;
  const projects = readList(value.projects, readProject);
  return projects ? orderProjects(projects) : undefined;
}

function readResume(value: unknown): Pick<PortfolioSnapshot, "experience" | "education" | "awards" | "skills"> | undefined {
  if (!isRecord(value)) return undefined;
  const experience = readList(value.experience, readExperience);
  const education = readList(value.education, readEducation);
  const awards = readList(value.awards, readAward);
  const skills = readList(value.skills, readSkill);
  if (!experience || !education || !awards || !skills) return undefined;
  return { experience, education, awards, skills };
}

function readValues(value: unknown): Value[] | undefined {
  if (!isRecord(value)) return undefined;
  return readList(value.values, readValue);
}

function apiBase(): string | null {
  const configured = process.env.PORTFOLIO_CONTENT_API_URL || process.env.NEXT_PUBLIC_API_URL;
  if (!configured) return null;
  return configured.replace(/\/$/, "");
}

// Server only. The deployed API refuses requests without this secret.
function edgeHeaders(): HeadersInit {
  const secret = process.env.EDGE_PROXY_SECRET;
  return secret ? { Accept: "application/json", "X-Edge-Auth": secret } : { Accept: "application/json" };
}

async function readJson(url: string): Promise<unknown | null> {
  try {
    const response = await fetch(url, {
      cache: "no-store",
      headers: edgeHeaders(),
    });
    if (!response.ok) return null;
    return (await response.json()) as unknown;
  } catch {
    return null;
  }
}

function publicRoot(): string | null {
  const base = apiBase();
  return base ? `${base}/api/v1/public` : null;
}

async function readPublic(path: string): Promise<unknown | null> {
  const root = publicRoot();
  if (!root) return null;
  return readJson(`${root}/${path}`);
}

async function assembleSnapshot(parts: {
  profile: Profile | null | undefined;
  projects: PortfolioProject[] | undefined;
  resume: Pick<PortfolioSnapshot, "experience" | "education" | "awards" | "skills"> | undefined;
  values: Value[] | undefined;
  graph: PublicGraph | undefined;
  contact: ContactLink[] | undefined;
}): Promise<PortfolioSnapshot> {
  const { profile, projects, resume, values, graph, contact } = parts;
  if (
    profile === undefined ||
    !projects ||
    !resume ||
    !values ||
    !graph ||
    !contact
  ) {
    return unavailable();
  }
  return {
    origin: "api",
    available: true,
    profile,
    projects,
    ...resume,
    values,
    graph,
    settings: { contactLinks: contact },
  };
}

async function loadFromApi(): Promise<PortfolioSnapshot> {
  const [profilePayload, projectPayload, resumePayload, valuePayload, graphPayload, contactPayload] = await Promise.all([
    readPublic("profile"),
    readPublic("projects"),
    readPublic("resume"),
    readPublic("values"),
    readPublic("graph"),
    readPublic("contact"),
  ]);
  return assembleSnapshot({
    profile: readProfile(profilePayload),
    projects: readProjects(projectPayload),
    resume: readResume(resumePayload),
    values: readValues(valuePayload),
    graph: readGraph(graphPayload),
    contact: readLinks(contactPayload),
  });
}

export async function fetchPublicProfile(): Promise<Profile | null | undefined> {
  return readProfile(await readPublic("profile"));
}

export async function fetchPublicProjects(): Promise<PortfolioProject[] | undefined> {
  return readProjects(await readPublic("projects"));
}

export async function fetchPublicResume(): Promise<Pick<PortfolioSnapshot, "experience" | "education" | "awards" | "skills"> | undefined> {
  return readResume(await readPublic("resume"));
}

export async function fetchPublicValues(): Promise<Value[] | undefined> {
  return readValues(await readPublic("values"));
}

export async function fetchPublicGraph(): Promise<PublicGraph | undefined> {
  return readGraph(await readPublic("graph"));
}

export async function fetchPublicContact(): Promise<ContactLink[] | undefined> {
  return readLinks(await readPublic("contact"));
}

export const apiRepository: ContentRepository = {
  load: loadFromApi,
};
