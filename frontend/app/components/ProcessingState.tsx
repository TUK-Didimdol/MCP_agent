"use client";

import { useEffect, useState } from "react";

// agent.py의 on_step 콜백이 실제로 보고하는 툴 이름 → 사용자에게 보여줄 한국어 문구.
const STEP_LABEL: Record<string, string> = {
  load_filter_rules: "분석 기준을 불러오는 중입니다",
  adjust_filter_rules: "요청하신 조건을 반영하는 중입니다",
  search_buildings: "건축물대장에서 후보 건물을 탐색하는 중입니다",
  search_web: "최신 웹 인사이트를 확인하는 중입니다",
  collect_and_filter: "인구·용도 데이터를 수집하고 점수를 계산하는 중입니다",
  expand_search_area: "인접 자치구까지 검색 범위를 넓히는 중입니다",
  get_rejection_log: "탈락 사유를 확인하는 중입니다",
  ranking: "AI가 최종 순위와 추천 사유를 정리하는 중입니다",
};

export function ProcessingState({ step }: { step?: string }) {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const start = Date.now();
    const id = setInterval(() => setElapsed(Date.now() - start), 500);
    return () => clearInterval(id);
  }, []);

  const label = (step && STEP_LABEL[step]) || "질의를 분석하고 기준을 불러오는 중입니다";

  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] px-6 py-8">
      <div className="relative h-1 w-full overflow-hidden rounded-full bg-[var(--border)] mb-5">
        <div className="animate-pulse-bar absolute inset-y-0 left-0 w-1/3 rounded-full bg-[var(--accent)]" />
      </div>
      <p className="text-sm font-medium text-[var(--foreground)]">{label}</p>
      <p className="mt-1 text-xs text-[var(--muted)]">
        경과 시간 {(elapsed / 1000).toFixed(0)}초 · 보통 1분 정도 소요됩니다
      </p>
    </div>
  );
}
