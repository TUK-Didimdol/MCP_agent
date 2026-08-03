"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Header } from "../components/Header";
import { ProcessingState } from "../components/ProcessingState";
import { useAnalysis, type AnalysisState } from "../hooks/useAnalysis";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";
const ANALYZE_API_TOKEN = process.env.NEXT_PUBLIC_ANALYZE_API_TOKEN || "";
const MAX_COMPARE = 3;

type ComparisonMetrics = {
  total_candidates: number;
  passed_candidates: number;
  avg_soft_score: number | null;
  max_floor_area: number;
  building_fit: number | null;
  rent_rate: number | null;
  rent_matched_candidates: number;
  rent_sample_candidates: number;
  rent_markets: string[];
};

type ComparisonScores = {
  demand: number | null;
  supply: number | null;
  building: number | null;
  rent: number | null;
  total: number | null;
};

type ComparisonRepresentative = {
  address: string;
  final_reason: string;
  soft_score: number | null;
  floor_area: number | null;
  rent_market: string;
  rent_rate: number | null;
  estimated_monthly_rent_won: number | null;
};

type ComparisonRegion = {
  run_id: string;
  district: string;
  status: string;
  eligible: boolean;
  exclusion_reason: string;
  representative: ComparisonRepresentative | null;
  metrics: ComparisonMetrics;
  scores: ComparisonScores;
  decision: string;
  focus: string;
};

type ComparisonRecommendation = {
  status: string;
  districts: string[];
  reason: string;
  formula: string;
  score_gap: number | null;
};

type ComparisonResponse = {
  regions: ComparisonRegion[];
  recommendation: ComparisonRecommendation;
  warnings: string[];
};

type ComparisonCandidate = {
  address?: unknown;
  final_reason?: unknown;
  soft_score?: unknown;
  floor_area?: unknown;
  rent_market?: unknown;
  rent_rate_thousand_sqm?: unknown;
  estimated_monthly_rent_won?: unknown;
};

type ComparisonApiCandidateStats = {
  raw_count?: unknown;
  district_match_count?: unknown;
  passed_count?: unknown;
};

type ComparisonApiDemand = {
  score?: unknown;
};

type ComparisonApiCandidateAvailability = {
  score?: unknown;
  passed_count?: unknown;
};

type ComparisonApiBuildingFit = {
  score?: unknown;
};

type ComparisonApiRent = {
  score?: unknown;
  representative_rate_thousand_sqm?: unknown;
  sample_count?: unknown;
  matched_count?: unknown;
  markets?: unknown;
};

type ComparisonRequestState =
  | { key: string; status: "idle"; data: null; error: null }
  | { key: string; status: "loading"; data: null; error: null }
  | { key: string; status: "done"; data: ComparisonResponse; error: null }
  | { key: string; status: "error"; data: null; error: string };

type DistrictResult = {
  district: string;
  runId: string;
  analysis: AnalysisState;
  comparison: ComparisonRegion | null;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readString(record: Record<string, unknown>, keys: string[], fallback = "") {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return fallback;
}

function readNumber(record: Record<string, unknown>, keys: string[], fallback = 0) {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string" && value.trim()) {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) return parsed;
    }
  }
  return fallback;
}

function readNullableNumber(record: Record<string, unknown>, keys: string[]) {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string" && value.trim()) {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) return parsed;
    }
  }
  return null;
}

function readDistricts(record: Record<string, unknown>) {
  const value = record.recommended_districts ?? record.districts ?? record.district;
  if (Array.isArray(value)) {
    return value.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
  }
  return typeof value === "string" && value.trim() ? [value.trim()] : [];
}

function formatFormula(value: unknown) {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    return value.filter((item): item is string => typeof item === "string").join(" + ");
  }
  if (isRecord(value)) {
    const finalScore = isRecord(value.final_score) ? value.final_score : null;
    if (finalScore) {
      const demand = isRecord(finalScore.district_demand) ? finalScore.district_demand : {};
      const supply = isRecord(finalScore.candidate_availability) ? finalScore.candidate_availability : {};
      const building = isRecord(finalScore.building_fit) ? finalScore.building_fit : {};
      const rent = isRecord(finalScore.rent) ? finalScore.rent : {};
      const demandWeight = readNumber(demand, ["weight"], 55);
      const supplyWeight = readNumber(supply, ["weight"], 20);
      const buildingWeight = readNumber(building, ["weight"], 25);
      const rentWeight = readNumber(rent, ["weight"], 0);
      const rentFormula = isRecord(value.rent) ? value.rent : {};
      const seoulMinRate = readNullableNumber(rentFormula, ["seoul_min_rate_thousand_sqm"]);
      const seoulMinMarkets = Array.isArray(rentFormula.seoul_min_markets)
        ? rentFormula.seoul_min_markets.filter(
            (market): market is string => typeof market === "string" && market.trim().length > 0,
          )
        : [];
      const rentBaseline = seoulMinRate != null
        ? ` · 서울 최저 기준 ${seoulMinMarkets.join(" · ") || "상세 조사상권"} ${(seoulMinRate / 10).toFixed(1)}만원/㎡·월`
        : "";
      return rentWeight > 0
        ? `지역 수요 ${demandWeight}% · 후보 확보력 ${supplyWeight}% · 건물 적합도 ${buildingWeight}% · 임대료 ${rentWeight}%${rentBaseline}`
        : `지역 수요 ${demandWeight}% · 후보 확보력 ${supplyWeight}% · 건물 적합도 ${buildingWeight}%`;
    }
    return Object.entries(value)
      .filter(([, weight]) => typeof weight === "number" || typeof weight === "string")
      .map(([name, weight]) => `${name} ${weight}`)
      .join(" · ");
  }
  return "수요 50% · 후보 확보력 20% · 건물 적합도 20% · 임대료 10%";
}

function normalizeComparison(raw: unknown): ComparisonResponse {
  if (!isRecord(raw) || !Array.isArray(raw.regions)) {
    throw new Error("비교 결과 형식이 올바르지 않습니다.");
  }

  const regions = raw.regions.flatMap((item): ComparisonRegion[] => {
    if (!isRecord(item)) return [];
    const candidateStats: ComparisonApiCandidateStats = isRecord(item.candidate_stats)
      ? item.candidate_stats
      : {};
    const demand: ComparisonApiDemand = isRecord(item.demand) ? item.demand : {};
    const availability: ComparisonApiCandidateAvailability = isRecord(item.candidate_availability)
      ? item.candidate_availability
      : {};
    const buildingFit: ComparisonApiBuildingFit = isRecord(item.building_fit) ? item.building_fit : {};
    const rent: ComparisonApiRent = isRecord(item.rent) ? item.rent : {};
    const top3: ComparisonCandidate[] = Array.isArray(item.top3)
      ? item.top3.filter((candidate): candidate is Record<string, unknown> => isRecord(candidate))
      : [];
    const runId = readString(item, ["run_id", "runId"]);
    const district = readString(item, ["district", "region"]);
    if (!runId && !district) return [];

    const softScores = top3
      .map((candidate) => readNullableNumber(candidate, ["soft_score"]))
      .filter((score): score is number => score !== null);
    const floorAreas = top3
      .map((candidate) => readNullableNumber(candidate, ["floor_area"]))
      .filter((area): area is number => area !== null);
    const eligible = typeof item.eligible === "boolean" ? item.eligible : true;
    const exclusionReason = readString(item, ["exclusion_reason"]);
    const passedCandidates = readNumber(
      availability as Record<string, unknown>,
      ["passed_count"],
      readNumber(candidateStats as Record<string, unknown>, ["passed_count"]),
    );
    const districtCandidates = readNumber(
      candidateStats as Record<string, unknown>,
      ["district_match_count"],
      readNumber(candidateStats as Record<string, unknown>, ["raw_count"], passedCandidates),
    );
    const demandScore = readNullableNumber(demand as Record<string, unknown>, ["score"]);
    const supplyScore = readNullableNumber(availability as Record<string, unknown>, ["score"]);
    const buildingScore = readNullableNumber(buildingFit as Record<string, unknown>, ["score"]);
    const rentScore = readNullableNumber(rent as Record<string, unknown>, ["score"]);
    const rentRate = readNullableNumber(
      rent as Record<string, unknown>,
      ["representative_rate_thousand_sqm"],
    );
    const rentSampleCandidates = readNumber(rent as Record<string, unknown>, ["sample_count"]);
    const rentMatchedCandidates = readNumber(rent as Record<string, unknown>, ["matched_count"]);
    const rentMarkets = Array.isArray(rent.markets)
      ? rent.markets.filter((market): market is string => typeof market === "string" && market.trim().length > 0)
      : [];
    const totalScore = readNullableNumber(item, ["final_score"]);
    const representativeCandidate = top3[0];
    const representativeAddress = representativeCandidate
      ? readString(representativeCandidate, ["address"])
      : "";
    const representative = representativeAddress && representativeCandidate
      ? {
          address: representativeAddress,
          final_reason: readString(representativeCandidate, ["final_reason"]),
          soft_score: readNullableNumber(representativeCandidate, ["soft_score"]),
          floor_area: readNullableNumber(representativeCandidate, ["floor_area"]),
          rent_market: readString(representativeCandidate, ["rent_market"]),
          rent_rate: readNullableNumber(representativeCandidate, ["rent_rate_thousand_sqm"]),
          estimated_monthly_rent_won: readNullableNumber(
            representativeCandidate,
            ["estimated_monthly_rent_won"],
          ),
        }
      : null;
    const decision = !eligible
      ? "비교 제외"
      : totalScore == null
        ? "계산 불가"
        : totalScore >= 80
          ? "우선 검토"
          : totalScore >= 65
            ? "조건부 검토"
            : "보완 필요";
    const focus = exclusionReason
      || (passedCandidates < 3
        ? "요청 지역 안에서 확보된 통과 후보가 적어 추가 후보 탐색이 필요합니다."
        : buildingScore != null && buildingScore < 50
          ? "수요보다 건물 조건이 약하므로 연면적과 층 구성을 우선 확인해 주세요."
          : "지역 수요와 후보 확보력, 건물 조건을 함께 반영한 결과입니다.");

    return [
      {
        run_id: runId,
        district,
        status: readString(item, ["run_status", "status"], "done"),
        eligible,
        exclusion_reason: exclusionReason,
        representative,
        metrics: {
          total_candidates: Math.max(districtCandidates, passedCandidates),
          passed_candidates: passedCandidates,
          avg_soft_score: softScores.length > 0
            ? softScores.reduce((sum, score) => sum + score, 0) / softScores.length
            : null,
          max_floor_area: floorAreas.length > 0 ? Math.max(...floorAreas) : 0,
          building_fit: buildingScore,
          rent_rate: rentRate,
          rent_matched_candidates: rentMatchedCandidates,
          rent_sample_candidates: rentSampleCandidates,
          rent_markets: rentMarkets,
        },
        scores: {
          demand: demandScore,
          supply: supplyScore,
          building: buildingScore,
          rent: rentScore,
          total: totalScore,
        },
        decision,
        focus,
      },
    ];
  });

  if (regions.length === 0) {
    throw new Error("비교 가능한 지역 결과가 없습니다.");
  }

  const recommendation = isRecord(raw.recommendation) ? raw.recommendation : {};
  return {
    regions,
    recommendation: {
      status: readString(recommendation, ["status"]),
      districts: readDistricts(recommendation),
      reason: readString(recommendation, ["message", "reason", "summary"]),
      formula: formatFormula(raw.formula),
      score_gap: readNullableNumber(recommendation, ["score_gap"]),
    },
    warnings: Array.isArray(raw.warnings)
      ? raw.warnings.filter((warning): warning is string => typeof warning === "string" && warning.trim().length > 0)
      : [],
  };
}

function formatNumber(value: number) {
  return Math.round(value).toLocaleString();
}

function formatMonthlyRent(value: number | null) {
  return value == null ? "확인 필요" : `약 ${Math.round(value / 10_000).toLocaleString()}만원/월`;
}

function formatScore(value: number | null | undefined) {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(1) : "-";
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2">
      <p className="text-[11px] text-[var(--muted)]">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-[var(--foreground)]">{value}</p>
    </div>
  );
}

function ScoreBar({ label, value }: { label: string; value: number | null }) {
  const width = value == null ? 0 : Math.max(0, Math.min(value, 100));
  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-[11px]">
        <span className="text-[var(--muted)]">{label}</span>
        <span className="font-semibold tabular-nums text-[var(--foreground)]">{formatScore(value)}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-[var(--border)]">
        <div className="h-full rounded-full bg-[var(--accent)]" style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}

function leadingDistricts(regions: ComparisonRegion[], score: keyof ComparisonScores) {
  const scored = regions.filter(
    (region) => region.eligible && region.scores[score] != null,
  );
  if (scored.length === 0) return "확인 필요";
  const best = Math.max(...scored.map((region) => region.scores[score] ?? -1));
  return scored
    .filter((region) => Math.abs((region.scores[score] ?? -1) - best) < 0.01)
    .map((region) => region.district)
    .join(" · ");
}

function recommendedDistricts(data: ComparisonResponse) {
  if (data.recommendation.districts.length > 0) return data.recommendation.districts;
  if (data.recommendation.status === "insufficient_data") return [];
  const sorted = data.regions
    .filter((region) => region.eligible && region.scores.total != null)
    .sort((a, b) => (b.scores.total ?? -1) - (a.scores.total ?? -1));
  if (sorted.length === 0) return [];
  const bestScore = sorted[0].scores.total ?? 0;
  return sorted
    .filter((region) => bestScore - (region.scores.total ?? 0) < 1)
    .map((region) => region.district);
}

function ComparisonBrief({ data }: { data: ComparisonResponse }) {
  const winners = recommendedDistricts(data);
  const demandLeader = leadingDistricts(data.regions, "demand");
  const supplyLeader = leadingDistricts(data.regions, "supply");
  const buildingLeader = leadingDistricts(data.regions, "building");
  const rentLeader = leadingDistricts(data.regions, "rent");
  const label = winners.length > 1
    ? `${winners.join(" · ")} 공동 우선 검토`
    : winners[0] || "비교 가능한 지역 부족";

  return (
    <section className="mb-6 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">비교 결론</h2>
        <p className="mt-1 text-xs text-[var(--muted)]">{data.recommendation.formula}</p>
      </div>

      <div className="grid gap-3 lg:grid-cols-[1.2fr_2fr]">
        <div className="rounded-xl border border-[var(--accent)]/40 bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">
            {winners.length > 1 ? "공동 우선 선택지" : "우선 선택지"}
          </p>
          <p className="mt-1 text-xl font-bold text-[var(--accent)]">{label}</p>
          <p className="mt-2 text-sm leading-relaxed text-[var(--foreground)]/80">
            {data.recommendation.reason || "동일한 기준으로 수요, 후보 확보력, 건물 적합도, 임대료를 비교한 결과입니다."}
          </p>
          {data.recommendation.score_gap != null && winners.length === 1 && (
            <p className="mt-2 text-xs text-[var(--muted)]">
              2순위 지역과의 점수 차이: {formatScore(data.recommendation.score_gap)}점
            </p>
          )}
        </div>

        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <Metric label="수요 우위" value={demandLeader} />
          <Metric label="후보 확보력 우위" value={supplyLeader} />
          <Metric label="건물 적합도 우위" value={buildingLeader} />
          <Metric label="임대료 우위" value={rentLeader} />
        </div>
      </div>

      <div className="mt-4 overflow-x-auto rounded-xl border border-[var(--border)]">
        <table className="w-full min-w-[780px] text-left text-xs">
          <thead className="bg-[var(--background)] text-[var(--muted)]">
            <tr>
              <th className="px-3 py-2 font-medium">지역</th>
              <th className="px-3 py-2 text-right font-medium">수요 점수</th>
              <th className="px-3 py-2 text-right font-medium">후보 확보력</th>
              <th className="px-3 py-2 text-right font-medium">건물 적합도</th>
              <th className="px-3 py-2 text-right font-medium">임대료 점수</th>
              <th className="px-3 py-2 text-right font-medium">고유 통과/지역 수집</th>
              <th className="px-3 py-2 text-right font-medium">종합 점수</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border)]">
            {data.regions
              .slice()
              .sort((a, b) => (b.scores.total ?? -1) - (a.scores.total ?? -1))
              .map((region) => (
                <tr key={region.run_id || region.district}>
                  <td className="px-3 py-2 font-semibold text-[var(--foreground)]">
                    {region.district || "지역 확인 불가"}
                    {!region.eligible && (
                      <span className="ml-2 rounded-full bg-red-100 px-2 py-0.5 text-[10px] text-red-700 dark:bg-red-950 dark:text-red-300">
                        비교 제외
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[var(--muted)]">
                    {formatScore(region.scores.demand)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[var(--muted)]">
                    {formatScore(region.scores.supply)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[var(--muted)]">
                    {formatScore(region.scores.building)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[var(--muted)]">
                    {formatScore(region.scores.rent)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-[var(--muted)]">
                    {formatNumber(region.metrics.passed_candidates)}/{formatNumber(region.metrics.total_candidates)}
                  </td>
                  <td className="px-3 py-2 text-right text-sm font-bold tabular-nums text-[var(--accent)]">
                    {formatScore(region.scores.total)}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      {data.warnings.length > 0 && (
        <details className="mt-3 rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2">
          <summary className="cursor-pointer text-xs font-medium text-[var(--muted)]">
            비교 시 확인할 사항 {data.warnings.length}건
          </summary>
          <ul className="mt-2 space-y-1 pl-4 text-xs leading-relaxed text-[var(--muted)]">
            {data.warnings.map((warning, index) => (
              <li key={`${warning}-${index}`} className="list-disc">{warning}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function ComparisonPanel({ state, onRetry }: { state: ComparisonRequestState; onRetry: () => void }) {
  if (state.status === "done") return <ComparisonBrief data={state.data} />;

  if (state.status === "error") {
    return (
      <section className="mb-6 rounded-2xl border border-red-200 bg-red-50 px-5 py-4 dark:border-red-900/50 dark:bg-red-950/50">
        <p className="text-sm font-semibold text-red-700 dark:text-red-300">지역 비교 점수를 불러오지 못했습니다.</p>
        <p className="mt-1 text-xs text-red-600 dark:text-red-400">{state.error}</p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 rounded-lg border border-red-300 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 dark:border-red-800 dark:text-red-300 dark:hover:bg-red-950"
        >
          다시 계산
        </button>
      </section>
    );
  }

  return (
    <section className="mb-6 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <p className="text-sm font-semibold text-[var(--foreground)]">지역 비교 점수 계산 중...</p>
      <p className="mt-1 text-xs text-[var(--muted)]">
        모든 지역 분석이 끝난 뒤 동일한 기준으로 수요, 후보 확보력, 건물 적합도, 임대료를 계산합니다.
      </p>
      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-[var(--border)]">
        <div className="h-full w-2/5 animate-pulse-bar rounded-full bg-[var(--accent)]" />
      </div>
    </section>
  );
}

function DistrictColumn({ result, returnTo }: { result: DistrictResult; returnTo: string }) {
  const { district, runId, analysis, comparison } = result;
  const top1 = comparison?.representative ?? null;
  const displayDistrict = comparison?.district || district;

  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <p className="text-base font-semibold text-[var(--foreground)]">{displayDistrict}</p>
          <p className="mt-1 text-xs text-[var(--muted)]">
            {analysis.status === "done"
              ? comparison
                ? `${Math.min(comparison.metrics.passed_candidates, 3)}개 지역 내 비교 후보`
                : "지역 내 비교 후보 확인 중"
              : "분석 진행 중"}
          </p>
        </div>
        {comparison && (
          <span className="rounded-full border border-[var(--border)] bg-[var(--background)] px-3 py-1 text-xs font-semibold text-[var(--foreground)]">
            {comparison.decision || `${formatScore(comparison.scores.total)}점`}
          </span>
        )}
      </div>

      {(analysis.status === "idle" || analysis.status === "processing") && <ProcessingState step={analysis.step} />}

      {analysis.status === "error" && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
          {analysis.error}
        </div>
      )}

      {analysis.status === "done" && (
        <div>
          {top1 ? (
            <div className="space-y-4">
              <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
                <p className="text-xs font-medium text-[var(--muted)]">대표 후보</p>
                <p className="mt-1 text-sm font-semibold leading-snug text-[var(--foreground)]">{top1.address}</p>
                <p className="mt-2 text-xs leading-relaxed text-[var(--muted)]">
                  {comparison?.focus || top1.final_reason || "후보의 현장 조건과 운영 동선을 추가로 확인해 주세요."}
                </p>
                {top1.rent_market && (
                  <p className="mt-2 text-[11px] leading-relaxed text-[var(--muted)]">
                    {top1.rent_market} {top1.rent_rate != null ? `${(top1.rent_rate / 10).toFixed(1)}만원/㎡·월` : ""}
                    {top1.estimated_monthly_rent_won != null && ` · 월 환산 ${formatMonthlyRent(top1.estimated_monthly_rent_won)}`}
                  </p>
                )}
              </div>

              {comparison && !comparison.eligible ? (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-relaxed text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-300">
                  {comparison.exclusion_reason || "이 지역은 비교 점수 계산에서 제외되었습니다."}
                </div>
              ) : comparison ? (
                <>
                  <div className="space-y-3 rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
                    <ScoreBar label="수요 점수" value={comparison.scores.demand} />
                    <ScoreBar label="후보 확보력" value={comparison.scores.supply} />
                    <ScoreBar label="건물 적합도" value={comparison.scores.building} />
                    <ScoreBar label="임대료 점수" value={comparison.scores.rent} />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <Metric
                      label="고유 통과/지역 수집"
                      value={`${formatNumber(comparison.metrics.passed_candidates)}/${formatNumber(comparison.metrics.total_candidates)}개`}
                    />
                    <Metric label="평균 Soft Score" value={`${formatScore(comparison.metrics.avg_soft_score)}점`} />
                    <Metric label="건물 적합도" value={`${formatScore(comparison.metrics.building_fit)}점`} />
                    <Metric
                      label="TOP3 최대 연면적"
                      value={
                        comparison.metrics.max_floor_area > 0
                          ? `${formatNumber(comparison.metrics.max_floor_area)}㎡`
                          : "확인 필요"
                      }
                    />
                    <Metric
                      label="대표 단위임대료"
                      value={
                        comparison.metrics.rent_rate != null
                          ? `${(comparison.metrics.rent_rate / 10).toFixed(1)}만원/㎡·월`
                          : "확인 필요"
                      }
                    />
                    <Metric
                      label="임대료 매칭 후보"
                      value={`${formatNumber(comparison.metrics.rent_matched_candidates)}/${formatNumber(comparison.metrics.rent_sample_candidates)}개`}
                    />
                  </div>
                </>
              ) : null}
            </div>
          ) : (
            <p className="mb-4 text-sm text-[var(--muted)]">
              {comparison
                ? comparison.exclusion_reason || "요청 지역 안에 비교용 통과 후보가 없습니다."
                : "비교 점수 계산 후 요청 지역 안의 대표 후보를 표시합니다."}
            </p>
          )}

          <Link
            href={{ pathname: `/results/${runId}`, query: { returnTo } }}
            className="mt-5 inline-block rounded-lg border border-[var(--border)] px-4 py-2 text-sm font-medium text-[var(--foreground)] hover:bg-[var(--background)]"
          >
            전체 결과 보기
          </Link>
        </div>
      )}
    </div>
  );
}

function findComparisonRegion(data: ComparisonResponse | null, runId: string, district: string) {
  if (!data) return null;
  return (
    data.regions.find((region) => region.run_id === runId) ??
    data.regions.find((region) => region.district === district) ??
    null
  );
}

function CompareContent() {
  const searchParams = useSearchParams();
  const idParam = searchParams.get("ids") || "";
  const districtParam = searchParams.get("districts") || "";
  const ids = idParam.split(",").map((value) => value.trim()).filter(Boolean).slice(0, MAX_COMPARE);
  const districts = districtParam.split(",").map((value) => value.trim()).filter(Boolean).slice(0, MAX_COMPARE);
  const analysis0 = useAnalysis(ids[0] ?? null);
  const analysis1 = useAnalysis(ids[1] ?? null);
  const analysis2 = useAnalysis(ids[2] ?? null);
  const analyses = [analysis0, analysis1, analysis2];
  const allSettled = ids.length >= 2 && ids.every((_, index) => {
    if (analyses[index].runId !== ids[index]) return false;
    const status = analyses[index].status;
    return status === "done" || status === "error";
  });
  const runIdsKey = ids.join(",");
  const [attempt, setAttempt] = useState(0);
  const [comparisonState, setComparisonState] = useState<ComparisonRequestState>({
    key: "",
    status: "idle",
    data: null,
    error: null,
  });
  const requestedKeys = useRef(new Set<string>());
  const latestRequestKey = useRef("");

  useEffect(() => {
    const requestKey = `${runIdsKey}:${attempt}`;
    latestRequestKey.current = requestKey;
    if (!allSettled || ids.length < 2) return;
    if (requestedKeys.current.has(requestKey)) return;
    requestedKeys.current.add(requestKey);

    queueMicrotask(() => {
      setComparisonState({ key: requestKey, status: "loading", data: null, error: null });
    });

    const params = new URLSearchParams({ run_ids: runIdsKey });
    const headers: HeadersInit = {};
    if (ANALYZE_API_TOKEN) headers["X-API-Key"] = ANALYZE_API_TOKEN;

    void fetch(`${API_URL}/compare?${params.toString()}`, { headers })
      .then(async (response) => {
        const body: unknown = await response.json().catch(() => null);
        if (!response.ok) {
          const detail = isRecord(body) ? readString(body, ["detail", "error"]) : "";
          throw new Error(detail || "지역 비교 요청을 처리할 수 없습니다.");
        }
        return normalizeComparison(body);
      })
      .then((data) => {
        if (latestRequestKey.current !== requestKey) return;
        setComparisonState({ key: requestKey, status: "done", data, error: null });
      })
      .catch((error: unknown) => {
        if (latestRequestKey.current !== requestKey) return;
        setComparisonState({
          key: requestKey,
          status: "error",
          data: null,
          error: error instanceof Error ? error.message : "서버에 연결할 수 없습니다.",
        });
      });
  }, [allSettled, attempt, runIdsKey, ids.length]);

  if (ids.length < 2) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
        <p className="text-sm font-semibold text-[var(--foreground)]">비교할 분석 정보가 부족합니다.</p>
        <p className="mt-1 text-xs text-[var(--muted)]">두 개 이상의 지역을 선택해 처음부터 다시 분석해 주세요.</p>
        <Link
          href="/"
          className="mt-4 inline-block rounded-lg border border-[var(--border)] px-4 py-2 text-sm font-medium text-[var(--foreground)]"
        >
          지역 다시 선택
        </Link>
      </div>
    );
  }

  const activeKey = `${runIdsKey}:${attempt}`;
  const activeComparison = comparisonState.key === activeKey ? comparisonState.data : null;
  const returnTo = `/compare?${searchParams.toString()}`;
  const results: DistrictResult[] = ids.map((runId, index) => {
    const district = districts[index] || `지역 ${index + 1}`;
    return {
      district,
      runId,
      analysis: analyses[index],
      comparison: findComparisonRegion(activeComparison, runId, district),
    };
  });

  return (
    <>
      {allSettled && (
        <ComparisonPanel
          state={comparisonState.key === activeKey ? comparisonState : { key: activeKey, status: "idle", data: null, error: null }}
          onRetry={() => setAttempt((value) => value + 1)}
        />
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {results.map((result) => (
          <DistrictColumn key={result.runId} result={result} returnTo={returnTo} />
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
            동일한 기준으로 수요, 후보 확보력, 건물 적합도, 2026년 1분기 임대료를 계산해 지역별 강점과 한계를 비교합니다.
          </p>
        </div>
        <Suspense fallback={<p className="text-sm text-[var(--muted)]">비교 정보를 불러오는 중...</p>}>
          <CompareContent />
        </Suspense>
      </main>
    </div>
  );
}
