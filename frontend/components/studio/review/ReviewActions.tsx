export function ReviewActions({
  canPrevious,
  canNext,
  approveReady,
  onMove,
  onSave,
}: {
  canPrevious: boolean;
  canNext: boolean;
  approveReady: boolean;
  onMove: (offset: number) => void;
  onSave: (disposition: "approve" | "hold" | "exclude", advance?: "stay" | "next-unreviewed") => void;
}) {
  return (
    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        disabled={!canPrevious}
        onClick={() => onMove(-1)}
        className="btn"
      >
        이전 문서
      </button>
      <button
        type="button"
        disabled={!canNext}
        onClick={() => onMove(1)}
        className="btn"
      >
        다음 문서
      </button>
      <button
        type="button"
        disabled={!approveReady}
        onClick={() => onSave("approve", "next-unreviewed")}
        className="btn btn-primary"
      >
        승인하고 다음 미검수
      </button>
      <button
        type="button"
        disabled={!approveReady}
        onClick={() => onSave("approve")}
        className="btn btn-accent"
      >
        승인
      </button>
      <button
        type="button"
        onClick={() => onSave("hold")}
        className="btn"
      >
        보류
      </button>
      <button
        type="button"
        onClick={() => onSave("exclude")}
        className="btn"
      >
        제외
      </button>
    </div>
  );
}
