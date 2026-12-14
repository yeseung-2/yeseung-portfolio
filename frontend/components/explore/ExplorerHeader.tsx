export function ExplorerHeader({ children }: { children?: React.ReactNode }) {
  return (
    <header className="z-20 shrink-0 border-b border-line bg-paper px-5 py-4 md:px-8">
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <p lang="en" className="text-lg font-semibold tracking-tight">
            Knowledge Explorer
          </p>
          <p className="mt-1 text-sm text-muted">공개 문서의 관계를 탐색합니다.</p>
        </div>
        {children ? <div className="min-w-0 md:max-w-md md:flex-1">{children}</div> : null}
      </div>
    </header>
  );
}