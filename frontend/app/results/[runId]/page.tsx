"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Header } from "../../components/Header";
import { ProcessingState } from "../../components/ProcessingState";
import { ResultsView } from "../../components/ResultsView";
import { useAnalysis } from "../../hooks/useAnalysis";

export default function ResultPage() {
  const params = useParams<{ runId: string }>();
  const searchParams = useSearchParams();
  const runId = params.runId;
  const requestedReturnTo = searchParams.get("returnTo");
  const compareReturnTo =
    requestedReturnTo === "/compare" || requestedReturnTo?.startsWith("/compare?")
      ? requestedReturnTo
      : null;
  const { status, step, query, top3, result, error } = useAnalysis(runId);

  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-3xl px-4 py-10">
        {compareReturnTo && (
          <Link
            href={compareReturnTo}
            className="mb-5 inline-flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm font-semibold text-[var(--foreground)] transition-colors hover:bg-[var(--background)]"
          >
            <span aria-hidden="true">←</span>
            지역 비교로 돌아가기
          </Link>
        )}
        {query && <p className="text-sm text-[var(--muted)] mb-6">&ldquo;{query}&rdquo;에 대한 분석 결과</p>}

        {status === "idle" && <p className="text-sm text-[var(--muted)]">불러오는 중...</p>}
        {status === "processing" && <ProcessingState step={step} />}
        {status === "error" && error && (
          <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
            {error}
          </div>
        )}
        {status === "done" && <ResultsView runId={runId} top3={top3} result={result} />}
      </main>
    </div>
  );
}
