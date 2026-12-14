"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D, { type ForceGraphMethods } from "react-force-graph-2d";
import { categoryColor } from "@/lib/content/categories";
import type { PublicGraph, PublicGraphNode } from "@/types/portfolio";

type GraphNode = PublicGraphNode;
type GraphLink = { source: string; target: string };

const SELECTED = "#007aff";
const MAX_FIT_ZOOM = 2.2;

function endpointId(value: unknown): string {
  if (typeof value === "object" && value !== null && "id" in value) return String((value as { id?: unknown }).id ?? "");
  return String(value ?? "");
}

function shorten(text: string): string {
  return text.length > 26 ? `${text.slice(0, 25)}…` : text;
}

export function GraphCanvas({
  graph,
  visibleIds,
  selectedId,
  neighborIds,
  onSelect,
}: {
  graph: PublicGraph;
  visibleIds: ReadonlySet<string>;
  selectedId: string | null;
  neighborIds: ReadonlySet<string>;
  onSelect: (id: string | null) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const graphRef = useRef<ForceGraphMethods<GraphNode, GraphLink> | undefined>(undefined);
  const fitted = useRef(false);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [hovered, setHovered] = useState<string | null>(null);
  const [reduced] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [fontFamily] = useState(() => getComputedStyle(document.body).fontFamily);
  // Filters hide nodes instead of replacing the data, so the layout stays where the visitor left it.
  const data = useMemo(
    () => ({
      nodes: graph.nodes.map((node) => ({ ...node })),
      links: graph.edges.map((edge) => ({ source: edge.source, target: edge.target })),
    }),
    [graph],
  );
  const degree = useMemo(() => {
    const counts = new Map<string, number>();
    for (const edge of graph.edges) {
      counts.set(edge.source, (counts.get(edge.source) ?? 0) + 1);
      counts.set(edge.target, (counts.get(edge.target) ?? 0) + 1);
    }
    return counts;
  }, [graph]);

  useEffect(() => {
    const node = frame.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  function radius(id: string): number {
    return 4 + Math.min(6, Math.sqrt(degree.get(id) ?? 0) * 1.6);
  }

  function fit() {
    const instance = graphRef.current;
    if (!instance) return;
    instance.zoomToFit(0, 72, (node) => visibleIds.has(String(node.id)));
    if (instance.zoom() > MAX_FIT_ZOOM) instance.zoom(MAX_FIT_ZOOM);
  }

  function zoomBy(factor: number) {
    const instance = graphRef.current;
    if (!instance) return;
    instance.zoom(Math.min(8, Math.max(0.2, instance.zoom() * factor)), reduced ? 0 : 200);
  }

  return (
    <div className="absolute inset-0">
      <div ref={frame} className="absolute inset-0" aria-hidden="true">
        {size.width > 0 ? (
          <ForceGraph2D
            ref={graphRef}
            graphData={data}
            width={size.width}
            height={size.height}
            backgroundColor="rgba(0,0,0,0)"
            nodeLabel={() => ""}
            nodeVisibility={(node) => visibleIds.has(String(node.id))}
            linkVisibility={(link) => visibleIds.has(endpointId(link.source)) && visibleIds.has(endpointId(link.target))}
            nodeCanvasObject={(node, context, scale) => {
              const id = String(node.id);
              const x = node.x ?? 0;
              const y = node.y ?? 0;
              const r = radius(id);
              const selected = id === selectedId;
              const lit = !selectedId || selected || neighborIds.has(id) || id === hovered;
              context.globalAlpha = lit ? 1 : 0.18;
              context.beginPath();
              context.arc(x, y, r, 0, 2 * Math.PI);
              context.fillStyle = selected ? SELECTED : categoryColor(String(node.category));
              context.fill();
              if (selected) {
                context.beginPath();
                context.arc(x, y, r + 4 / scale, 0, 2 * Math.PI);
                context.strokeStyle = SELECTED;
                context.lineWidth = 1.5 / scale;
                context.stroke();
              }
              const named = visibleIds.size <= 30 || scale > 1.6 || id === hovered || (selectedId !== null && lit);
              if (named) {
                context.font = `${selected ? 600 : 400} ${13 / scale}px ${fontFamily}`;
                context.textAlign = "center";
                context.textBaseline = "top";
                context.fillStyle = "#f5f5f7";
                context.fillText(shorten(String(node.label)), x, y + r + 7 / scale);
              }
              context.globalAlpha = 1;
            }}
            nodePointerAreaPaint={(node, color, context, scale) => {
              context.fillStyle = color;
              context.beginPath();
              context.arc(node.x ?? 0, node.y ?? 0, Math.max(radius(String(node.id)), 14 / scale), 0, 2 * Math.PI);
              context.fill();
            }}
            linkColor={(link) => {
              if (!selectedId) return "rgba(255,255,255,0.22)";
              const touches = endpointId(link.source) === selectedId || endpointId(link.target) === selectedId;
              return touches ? "#66b2ff" : "rgba(255,255,255,0.06)";
            }}
            linkWidth={(link) =>
              selectedId && (endpointId(link.source) === selectedId || endpointId(link.target) === selectedId) ? 1.5 : 0.7
            }
            onNodeClick={(node) => onSelect(String(node.id))}
            onNodeHover={(node) => setHovered(node ? String(node.id) : null)}
            onBackgroundClick={() => onSelect(null)}
            onNodeDragEnd={(node) => {
              node.fx = node.x;
              node.fy = node.y;
            }}
            onEngineStop={() => {
              if (fitted.current) return;
              fitted.current = true;
              fit();
            }}
            cooldownTicks={reduced ? 0 : 90}
            warmupTicks={reduced ? 120 : 30}
          />
        ) : null}
      </div>
      <div className="absolute bottom-5 left-5 flex bg-surface text-sm" role="group" aria-label="그래프 화면">
        <CanvasButton label="확대" onClick={() => zoomBy(1.35)}>
          +
        </CanvasButton>
        <CanvasButton label="축소" onClick={() => zoomBy(1 / 1.35)}>
          −
        </CanvasButton>
        <CanvasButton
          label="화면 초기화"
          onClick={() => {
            onSelect(null);
            fit();
          }}
        >
          초기화
        </CanvasButton>
      </div>
    </div>
  );
}

function CanvasButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" aria-label={label} onClick={onClick} className="min-h-11 min-w-11 px-3 text-muted hover:text-ink">
      {children}
    </button>
  );
}
