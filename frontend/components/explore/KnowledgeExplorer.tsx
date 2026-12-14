"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { AskButton } from "@/components/chat/AskButton";
import { useChat } from "@/components/chat/ChatProvider";
import { ExplorerHeader } from "@/components/explore/ExplorerHeader";
import { categoryColor, categoryLabel, relationLabel } from "@/lib/content/categories";
import type { PublicGraph, PublicGraphNode } from "@/types/portfolio";

const GraphCanvas = dynamic(() => import("@/components/explore/GraphCanvas").then((module) => module.GraphCanvas), {
  ssr: false,
  loading: () => <p className="absolute inset-0 grid place-items-center text-sm text-muted">그래프를 준비하고 있습니다.</p>,
});

type Connection = { key: string; id: string; label: string; relation: string; description: string | null };

export function KnowledgeExplorer({ graph }: { graph: PublicGraph }) {
  const requested = useSearchParams().get("node");
  const { ask, openChat, pending } = useChat();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState<ReadonlySet<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(requested);
  const [panelOpen, setPanelOpen] = useState(false);
  const [seenRequest, setSeenRequest] = useState(requested);
  // An answer's source link can point at another document while this page is open.
  if (requested !== seenRequest) {
    setSeenRequest(requested);
    setSelectedId(requested);
  }

  const byId = useMemo(() => new Map(graph.nodes.map((node) => [node.id, node])), [graph]);
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of graph.nodes) counts.set(node.category, (counts.get(node.category) ?? 0) + 1);
    return [...counts].sort((left, right) => right[1] - left[1]);
  }, [graph]);
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return graph.nodes.filter(
      (node) =>
        (active.size === 0 || active.has(node.category)) &&
        `${node.id} ${node.label} ${categoryLabel(node.category)}`.toLowerCase().includes(needle),
    );
  }, [active, graph, query]);
  const visibleIds = useMemo(() => new Set(visible.map((node) => node.id)), [visible]);

  const selected = selectedId && visibleIds.has(selectedId) ? (byId.get(selectedId) ?? null) : null;
  const connections: Connection[] = selected
    ? graph.edges.flatMap((edge) => {
        if (edge.source !== selected.id && edge.target !== selected.id) return [];
        const other = byId.get(edge.source === selected.id ? edge.target : edge.source);
        return other
          ? [{ key: edge.id, id: other.id, label: other.label, relation: relationLabel(edge.relationType), description: edge.description }]
          : [];
      })
    : [];
  const neighborIds = new Set(connections.map((item) => item.id));

  function toggle(category: string) {
    setActive((current) => {
      const next = new Set(current);
      if (!next.delete(category)) next.add(category);
      return next;
    });
  }

  function select(id: string | null) {
    setSelectedId(id);
    setPanelOpen(false);
  }

  // A connected document may be hidden by the filter. Following a link shows it.
  function follow(id: string) {
    setQuery("");
    setActive(new Set());
    select(id);
  }

  return (
    <>
      <ExplorerHeader>
        <div className="flex gap-3">
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="문서 검색"
            aria-label="문서 검색"
            className="min-w-0 flex-1 bg-surface px-4 py-2.5 text-base text-ink outline-offset-0 placeholder:text-muted"
          />
          <button
            type="button"
            aria-expanded={panelOpen}
            aria-controls="explorer-filters"
            onClick={() => setPanelOpen((value) => !value)}
            className="bg-surface px-4 text-sm lg:hidden"
          >
            {panelOpen ? "닫기" : "필터·목록"}
          </button>
        </div>
      </ExplorerHeader>
      <div className="relative flex min-h-0 flex-1">
        <aside
          id="explorer-filters"
          aria-label="필터와 문서 목록"
          className={`z-20 flex-col gap-8 overflow-y-auto bg-paper px-5 py-4 max-lg:absolute max-lg:inset-0 lg:flex lg:w-64 lg:shrink-0 ${panelOpen ? "flex" : "hidden"}`}
        >
          <section>
            <div className="flex items-baseline justify-between">
              <h2 className="text-sm font-semibold">분류</h2>
              {active.size > 0 ? (
                <button type="button" onClick={() => setActive(new Set())} className="text-sm text-link">
                  전체 보기
                </button>
              ) : null}
            </div>
            <ul className="mt-2">
              {categories.map(([category, count]) => {
                const on = active.has(category);
                return (
                  <li key={category}>
                    <button
                      type="button"
                      aria-pressed={on}
                      onClick={() => toggle(category)}
                      className={`flex w-full items-center gap-3 py-2 text-left text-sm ${active.size === 0 || on ? "text-ink" : "text-muted"}`}
                    >
                      <span
                        className="size-2.5 rounded-full"
                        style={{ background: categoryColor(category), opacity: active.size === 0 || on ? 1 : 0.3 }}
                        aria-hidden="true"
                      />
                      <span className="flex-1">{categoryLabel(category)}</span>
                      <span className="tabular-nums text-muted">{count}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
          <section>
            <h2 className="text-sm font-semibold">문서 {visible.length}</h2>
            {visible.length === 0 ? <p className="mt-3 text-sm text-muted">조건에 맞는 문서가 없습니다.</p> : null}
            <ul className="mt-2">
              {visible.map((node) => (
                <li key={node.id}>
                  <button
                    type="button"
                    onClick={() => select(node.id)}
                    aria-current={selected?.id === node.id ? "true" : undefined}
                    className={`w-full py-1.5 text-left text-sm ${selected?.id === node.id ? "font-semibold text-link" : "text-muted hover:text-ink"}`}
                  >
                    {node.label}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </aside>
        <section aria-label="지식 그래프" className="relative isolate min-w-0 flex-1">
          <GraphCanvas graph={graph} visibleIds={visibleIds} selectedId={selected?.id ?? null} neighborIds={neighborIds} onSelect={select} />
          <p className="pointer-events-none absolute left-5 top-2 text-sm text-muted">
            {graph.synthetic ? "개발용 합성 데이터 · " : ""}문서 {visible.length}, 관계 {graph.edges.length}
          </p>
          <AskButton placement="absolute bottom-5 right-5" />
        </section>
        {selected ? (
          <Detail
            node={selected}
            connections={connections}
            pending={pending}
            onClose={() => select(null)}
            onFollow={follow}
            onAsk={() => {
              openChat();
              void ask(`"${selected.label}"에 대해 알려 주세요.`);
            }}
          />
        ) : null}
      </div>
    </>
  );
}

function Detail({
  node,
  connections,
  pending,
  onClose,
  onFollow,
  onAsk,
}: {
  node: PublicGraphNode;
  connections: Connection[];
  pending: boolean;
  onClose: () => void;
  onFollow: (id: string) => void;
  onAsk: () => void;
}) {
  return (
    <aside
      aria-label="선택한 문서"
      className="z-10 overflow-y-auto bg-surface px-5 py-5 max-md:absolute max-md:inset-x-0 max-md:bottom-0 max-md:max-h-[58%] md:w-80 md:shrink-0 md:px-6 xl:w-96"
    >
      <div className="flex items-center justify-between text-sm">
        <p className="flex items-center gap-2 text-muted">
          <span className="size-2.5 rounded-full" style={{ background: categoryColor(node.category) }} aria-hidden="true" />
          {categoryLabel(node.category)}
        </p>
        <button type="button" onClick={onClose} className="-mr-2 p-2 text-muted hover:text-ink">
          닫기
        </button>
      </div>
      <h2 className="mt-3 text-2xl font-semibold leading-tight tracking-tight" aria-live="polite">
        {node.label}
      </h2>
      {node.summary ? <p className="mt-4 text-[0.9375rem] text-muted">{node.summary}</p> : null}
      <div className="mt-6 flex flex-wrap gap-3 text-sm font-medium">
        <button type="button" onClick={onAsk} disabled={pending} className="bg-ink px-4 py-3 text-paper hover:bg-link disabled:opacity-40">
          이 문서에 대해 질문
        </button>
        {node.href?.startsWith("/") ? (
          <Link href={node.href} className="px-4 py-3 ring-1 ring-inset ring-ink/30 hover:ring-ink">
            상세 페이지
          </Link>
        ) : null}
      </div>
      <h3 className="mt-8 text-sm font-semibold">연결된 문서 {connections.length}</h3>
      {connections.length === 0 ? (
        <p className="mt-2 text-sm text-muted">공개된 연결이 아직 없습니다.</p>
      ) : (
        <ul className="mt-2">
          {connections.map((item) => (
            <li key={item.key}>
              <button type="button" onClick={() => onFollow(item.id)} className="group w-full border-t border-line py-3 text-left">
                <span className="block group-hover:text-link">{item.label}</span>
                <span className="mt-0.5 block text-sm text-muted">{item.description || item.relation}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
