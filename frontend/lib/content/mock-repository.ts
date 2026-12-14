import type { ContentRepository, PortfolioProject, PortfolioSnapshot, PublicGraph } from "@/types/portfolio";

/**
 * Development-only layout samples.
 * These records are synthetic. They are not approved personal history,
 * project outcomes, or contact details.
 */
function sampleProject(
  slug: string,
  title: string,
  summary: string,
  displayOrder: number,
  featured: boolean,
): PortfolioProject {
  return {
    slug,
    title,
    summary,
    description: null,
    role: null,
    stage: null,
    documentIds: [],
    outcomes: [],
    skills: [],
    imageUrl: null,
    links: [],
    displayOrder,
    featured,
    synthetic: true,
  };
}

const graph: PublicGraph = {
  synthetic: true,
  nodes: [
    {
      id: "sample-a",
      label: "Sample node A",
      category: "sample",
      summary: "개발용 합성 노드입니다. 승인된 지식 문서가 아닙니다.",
      href: "/work/sample-primary",
    },
    {
      id: "sample-b",
      label: "Sample node B",
      category: "sample",
      summary: "개발용 합성 노드입니다. 승인된 지식 문서가 아닙니다.",
      href: null,
    },
    {
      id: "sample-c",
      label: "Sample node C",
      category: "note",
      summary: "개발용 합성 노드입니다. 승인된 지식 문서가 아닙니다.",
      href: null,
    },
    {
      id: "sample-d",
      label: "Sample node D",
      category: "note",
      summary: null,
      href: null,
    },
  ],
  edges: [
    {
      id: "sample-a-b",
      source: "sample-a",
      target: "sample-b",
      relationType: "RELATED_TO",
      label: "RELATED_TO",
      description: null,
    },
    {
      id: "sample-b-c",
      source: "sample-b",
      target: "sample-c",
      relationType: "ELABORATES",
      label: "ELABORATES",
      description: null,
    },
  ],
};

const snapshot: PortfolioSnapshot = {
  origin: "mock",
  available: true,
  profile: null,
  projects: [
    sampleProject(
      "sample-primary",
      "Sample — primary",
      "개발용 합성 데이터입니다. 화면의 큰 카드 배치를 확인하기 위한 자리이며, 실제 프로젝트 성과나 수치가 아닙니다.",
      0,
      true,
    ),
    sampleProject(
      "sample-grid-a",
      "Sample — grid A",
      "개발용 합성 데이터입니다. 벤토 그리드의 칸을 채우기 위한 샘플입니다.",
      1,
      false,
    ),
    sampleProject(
      "sample-grid-b",
      "Sample — grid B",
      "개발용 합성 데이터입니다. 승인된 프로젝트 설명으로 바뀌기 전의 자리입니다.",
      2,
      false,
    ),
    sampleProject(
      "sample-grid-c",
      "Sample — grid C",
      "개발용 합성 데이터입니다. 이미지와 성과는 의도적으로 비워 두었습니다.",
      3,
      false,
    ),
  ],
  experience: [],
  education: [],
  awards: [],
  skills: [],
  values: [],
  graph,
  settings: {
    contactLinks: [],
  },
};

export const mockRepository: ContentRepository = {
  async load() {
    return snapshot;
  },
};
