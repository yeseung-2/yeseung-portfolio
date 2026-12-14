type Category = { label: string; color: string };

// Muted hues with even lightness on the dark canvas. Accent blue is kept for selection.
const CATEGORIES: Record<string, Category> = {
  profile: { label: "프로필", color: "#f5f5f7" },
  projects: { label: "프로젝트", color: "#e0b27a" },
  project_contribution: { label: "프로젝트 기여", color: "#c9986a" },
  problem_solving: { label: "문제 해결", color: "#d98f86" },
  career: { label: "경력", color: "#8fb8a0" },
  career_vision: { label: "커리어 방향", color: "#a9c7b5" },
  activities: { label: "활동", color: "#9fb4d6" },
  education: { label: "학력", color: "#b7a6d3" },
  training: { label: "교육", color: "#9d90bd" },
  certifications: { label: "자격", color: "#c3b48f" },
  awards: { label: "수상", color: "#d8c46f" },
  skills: { label: "역량", color: "#7fb5bd" },
  values: { label: "가치관", color: "#cf9fb5" },
  feedback: { label: "피드백", color: "#a7a7ad" },
};

export function categoryLabel(id: string): string {
  return CATEGORIES[id]?.label ?? id;
}

export function categoryColor(id: string): string {
  return CATEGORIES[id]?.color ?? "#a7a7ad";
}

export function relationLabel(type: string): string {
  return type.replaceAll("_", " ").toLowerCase();
}
