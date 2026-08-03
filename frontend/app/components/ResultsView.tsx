"use client";

import { useCallback, useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import { CandidateCard, type Candidate, type CandidateCardData } from "./CandidateCard";
import {
  CandidateMap,
  type MapCandidate,
  type MapFocusTarget,
} from "./CandidateMap";
import { RejectedList } from "./RejectedList";
import { WebInsights } from "./WebInsights";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";
const SHOW_AI_RAW_REPORT = process.env.NEXT_PUBLIC_SHOW_AI_RAW_REPORT === "true";

type Props = {
  runId: string;
  top3: Candidate[];
  result: string | null;
};

type AdditionalCandidate = Omit<
  Candidate,
  "final_rank" | "final_reason" | "pop_density" | "worker_ratio" | "floor_area" | "floors" | "basement_floors"
> & {
  final_rank: number | null;
  geocode_source?: string | null;
  pop_density?: number | null;
  worker_ratio?: number | null;
  floor_area?: number | null;
  floors?: number | null;
  basement_floors?: number | null;
};

function toFiniteNumber(value: unknown): number | null {
  if (value == null) return null;
  const numberValue = typeof value === "number" ? value : Number(value);
  return Number.isFinite(numberValue) ? numberValue : null;
}

function formatPopulation(value: unknown) {
  const numberValue = toFiniteNumber(value);
  return numberValue == null
    ? "배후 인구 데이터 없음"
    : `배후 인구 ${Math.round(numberValue).toLocaleString()}명`;
}

function formatWorkerRatio(value: unknown) {
  const numberValue = toFiniteNumber(value);
  return numberValue == null
    ? "20~59세 비율 데이터 없음"
    : `20~59세 비율 ${(numberValue * 100).toFixed(1)}%`;
}

function formatFloorArea(value: unknown) {
  const numberValue = toFiniteNumber(value);
  return numberValue == null ? null : `연면적 ${Math.round(numberValue).toLocaleString()}㎡`;
}

function formatRentEstimate(value: unknown) {
  const numberValue = toFiniteNumber(value);
  return numberValue == null
    ? null
    : `월 환산 약 ${Math.round(numberValue / 10_000).toLocaleString()}만원`;
}

function average(values: number[]) {
  if (values.length === 0) return 0;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function findMaxBy<T>(items: T[], getValue: (item: T) => number) {
  return items.reduce<T | null>((best, item) => {
    if (!best) return item;
    return getValue(item) > getValue(best) ? item : best;
  }, null);
}

function CandidateComparisonSummary({ top3 }: { top3: Candidate[] }) {
  const top1 = top3[0];
  const top2 = top3[1];
  const scoreGap = top1 && top2 ? top1.soft_score - top2.soft_score : null;
  const strongestDemand = findMaxBy(top3, (c) => c.pop_density);
  const strongestWorker = findMaxBy(top3, (c) => c.worker_ratio);
  const largestBuilding = findMaxBy(top3, (c) => c.floor_area ?? 0);
  const avgScore = average(top3.map((c) => c.soft_score));

  return (
    <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">TOP3 비교 포인트</h2>
        <p className="mt-1 text-xs text-[var(--muted)]">
          추천 카드와 별도로 후보 간 차이와 확인 우선순위를 요약합니다.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">순위 신뢰도</p>
          <p className="mt-1 text-sm leading-relaxed text-[var(--foreground)]">
            평균 Soft Score는 {avgScore.toFixed(1)}점입니다.
            {scoreGap == null
              ? " 비교 후보가 부족해 추가 후보 확보가 필요합니다."
              : scoreGap < 3
                ? " 1·2위 점수 차가 작아 임대 조건과 현장 동선 확인이 중요합니다."
                : " 1위 후보의 점수 우위가 비교적 뚜렷합니다."}
          </p>
        </div>

        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">수요 측면</p>
          <p className="mt-1 text-sm leading-relaxed text-[var(--foreground)]">
            {strongestDemand
              ? `${strongestDemand.address}의 배후 인구가 가장 높습니다.`
              : "배후 인구 비교 데이터가 부족합니다."}
          </p>
        </div>

        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">운영 수요</p>
          <p className="mt-1 text-sm leading-relaxed text-[var(--foreground)]">
            {strongestWorker
              ? `${strongestWorker.address}의 20~59세 인구 비율이 가장 높습니다.`
              : "20~59세 인구 비율 비교 데이터가 부족합니다."}
          </p>
        </div>

        <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-4">
          <p className="text-xs font-medium text-[var(--muted)]">건물 조건</p>
          <p className="mt-1 text-sm leading-relaxed text-[var(--foreground)]">
            {largestBuilding?.floor_area
              ? `${largestBuilding.address}의 연면적이 가장 큽니다.`
              : "연면적 데이터는 현장 확인이 필요합니다."}
          </p>
        </div>
      </div>
    </section>
  );
}

function AdditionalCandidates({ runId }: { runId: string }) {
  const [candidates, setCandidates] = useState<AdditionalCandidate[]>([]);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API_URL}/analyze/${runId}/candidates`)
      .then((res) => (res.ok ? res.json() : { candidates: [] }))
      .then((data) => {
        if (cancelled) return;
        const extra = (data.candidates || [])
          .filter((item: AdditionalCandidate) => toFiniteNumber(item.soft_score) != null && !item.final_rank)
          .sort(
            (a: AdditionalCandidate, b: AdditionalCandidate) =>
              (toFiniteNumber(b.soft_score) ?? 0) - (toFiniteNumber(a.soft_score) ?? 0)
          )
          .slice(0, 5);
        setCandidates(extra);
      })
      .catch(() => {
        if (!cancelled) setCandidates([]);
      });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  if (candidates.length === 0) return null;

  return (
    <section className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <div className="mb-4">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">추가 검토 후보</h2>
        <p className="mt-1 text-xs text-[var(--muted)]">
          TOP3에는 들지 않았지만 필터를 통과한 후보입니다. 임대 조건이나 현장 동선이 좋으면 대안 후보가 될 수 있습니다.
        </p>
      </div>

      <div className="divide-y divide-[var(--border)]">
        {candidates.map((candidate) => (
          <article key={candidate.address} className="py-3 first:pt-0 last:pb-0">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="text-sm font-medium leading-snug text-[var(--foreground)]">
                  {candidate.address}
                </p>
                <p className="mt-1 text-xs text-[var(--muted)]">{candidate.zone_type}</p>
              </div>
              <div className="shrink-0 text-right">
                <p className="text-base font-bold text-[var(--accent)] tabular-nums">
                  {(toFiniteNumber(candidate.soft_score) ?? 0).toFixed(1)}
                </p>
                <p className="text-[11px] text-[var(--muted)]">Soft Score</p>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                {formatPopulation(candidate.pop_density)}
              </span>
              <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                {formatWorkerRatio(candidate.worker_ratio)}
              </span>
              {formatFloorArea(candidate.floor_area) && (
                <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                  {formatFloorArea(candidate.floor_area)}
                </span>
              )}
              {toFiniteNumber(candidate.floors) != null && (
                <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                  지상 {toFiniteNumber(candidate.floors)}층
                  {toFiniteNumber(candidate.basement_floors) != null &&
                    ` / 지하 ${toFiniteNumber(candidate.basement_floors)}층`}
                </span>
              )}
              {toFiniteNumber(candidate.rent_rate_thousand_sqm) != null && candidate.rent_market && (
                <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                  임대 단가 {(toFiniteNumber(candidate.rent_rate_thousand_sqm)! / 10).toFixed(1)}만원/㎡ · {candidate.rent_market}
                </span>
              )}
              {formatRentEstimate(candidate.estimated_monthly_rent_won) && (
                <span className="rounded-md border border-[var(--border)] bg-[var(--background)] px-2 py-1 text-xs text-[var(--muted)]">
                  {formatRentEstimate(candidate.estimated_monthly_rent_won)}
                </span>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

export function ResultsView({ runId, top3, result }: Props) {
  const [showReport, setShowReport] = useState(false);
  const [focusTarget, setFocusTarget] = useState<MapFocusTarget | null>(null);
  const [selectedMapCandidate, setSelectedMapCandidate] = useState<MapCandidate | null>(null);

  const handleCandidateClick = useCallback((candidate: MapCandidate) => {
    setSelectedMapCandidate((current) => {
      const isSameCandidate =
        current?.address === candidate.address &&
        current.lat === candidate.lat &&
        current.lng === candidate.lng;
      return isSameCandidate ? null : candidate;
    });
  }, []);

  const focusCandidate = useCallback((candidate: Candidate) => {
    setFocusTarget({ address: candidate.address });
  }, []);

  if (top3.length === 0) {
    if (!result || !SHOW_AI_RAW_REPORT) return null;
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 prose prose-sm dark:prose-invert max-w-none">
        <ReactMarkdown>{result}</ReactMarkdown>
      </div>
    );
  }

  const selectedTopCandidate = selectedMapCandidate
    ? top3.find((candidate) => candidate.address === selectedMapCandidate.address)
    : null;
  const selectedCandidateDetails: CandidateCardData | null = selectedMapCandidate
    ? selectedTopCandidate ?? { ...selectedMapCandidate, final_reason: null }
    : null;

  return (
    <div className="space-y-6">
      <CandidateMap
        runId={runId}
        focusTarget={focusTarget}
        onCandidateClick={handleCandidateClick}
      />

      {selectedCandidateDetails && (
        <section aria-live="polite" className="space-y-2">
          <CandidateCard candidate={selectedCandidateDetails} />
          <p className="px-1 text-xs text-[var(--muted)]">
            같은 지도 마커를 다시 누르면 상세 정보가 닫힙니다.
          </p>
        </section>
      )}

      <div className="space-y-4">
        <div>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-[var(--muted)]">
            추천 TOP {top3.length}
          </h2>
          <p className="mt-1 text-xs text-[var(--muted)]">
            후보 카드를 누르면 해당 위치가 지도 중심으로 이동합니다.
          </p>
        </div>
        {top3.map((c) => (
          <CandidateCard
            key={c.address}
            candidate={c}
            onClick={() => focusCandidate(c)}
            isActive={focusTarget?.address === c.address}
          />
        ))}
      </div>

      <CandidateComparisonSummary top3={top3} />

      <AdditionalCandidates runId={runId} />

      <WebInsights runId={runId} />

      <RejectedList runId={runId} />

      {SHOW_AI_RAW_REPORT && result && (
        <div>
          <button
            type="button"
            onClick={() => setShowReport((v) => !v)}
            className="text-sm font-medium text-[var(--muted)] hover:text-[var(--foreground)] transition-colors"
          >
            {showReport ? "▾" : "▸"} AI 원문 리포트 보기
          </button>
          <p className="mt-1 text-xs text-[var(--muted)]">
            원문 리포트는 TOP3 추천 카드와 일부 내용이 겹칠 수 있어 확인용으로 제공합니다.
          </p>
          {showReport && (
            <div className="mt-3 rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 prose prose-sm dark:prose-invert max-w-none">
              <ReactMarkdown>{result}</ReactMarkdown>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
