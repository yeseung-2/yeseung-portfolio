type Category = { label: string; color: string };

// Graph and filters use neutral grays. Accent blue is reserved for selection in GraphCanvas.
const CATEGORIES: Record<string, Category> = {
  profile: { label: "프로필", color: "#3a3a40" },
  projects: { label: "프로젝트", color: "#4a4a52" },
  project_contribution: { label: "프로젝트 기여", color: "#52525c" },
  problem_solving: { label: "문제 해결", color: "#5c5c66" },
  career: { label: "경력", color: "#48484f" },
  career_vision: { label: "커리어 방향", color: "#5a5a63" },
  activities: { label: "활동", color: "#62626c" },
  education: { label: "학력", color: "#56565f" },
  training: { label: "교육", color: "#6a6a73" },
  certifications: { label: "자격", color: "#4e4e57" },
  awards: { label: "수상", color: "#404048" },
  skills: { label: "역량", color: "#505058" },
  values: { label: "가치관", color: "#5e5e68" },
  feedback: { label: "피드백", color: "#72727c" },
};

export function categoryLabel(id: string): string {
  return CATEGORIES[id]?.label ?? id;
}

export function categoryColor(id: string): string {
  return CATEGORIES[id]?.color ?? "#66666b";
}

export function relationLabel(type: string): string {
  return type.replaceAll("_", " ").toLowerCase();
}