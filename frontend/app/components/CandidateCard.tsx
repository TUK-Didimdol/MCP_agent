type Candidate = {
  final_rank: number;
  address: string;
  lat: number | null;
  lng: number | null;
  geocode_source?: string | null;
  population_match_level?: string | null;
  zone_type: string;
  pop_density: number;
  worker_ratio: number;
  floor_area: number | null;
  floors: number | null;
  basement_floors: number | null;
  soft_score: number;
  final_reason: string;
  rent_market?: string | null;
  rent_rate_thousand_sqm?: number | null;
  rent_period?: string | null;
  rent_match_level?: string | null;
  rent_distance_m?: number | null;
  estimated_monthly_rent_won?: number | null;
  rent_estimate_note?: string | null;
};

export type CandidateCardData = {
  final_rank: number | null;
  address: string;
  lat: number | null;
  lng: number | null;
  geocode_source?: string | null;
  population_match_level?: string | null;
  zone_type: string;
  pop_density: number | null;
  worker_ratio: number | null;
  floor_area: number | null;
  floors: number | null;
  basement_floors: number | null;
  soft_score: number | null;
  final_reason?: string | null;
  rent_market?: string | null;
  rent_rate_thousand_sqm?: number | null;
  rent_period?: string | null;
  rent_match_level?: string | null;
  rent_distance_m?: number | null;
  estimated_monthly_rent_won?: number | null;
  rent_estimate_note?: string | null;
};

const RANK_STYLE: Record<number, { badge: string; ring: string; label: string }> = {
  1: {
    badge: "bg-gradient-to-br from-amber-300 to-amber-500 text-amber-950",
    ring: "ring-amber-300/60 dark:ring-amber-400/30",
    label: "1위",
  },
  2: {
    badge: "bg-gradient-to-br from-zinc-300 to-zinc-400 text-zinc-900",
    ring: "ring-zinc-300/60 dark:ring-zinc-400/20",
    label: "2위",
  },
  3: {
    badge: "bg-gradient-to-br from-orange-400 to-orange-600 text-orange-950",
    ring: "ring-orange-300/50 dark:ring-orange-500/20",
    label: "3위",
  },
};

const CANDIDATE_STYLE = {
  badge: "bg-gradient-to-br from-indigo-400 to-indigo-600 text-white",
  ring: "ring-indigo-300/50 dark:ring-indigo-500/25",
  label: "후보",
};

const EXCLUDED_STYLE = {
  badge: "bg-gradient-to-br from-zinc-300 to-zinc-500 text-zinc-950",
  ring: "ring-zinc-300/50 dark:ring-zinc-500/25",
  label: "제외",
};

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md bg-[var(--background)] border border-[var(--border)] px-2 py-1 text-xs font-medium text-[var(--muted)]">
      {children}
    </span>
  );
}

type CandidateCardProps = {
  candidate: CandidateCardData;
  onClick?: () => void;
  isActive?: boolean;
};

export function CandidateCard({ candidate, onClick, isActive = false }: CandidateCardProps) {
  const rank = candidate.final_rank
    ? RANK_STYLE[candidate.final_rank] ?? CANDIDATE_STYLE
    : candidate.soft_score != null
      ? CANDIDATE_STYLE
      : EXCLUDED_STYLE;

  const content = (
    <>
      <div className="flex items-start justify-between gap-4 mb-4">
        <div className="flex items-center gap-3">
          <span
            className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-sm font-bold ${rank.badge}`}
          >
            {rank.label}
          </span>
          <div>
            <p className="font-semibold text-[var(--foreground)] leading-tight">
              {candidate.address}
            </p>
            <p className="text-xs text-[var(--muted)] mt-0.5">{candidate.zone_type}</p>
          </div>
        </div>
        <div className="text-right shrink-0">
          {candidate.soft_score != null ? (
            <>
              <p className="text-2xl font-bold text-[var(--accent)] tabular-nums">
                {candidate.soft_score.toFixed(1)}
              </p>
              <p className="text-[11px] text-[var(--muted)]">Soft Score</p>
            </>
          ) : (
            <p className="text-xs font-medium text-[var(--muted)]">평가 제외</p>
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5 mb-4">
        {candidate.pop_density != null && (
          <Tag>배후 인구 {Math.round(candidate.pop_density).toLocaleString()}명</Tag>
        )}
        {candidate.worker_ratio != null && (
          <Tag>20~59세 비율 {(candidate.worker_ratio * 100).toFixed(1)}%</Tag>
        )}
        {candidate.floor_area != null && (
          <Tag>연면적 {Math.round(candidate.floor_area).toLocaleString()}㎡</Tag>
        )}
        {candidate.floors != null && (
          <Tag>
            지상 {candidate.floors}층
            {candidate.basement_floors != null && ` / 지하 ${candidate.basement_floors}층`}
          </Tag>
        )}
        {candidate.rent_rate_thousand_sqm != null && candidate.rent_market && (
          <Tag>
            임대 단가 {(candidate.rent_rate_thousand_sqm / 10).toFixed(1)}만원/㎡ · {candidate.rent_market}
          </Tag>
        )}
        {candidate.estimated_monthly_rent_won != null && (
          <Tag>월 환산 {formatEstimatedMonthlyRent(candidate.estimated_monthly_rent_won)}</Tag>
        )}
        {candidate.population_match_level === "district_median_proxy" && (
          <Tag>인구: 자치구 행정동 중앙값</Tag>
        )}
      </div>

      <p className="text-sm leading-relaxed text-[var(--foreground)]/80">
        {candidate.final_reason ??
          (candidate.soft_score != null
            ? "필터를 통과한 추가 검토 후보입니다. 상세 조건은 현장 확인이 필요합니다."
            : "필터 과정에서 제외된 후보입니다. 자세한 제외 사유는 아래 탈락 후보 목록에서 확인할 수 있습니다.")}
      </p>
      {candidate.rent_market && (
        <p className="mt-3 text-[11px] leading-relaxed text-[var(--muted)]">
          {candidate.rent_period ?? "2026년 1분기"} · {candidate.rent_match_level ?? "조사상권 근사"}
          {candidate.rent_distance_m != null && ` (${Math.round(candidate.rent_distance_m).toLocaleString()}m)`}
          {candidate.rent_estimate_note && ` · ${candidate.rent_estimate_note}`}
        </p>
      )}
    </>
  );

  const className = `relative w-full rounded-2xl border bg-[var(--surface)] p-6 text-left shadow-sm ring-1 ${rank.ring} transition-all hover:shadow-md ${
    isActive ? "border-[var(--accent)] shadow-md" : "border-[var(--border)]"
  } ${onClick ? "cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]" : ""}`;

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        aria-label={`${candidate.address} 위치를 지도 중심으로 이동`}
        className={className}
      >
        {content}
      </button>
    );
  }

  return <article className={className}>{content}</article>;
}

function formatEstimatedMonthlyRent(value: number) {
  return `약 ${Math.round(value / 10_000).toLocaleString()}만원/월`;
}

export type { Candidate };
