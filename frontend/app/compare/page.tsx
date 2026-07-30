"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Header } from "../components/Header";
import { ProcessingState } from "../components/ProcessingState";
import { useAnalysis } from "../hooks/useAnalysis";

function DistrictColumn({ district, runId }: { district: string; runId: string | null }) {
  const analysis = useAnalysis(runId);
  const top1 = analysis.top3[0];

  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <p className="text-base font-semibold text-[var(--foreground)] mb-3">{district}</p>

      {(analysis.status === "idle" || analysis.status === "processing") && (
        <ProcessingState step={analysis.step} />
      )}

      {analysis.status === "error" && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
          {analysis.error}
        </div>
      )}

      {analysis.status === "done" && (
        <div>
          {top1 ? (
            <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4 mb-4">
              <p className="text-xs text-[var(--muted)] mb-1">TOP 1</p>
              <p className="text-sm font-medium text-[var(--foreground)] mb-1">{top1.address}</p>
              <p className="text-lg font-bold text-[var(--accent)] tabular-nums">
                {top1.soft_score.toFixed(1)}점
              </p>
            </div>
          ) : (
            <p className="text-sm text-[var(--muted)] mb-4">조건에 맞는 후보가 없습니다.</p>
          )}
          {runId && (
            <Link
              href={`/results/${runId}`}
              className="inline-block rounded-lg border border-[var(--border)] px-4 py-2 text-sm font-medium text-[var(--foreground)] hover:bg-[var(--background)]"
            >
              전체 결과 보기
            </Link>
          )}
        </div>
      )}
    </div>
  );
}

function CompareContent() {
  const searchParams = useSearchParams();
  const ids = (searchParams.get("ids") || "").split(",").filter(Boolean);
  const districts = (searchParams.get("districts") || "").split(",").filter(Boolean);

  if (districts.length === 0) {
    return (
      <p className="text-sm text-[var(--muted)]">
        비교할 지역 정보가 없습니다. 처음부터 다시 선택해주세요.
      </p>
    );
  }

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {districts.map((district, i) => (
        <DistrictColumn key={district} district={district} runId={ids[i] ?? null} />
      ))}
    </div>
  );
}

export default function ComparePage() {
  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-5xl px-4 py-10">
        <h1 className="text-xl font-semibold text-[var(--foreground)] mb-6">지역 간 MFC 비교</h1>
        <Suspense fallback={<p className="text-sm text-[var(--muted)]">불러오는 중...</p>}>
          <CompareContent />
        </Suspense>
      </main>
    </div>
  );
}
