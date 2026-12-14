import { containerClass } from "@/components/layout/container";
import { ButtonLink } from "@/components/ui/Button";
import { categoryColor } from "@/lib/content/categories";
import type { PublicGraph } from "@/types/portfolio";

const WIDTH = 1200;
const MAX_NODES = 60;

/** A still picture of the published graph: server-rendered SVG, no canvas and no client code. */
function layout(graph: PublicGraph) {
  const degree = new Map<string, number>();
  for (const edge of graph.edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  const nodes = [...graph.nodes]
    .sort((a, b) => (degree.get(b.id) ?? 0) - (degree.get(a.id) ?? 0) || a.id.localeCompare(b.id))
    .slice(0, MAX_NODES);
  // A small graph gets a shallow band instead of an empty field.
  const height = Math.min(620, 220 + nodes.length * 25);
  const golden = Math.PI * (3 - Math.sqrt(5));
  const placed = nodes.map((node, index) => {
    const reach = Math.sqrt((index + 0.6) / Math.max(nodes.length, 4));
    const angle = index * golden - 0.5;
    return {
      ...node,
      x: Math.round(WIDTH / 2 + Math.cos(angle) * reach * WIDTH * 0.42),
      y: Math.round(height / 2 + Math.sin(angle) * reach * height * 0.42),
      r: 6 + Math.min(10, degree.get(node.id) ?? 0),
      labelled: index < 8,
      main: index < 4,
    };
  });
  const byId = new Map(placed.map((node) => [node.id, node]));
  const edges = graph.edges.flatMap((edge) => {
    const from = byId.get(edge.source);
    const to = byId.get(edge.target);
    return from && to ? [{ id: edge.id, from, to }] : [];
  });
  return { placed, edges, height };
}

export function KnowledgePreview({ graph }: { graph: PublicGraph | null }) {
  const view = graph && graph.nodes.length > 0 ? layout(graph) : null;
  return (
    <section aria-labelledby="knowledge" className="bg-night text-white">
      <div className={`${containerClass} pb-16 pt-24 md:pb-24 md:pt-40`}>
        <h2 id="knowledge" lang="en" className="type-display">
          Everything is connected.
        </h2>
        <div className="mt-10 grid grid-cols-1 gap-8 md:grid-cols-12 md:items-end">
          <p className="type-lead text-white/65 md:col-span-6">
            {view
              ? "프로젝트와 경험, 생각이 어떻게 이어지는지 공개된 문서의 관계로 보여 줍니다."
              : "공개된 문서가 생기면 그 관계를 이곳에 그립니다. 예시 노드는 만들지 않습니다."}
          </p>
          <div className="md:col-span-4 md:col-start-9 md:text-right">
            <ButtonLink href="/explore" tone="inverse">
              Open Knowledge Explorer
            </ButtonLink>
          </div>
        </div>
        {view && graph ? (
          <figure className="mt-12 md:mt-16">
            <svg viewBox={`0 0 ${WIDTH} ${view.height}`} className="h-auto w-full" role="img" aria-label={`공개 문서 ${graph.nodes.length}개와 관계 ${graph.edges.length}개`}>
              {view.edges.map((edge) => (
                <line key={edge.id} x1={edge.from.x} y1={edge.from.y} x2={edge.to.x} y2={edge.to.y} stroke="white" strokeOpacity="0.28" />
              ))}
              {view.placed.map((node) => (
                <g key={node.id}>
                  <circle cx={node.x} cy={node.y} r={node.r} fill={categoryColor(node.category)} className="max-md:[r:15px]" />
                  {node.labelled ? (
                    <text x={node.x} y={node.y + node.r + 12} dominantBaseline="hanging" textAnchor="middle" fill="white" fillOpacity="0.8" className={`${node.main ? "" : "max-md:hidden"} text-[40px] md:text-[16px]`}>
                      {node.label}
                    </text>
                  ) : null}
                </g>
              ))}
            </svg>
            <figcaption className="text-sm text-white/65">
              공개 문서 {graph.nodes.length}개, 관계 {graph.edges.length}개{graph.synthetic ? " · 개발용 합성 데이터" : ""}
            </figcaption>
          </figure>
        ) : null}
      </div>
    </section>
  );
}
