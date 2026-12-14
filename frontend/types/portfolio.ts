export type Profile = {
  displayName: string;
  summary: string;
};

export type ProjectOutcome = {
  text: string;
  scope: "personal" | "team";
};

export type ProjectLink = {
  label: string;
  href: string;
};

export type PortfolioProject = {
  slug: string;
  title: string;
  summary: string;
  description: string | null;
  role: string | null;
  stage: string | null;
  documentIds: string[];
  outcomes: ProjectOutcome[];
  skills: string[];
  imageUrl: string | null;
  links: ProjectLink[];
  displayOrder: number;
  featured: boolean;
  synthetic: boolean;
};

export type Experience = {
  id: string;
  title: string;
  organization: string;
  period: string;
  summary: string;
};

export type Education = Experience;

export type Award = {
  id: string;
  title: string;
  issuer: string;
  period: string;
  summary: string;
};

export type Skill = {
  id: string;
  label: string;
  group: string;
};

export type Value = {
  id: string;
  title: string;
  summary: string;
};

export type PublicGraphNode = {
  id: string;
  label: string;
  category: string;
  summary: string | null;
  href: string | null;
};

export type PublicGraphEdge = {
  id: string;
  source: string;
  target: string;
  relationType: string;
  label: string;
  description: string | null;
};

export type PublicGraph = {
  nodes: PublicGraphNode[];
  edges: PublicGraphEdge[];
  synthetic: boolean;
};

export type ContactLink = {
  label: string;
  href: string;
};

export type PortfolioSettings = {
  contactLinks: ContactLink[];
};

export type PortfolioSnapshot = {
  origin: "mock" | "api";
  available: boolean;
  profile: Profile | null;
  projects: PortfolioProject[];
  experience: Experience[];
  education: Education[];
  awards: Award[];
  skills: Skill[];
  values: Value[];
  graph: PublicGraph | null;
  settings: PortfolioSettings;
};

export interface ContentRepository {
  load(): Promise<PortfolioSnapshot>;
}
