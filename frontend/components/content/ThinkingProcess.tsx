const STEPS = [
  { name: "Discover", question: "무엇이 진짜 문제인가?", detail: "드러난 현상과 원인을 구분하고, 풀 가치가 있는 문제를 찾습니다." },
  { name: "Analyze", question: "무엇을 근거로 판단하는가?", detail: "문제를 나누어 구조를 만들고, 데이터로 가설을 확인합니다." },
  { name: "Design", question: "어떤 방향이 가장 나은가?", detail: "대안을 비교하고 실행할 수 있는 해결책을 설계합니다." },
  { name: "Build", question: "어떻게 실제로 만드는가?", detail: "필요한 기술을 골라 작동하는 결과물로 옮깁니다." },
  { name: "Validate", question: "정말 해결되었는가?", detail: "결과를 처음의 문제와 비교하고 다음 질문을 정합니다." },
] as const;

const INDENT = ["", "md:ml-[7%]", "md:ml-[14%]", "md:ml-[21%]", "md:ml-[28%]"] as const;

/** Each step starts where the previous one leads: the indent is the sequence. */
export function ThinkingProcess() {
  return (
    <ol>
      {STEPS.map((step, index) => (
        <li key={step.name} className={`relative py-7 md:py-9 ${INDENT[index]}`}>
          <span className={`draw absolute inset-x-0 top-0 h-px ${index === STEPS.length - 1 ? "bg-accent" : "bg-ink/30"}`} aria-hidden="true" />
          <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:items-baseline md:gap-8">
            <h3 lang="en" className="type-display">
              {step.name}
            </h3>
            <div>
              <p className="text-lg font-semibold">{step.question}</p>
              <p className="mt-1 text-muted">{step.detail}</p>
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
