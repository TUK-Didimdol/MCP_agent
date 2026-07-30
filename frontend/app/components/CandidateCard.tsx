type Candidate = {
  final_rank: number;
  address: string;
  lat: number | null;
  lng: number | null;
  geocode_source?: string | null;
  zone_type: string;
  pop_density: number;
  worker_ratio: number;
  floor_area: number | null;
  floors: number | null;
  basement_floors: number | null;
  soft_score: number;
  final_reason: string;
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

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-md bg-[var(--background)] border border-[var(--border)] px-2 py-1 text-xs font-medium text-[var(--muted)]">
      {children}
    </span>
  );
}

export function CandidateCard({ candidate }: { candidate: Candidate }) {
  const rank = RANK_STYLE[candidate.final_rank] ?? RANK_STYLE[3];

  return (
    <div
      className={`relative rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 shadow-sm ring-1 ${rank.ring} transition-shadow hover:shadow-md`}
    >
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
          <p className="text-2xl font-bold text-[var(--accent)] tabular-nums">
            {candidate.soft_score.toFixed(1)}
          </p>
          <p className="text-[11px] text-[var(--muted)]">Soft Score</p>
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5 mb-4">
        <Tag>유동인구 {Math.round(candidate.pop_density).toLocaleString()}명</Tag>
        <Tag>직장인비율 {(candidate.worker_ratio * 100).toFixed(1)}%</Tag>
        {candidate.floor_area != null && (
          <Tag>연면적 {Math.round(candidate.floor_area).toLocaleString()}㎡</Tag>
        )}
        {candidate.floors != null && (
          <Tag>
            지상 {candidate.floors}층
            {candidate.basement_floors != null && ` / 지하 ${candidate.basement_floors}층`}
          </Tag>
        )}
        {candidate.geocode_source === "district_center" && (
          <Tag>좌표: 구 중심 근사</Tag>
        )}
      </div>

      <p className="text-sm leading-relaxed text-[var(--foreground)]/80">
        {candidate.final_reason}
      </p>
    </div>
  );
}

export type { Candidate };
