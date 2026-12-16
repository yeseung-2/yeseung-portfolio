import { statusLabel, type Row } from "@/lib/studio/review";

export function ReviewDocumentList({
  rows,
  selected,
  onSelect,
}: {
  rows: Row[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <>
      {rows.length === 0 ? <p className="px-3 py-4 text-sm text-muted">검색 결과가 없습니다.</p> : null}
      {rows.map((row) => (
        <button
          key={row.document_id}
          type="button"
          role="option"
          aria-selected={selected === row.document_id}
          onClick={() => onSelect(row.document_id)}
          className={`block w-full border-b border-neutral-100 px-3 py-3 text-left ${
            selected === row.document_id ? "bg-surface" : "bg-paper"
          }`}
        >
          <span className="block font-mono text-xs text-muted">{row.document_id}</span>
          <span className="block text-sm font-medium">{row.title}</span>
          <span className="mt-1 block text-xs text-muted">
            {row.document_type}
            {row.additional_checks.length > 0 ? " · 추가 확인" : ""}
            {" · "}
            {statusLabel(row.disposition, "미검수")}
          </span>
        </button>
      ))}
    </>
  );
}
