"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D, { type ForceGraphMethods } from "react-force-graph-2d";
import type { PublicGraph, PublicGraphNode } from "@/types/portfolio";

type GraphNode = PublicGraphNode & { x?: number; y?: number; fx?: number; fy?: number };
type GraphLink = { source: string; target: string };

const ACCENT = "#007aff";
const NODE = "#4a4a52";
const NODE_DIM = "#b8b8c0";
const LINK = "rgba(10, 10, 11, 0.14)";
const LINK_DIM = "rgba(10, 10, 11, 0.06)";
const LINK_ACTIVE = "#0066cc";
const LABEL = "#0a0a0b";
const MAX_FIT_ZOOM = 2;
const MIN_ZOOM = 0.3;
const MAX_ZOOM = 5;

function endpointId(value: unknown): string {
  if (typeof value === "object" && value !== null && "id" in value) return String((value as { id?: unknown }).id ?? "");
  return String(value ?? "");
}

function shorten(text: string): string {
  return text.length > 26 ? `${text.slice(0, 25)}…` : text;
}

function measureFrame(node: HTMLDivElement) {
  return { width: Math.floor(node.clientWidth), height: Math.floor(node.clientHeight) };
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
  const fittedKey = useRef("");
  const visibleIdsRef = useRef(visibleIds);
  const selectedIdRef = useRef(selectedId);
  const neighborIdsRef = useRef(neighborIds);
  const hoveredRef = useRef<string | null>(null);
  const degreeRef = useRef<Map<string, number>>(new Map());
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [hovered, setHovered] = useState<string | null>(null);
  const [reduced] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [fontFamily] = useState(() => getComputedStyle(document.body).fontFamily);

  useEffect(() => {
    visibleIdsRef.current = visibleIds;
    selectedIdRef.current = selectedId;
    neighborIdsRef.current = neighborIds;
    hoveredRef.current = hovered;
  }, [hovered, neighborIds, selectedId, visibleIds]);

  const data = useMemo(
    () => ({
      nodes: graph.nodes.map((node) => ({ ...node })),
      links: graph.edges.map((edge) => ({ source: edge.source, target: edge.target })),
    }),
    [graph],
  );

  useEffect(() => {
    const counts = new Map<string, number>();
    for (const edge of graph.edges) {
      counts.set(edge.source, (counts.get(edge.source) ?? 0) + 1);
      counts.set(edge.target, (counts.get(edge.target) ?? 0) + 1);
    }
    degreeRef.current = counts;
  }, [graph]);

  useEffect(() => {
    const node = frame.current;
    if (!node) return;
    const apply = () => setSize(measureFrame(node));
    apply();
    const observer = new ResizeObserver(() => apply());
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const radius = useCallback((id: string) => {
    return 4 + Math.min(6, Math.sqrt(degreeRef.current.get(id) ?? 0) * 1.6);
  }, []);

  const fit = useCallback(() => {
    const instance = graphRef.current;
    if (!instance || size.width < 1 || size.height < 1) return;
    instance.zoomToFit(reduced ? 0 : 120, 56, (node) => visibleIdsRef.current.has(String(node.id)));
    window.setTimeout(() => {
      const zoom = instance.zoom();
      const clamped = Math.min(MAX_FIT_ZOOM, Math.max(MIN_ZOOM, zoom));
      if (clamped !== zoom) instance.zoom(clamped, reduced ? 0 : 120);
    }, reduced ? 0 : 140);
  }, [reduced, size.height, size.width]);

  // Fit once the layout has settled, and again only when the width changes.
  // Height-only changes (mobile address bar showing/hiding) must not refit,
  // or the graph jumps in scale while the user is pinching or panning.
  const settled = useRef(false);
  useEffect(() => {
    const key = `${size.width}:${data.nodes.length}`;
    if (!settled.current || size.width < 1 || size.height < 1 || fittedKey.current === key) return;
    const handle = window.requestAnimationFrame(() => {
      fittedKey.current = key;
      fit();
    });
    return () => window.cancelAnimationFrame(handle);
  }, [data.nodes.length, fit, size.height, size.width]);

  const handleEngineStop = useCallback(() => {
    if (settled.current) return;
    settled.current = true;
    fittedKey.current = `${size.width}:${data.nodes.length}`;
    fit();
  }, [data.nodes.length, fit, size.width]);

  const zoomBy = useCallback(
    (factor: number) => {
      const instance = graphRef.current;
      if (!instance) return;
      instance.zoom(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, instance.zoom() * factor)), reduced ? 0 : 160);
    },
    [reduced],
  );

  const paintNode = useCallback(
    (node: GraphNode, context: CanvasRenderingContext2D, scale: number) => {
      const id = String(node.id);
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const r = radius(id);
      const selected = id === selectedIdRef.current;
      const active = !selectedIdRef.current || selected || neighborIdsRef.current.has(id) || id === hoveredRef.current;
      context.beginPath();
      context.arc(x, y, r, 0, 2 * Math.PI);
      context.fillStyle = selected ? ACCENT : active ? NODE : NODE_DIM;
      context.globalAlpha = active ? 1 : 0.35;
      context.fill();
      context.globalAlpha = 1;
      if (selected) {
        context.beginPath();
        context.arc(x, y, r + 3 / scale, 0, 2 * Math.PI);
        context.strokeStyle = ACCENT;
        context.lineWidth = 1.25 / scale;
        context.stroke();
      }
      const showLabel =
        visibleIdsRef.current.size <= 28 || scale > 1.35 || id === hoveredRef.current || (selectedIdRef.current !== null && active);
      if (showLabel) {
        context.font = `${selected ? 600 : 400} ${12 / scale}px ${fontFamily}`;
        context.textAlign = "center";
        context.textBaseline = "top";
        context.fillStyle = LABEL;
        context.fillText(shorten(String(node.label)), x, y + r + 6 / scale);
      }
    },
    [fontFamily, radius],
  );

  const paintPointer = useCallback(
    (node: GraphNode, color: string, context: CanvasRenderingContext2D, scale: number) => {
      context.fillStyle = color;
      context.beginPath();
      context.arc(node.x ?? 0, node.y ?? 0, Math.max(radius(String(node.id)), 12 / scale), 0, 2 * Math.PI);
      context.fill();
    },
    [radius],
  );

  const linkColor = useCallback((link: GraphLink) => {
    const selected = selectedIdRef.current;
    if (!selected) return LINK;
    const touches = endpointId(link.source) === selected || endpointId(link.target) === selected;
    return touches ? LINK_ACTIVE : LINK_DIM;
  }, []);

  useEffect(() => {
    const instance = graphRef.current as (ForceGraphMethods<GraphNode, GraphLink> & { refresh?: () => void }) | undefined;
    instance?.refresh?.();
  }, [hovered, neighborIds, selectedId, visibleIds]);

  const linkWidth = useCallback((link: GraphLink) => {
    const selected = selectedIdRef.current;
    if (!selected) return 0.75;
    return endpointId(link.source) === selected || endpointId(link.target) === selected ? 1.25 : 0.5;
  }, []);

  const nodeVisibility = useCallback((node: GraphNode) => visibleIdsRef.current.has(String(node.id)), []);

  const linkVisibility = useCallback(
    (link: GraphLink) =>
      visibleIdsRef.current.has(endpointId(link.source)) && visibleIdsRef.current.has(endpointId(link.target)),
    [],
  );

  return (
    <div className="absolute inset-0 bg-paper">
      <div ref={frame} className="absolute inset-0 min-h-0 min-w-0 touch-none overscroll-contain" aria-hidden="true">
        {size.width > 0 && size.height > 0 ? (
          <ForceGraph2D
            ref={graphRef}
            graphData={data}
            width={size.width}
            height={size.height}
            backgroundColor="rgba(0,0,0,0)"
            enableNodeDrag
            enableZoomInteraction
            enablePanInteraction
            minZoom={MIN_ZOOM}
            maxZoom={MAX_ZOOM}
            onEngineStop={handleEngineStop}
            nodeLabel={() => ""}
            nodeVisibility={nodeVisibility}
            linkVisibility={linkVisibility}
            nodeCanvasObject={paintNode}
            nodePointerAreaPaint={paintPointer}
            linkColor={linkColor}
            linkWidth={linkWidth}
            linkDirectionalParticles={0}
            onNodeClick={(node) => onSelect(String(node.id))}
            onNodeHover={(node) => setHovered(node ? String(node.id) : null)}
            onBackgroundClick={() => onSelect(null)}
            onNodeDragEnd={(node) => {
              node.fx = node.x;
              node.fy = node.y;
            }}
            d3AlphaDecay={0.06}
            d3VelocityDecay={0.35}
            cooldownTicks={reduced ? 0 : 120}
            warmupTicks={reduced ? 120 : 60}
          />
        ) : null}
      </div>
      <div className="absolute bottom-5 left-5 flex border border-line bg-paper text-sm shadow-none" role="group" aria-label="그래프 화면">
        <CanvasButton label="확대" onClick={() => zoomBy(1.3)}>
          +
        </CanvasButton>
        <CanvasButton label="축소" onClick={() => zoomBy(1 / 1.3)}>
          −
        </CanvasButton>
        <CanvasButton
          label="화면 초기화"
          onClick={() => {
            onSelect(null);
            fittedKey.current = "";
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
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="min-h-11 min-w-11 border-r border-line px-3 text-muted last:border-r-0 hover:text-ink"
    >
      {children}
    </button>
  );
}