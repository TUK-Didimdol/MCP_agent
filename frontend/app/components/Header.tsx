import Link from "next/link";

export function Header() {
  return (
    <header className="border-b border-[var(--border)]">
      <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-5">
        <Link href="/" className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--accent)] text-[var(--accent-foreground)] font-bold text-sm">
            M
          </div>
          <div>
            <p className="text-sm font-semibold text-[var(--foreground)] leading-none">
              MFC 입지 최적화 에이전트
            </p>
            <p className="text-xs text-[var(--muted)] mt-1">
              Gemini 기반 서울 마이크로 풀필먼트 센터 입지 분석
            </p>
          </div>
        </Link>
        <Link
          href="/history"
          className="text-sm font-medium text-[var(--muted)] hover:text-[var(--foreground)] transition-colors"
        >
          분석 이력
        </Link>
      </div>
    </header>
  );
}
