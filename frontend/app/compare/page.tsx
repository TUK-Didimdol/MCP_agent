"use client";

import { Suspense } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Header } from "../components/Header";
import { ProcessingState } from "../components/ProcessingState";
import { useAnalysis, type AnalysisState } from "../hooks/useAnalysis";
import type { Candidate } from "../components/CandidateCard";

type DistrictResult = {
  district: string;
  runId: string | null;
  analysis: AnalysisState;
  summary: ReturnType<typeof buildSummary>;
};

function average(values: number[]) {
  if (values.length === 0) return 0;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function formatNumber(value: number) {
  return Math.round(value).toLocaleString();
}

function bestBy<T>(items: T[], getValue: (item: T) => number) {
  return items.reduce<T | null>((best, item) => {
    if (!best) return item;
    return getValue(item) > getValue(best) ? item : best;
  }, null);
}

function buildSummary(top3: Candidate[]) {
  const top1 = top3[0];
  const top2 = top3[1];
  const avgScore = average(top3.map((c) => c.soft_score));
  const avgPopDensity = average(top3.map((c) => c.pop_density));
  const avgWorkerRatio = average(top3.map((c) => c.worker_ratio));
  const maxFloorArea = Math.max(...top3.map((c) => c.floor_area ?? 0));
  const scoreGap = top1 && top2 ? top1.soft_score - top2.soft_score : null;
  const portfolioScore =
    avgScore * 0.45 +
    Math.min(avgPopDensity / 60000, 1) * 30 +
    Math.min(avgWorkerRatio / 0.7, 1) * 15 +
    Math.min(maxFloorArea / 100000, 1) * 10;

  const decision =
    !top1
      ? "후보 없음"
      : top1.soft_score >= 80
        ? "우선 검토"
        : top1.soft_score >= 65
          ? "조건부 검토"
          : "보완 필요";

  const focus =
    scoreGap != null && scoreGap < 3
      ? "상위 후보 간 우열이 작아 현장 조건 비교가 중요합니다."
      : maxFloorArea >= 1000
        ? "대형 면적 후보를 확보할 가능성이 있습니다."
        : avgWorkerRatio >= 0.3
          ? "직장인 수요 기반의 즉시배송 거점성이 강합니다."
          : "생활권 수요와 접근성 확인이 우선입니다.";

  return {
    top1,
    avgScore,
    avgPopDensity,
    avgWorkerRatio,
    maxFloorArea,
    scoreGap,
    portfolioScore,
    decision,
    focus,
  };
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2">
      <p className="text-[11px] text-[var(--muted)]">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-[var(--foreground)]">{value}</p>
    </div>
  );
}

function CompareBrief({ results }: { results: DistrictResult[] }) {
  const done = results.filter((item) => item.analysis.status === "done" && item.summary.top1);
  const allSettled = results.every((item) => item.analysis.status === "done" || item.analysis.status === "error");

  if (!allSettled || done.length < 2) return null;

  const recommended = bestBy(done, (item) => item.summary.portfolioScore);
  const demandLeader = bestBy(done, (item) => item.summary.avgPopDensity);
  const workerLeader = bestBy(done, (item) => item.summary.avgWorkerRatio);
  const spaceLeader = bestBy(done, (item) => item.summary.maxFloorArea);
  const stableLeader = bestBy(done, (item) => item.summary.avgScore);
  if (!recommended) return null;

  const reasons = [
    demandLeader?.district === recommended.district ? "수요 밀도" : null,
    workerLeader?.district === recommended.district ? "직장인 비율" : null,
    spaceLeader?.district === recommended.district ? "건물 규모" : null,
    stableLeader?.district === recommended.district ? "후보 안정성" : null,
  ].filter(Boolean);

  return (
    <section className="mb-6 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">비교 결론</h2>
        <p className="mt-1 text-xs text-[var(--muted)]">
          단일 지역 점수가 아니라, 선택지 간 상대 우위와 역할을 기준으로 요약합니다.
        </p>
      </div>

      <div className="grid gap-3 lg:grid-cols-[1.2fr_2fr]">
        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">우선 선택지</p>
          <p className="mt-1 text-2xl font-bold text-[var(--accent)]">{recommended.district}</p>
          <p className="mt-2 text-sm leading-relaxed text-[var(--foreground)]/80">
            {reasons.length > 0
              ? `${reasons.join(", ")}에서 비교 우위가 있어 먼저 검토할 만합니다.`
              : "여러 지표가 고르게 높아 우선 검토 대상으로 적합합니다."}
          </p>
        </div>

        <div className="grid gap-2 sm:grid-cols-2">
          <Metric label="수요 중심 후보" value={demandLeader ? demandLeader.district : "확인 필요"} />
          <Metric label="직장인 수요 후보" value={workerLeader ? workerLeader.district : "확인 필요"} />
          <Metric label="대형 공간 후보" value={spaceLeader ? spaceLeader.district : "확인 필요"} />
          <Metric label="점수 안정 후보" value={stableLeader ? stableLeader.district : "확인 필요"} />
        </div>
      </div>

      <div className="mt-4 overflow-hidden rounded-xl border border-[var(--border)]">
        <table className="w-full text-left text-xs">
          <thead className="bg-[var(--background)] text-[var(--muted)]">
            <tr>
              <th className="px-3 py-2 font-medium">지역</th>
              <th className="px-3 py-2 font-medium">비교 점수</th>
              <th className="px-3 py-2 font-medium">대표 강점</th>
              <th className="px-3 py-2 font-medium">주의 포인트</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border)]">
            {done
              .slice()
              .sort((a, b) => b.summary.portfolioScore - a.summary.portfolioScore)
              .map((item) => (
                <tr key={item.district}>
                  <td className="px-3 py-2 font-semibold text-[var(--foreground)]">{item.district}</td>
                  <td className="px-3 py-2 text-[var(--foreground)]">
                    {item.summary.portfolioScore.toFixed(1)}
                  </td>
                  <td className="px-3 py-2 text-[var(--muted)]">{describeStrength(item, done)}</td>
                  <td className="px-3 py-2 text-[var(--muted)]">{describeRisk(item)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function describeStrength(item: DistrictResult, all: DistrictResult[]) {
  const demandLeader = bestBy(all, (result) => result.summary.avgPopDensity);
  const workerLeader = bestBy(all, (result) => result.summary.avgWorkerRatio);
  const spaceLeader = bestBy(all, (result) => result.summary.maxFloorArea);
  if (spaceLeader?.district === item.district) return "확보 가능한 건물 규모";
  if (demandLeader?.district === item.district) return "평균 수요 밀도";
  if (workerLeader?.district === item.district) return "직장인 기반 수요";
  return "균형형 후보";
}

function describeRisk(item: DistrictResult) {
  if (!item.summary.top1) return "후보 부족";
  if (item.summary.scoreGap != null && item.summary.scoreGap < 3) return "상위 후보 간 차이가 작음";
  if (item.summary.maxFloorArea <= 0) return "건물 규모 확인 필요";
  if (item.summary.avgPopDensity < 3000) return "생활인구 지표 보수적 검토";
  return "임대 조건과 현장 동선 확인";
}

function DistrictColumn({ result }: { result: DistrictResult }) {
  const { district, runId, analysis, summary } = result;

  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <p className="text-base font-semibold text-[var(--foreground)]">{district}</p>
          <p className="mt-1 text-xs text-[var(--muted)]">
            {analysis.status === "done" ? `${analysis.top3.length}개 추천 후보 기준` : "분석 진행 중"}
          </p>
        </div>
        {analysis.status === "done" && (
          <span className="rounded-full border border-[var(--border)] bg-[var(--background)] px-3 py-1 text-xs font-semibold text-[var(--foreground)]">
            {summary.decision}
          </span>
        )}
      </div>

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
          {summary.top1 ? (
            <div className="space-y-4">
              <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
                <p className="text-xs font-medium text-[var(--muted)]">대표 후보</p>
                <p className="mt-1 text-sm font-semibold leading-snug text-[var(--foreground)]">
                  {summary.top1.address}
                </p>
                <p className="mt-2 text-xs leading-relaxed text-[var(--muted)]">{summary.focus}</p>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <Metric label="후보 안정성" value={`평균 ${summary.avgScore.toFixed(1)}점`} />
                <Metric label="수요 밀도" value={`${formatNumber(summary.avgPopDensity)}명`} />
                <Metric label="직장인 비율" value={`${(summary.avgWorkerRatio * 100).toFixed(1)}%`} />
                <Metric
                  label="최대 연면적"
                  value={summary.maxFloorArea > 0 ? `${formatNumber(summary.maxFloorArea)}㎡` : "확인 필요"}
                />
              </div>
            </div>
          ) : (
            <p className="mb-4 text-sm text-[var(--muted)]">조건에 맞는 후보가 없습니다.</p>
          )}

          {runId && (
            <Link
              href={`/results/${runId}`}
              className="mt-5 inline-block rounded-lg border border-[var(--border)] px-4 py-2 text-sm font-medium text-[var(--foreground)] hover:bg-[var(--background)]"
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
  const analysis0 = useAnalysis(ids[0] ?? null);
  const analysis1 = useAnalysis(ids[1] ?? null);
  const analysis2 = useAnalysis(ids[2] ?? null);
  const analyses = [analysis0, analysis1, analysis2];
  const results = districts.map((district, i) => {
    const runId = ids[i] ?? null;
    const analysis = analyses[i];
    return {
      district,
      runId,
      analysis,
      summary: buildSummary(analysis.top3),
    };
  });

  if (districts.length === 0) {
    return (
      <p className="text-sm text-[var(--muted)]">
        비교할 지역 정보가 없습니다. 처음부터 다시 선택해주세요.
      </p>
    );
  }

  return (
    <>
      <CompareBrief results={results} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {results.map((result) => (
          <DistrictColumn key={result.district} result={result} />
        ))}
      </div>
    </>
  );
}

export default function ComparePage() {
  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-6xl px-4 py-10">
        <div className="mb-6">
          <h1 className="text-xl font-semibold text-[var(--foreground)]">지역 간 MFC 비교</h1>
          <p className="mt-1 text-sm text-[var(--muted)]">
            단일 점수보다 후보 폭, 수요 성격, 건물 규모와 지역별 역할을 함께 비교합니다.
          </p>
        </div>
        <Suspense fallback={<p className="text-sm text-[var(--muted)]">불러오는 중...</p>}>
          <CompareContent />
        </Suspense>
      </main>
    </div>
  );
}
