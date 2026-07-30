"use client";

import { useEffect, useState } from "react";

// 실제 ReAct 툴 호출 순서(load_filter_rules → search_buildings → collect_and_filter →
// Gemini 순위화)에 맞춰 대략적인 경과 시간대별 메시지를 보여준다. 백엔드가 현재 단계를
// 실시간으로 알려주진 않지만, 일반적인 소요 시간에 맞춰 순차적으로 전환한다.
const STAGES = [
  { at: 0, text: "질의를 분석하고 기준을 불러오는 중입니다" },
  { at: 4000, text: "건축물대장에서 후보 건물을 탐색하는 중입니다" },
  { at: 12000, text: "인구·용도 데이터를 수집하고 점수를 계산하는 중입니다" },
  { at: 28000, text: "AI가 최종 순위와 추천 사유를 정리하는 중입니다" },
];

export function ProcessingState() {
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    const start = Date.now();
    const id = setInterval(() => setElapsed(Date.now() - start), 500);
    return () => clearInterval(id);
  }, []);

  const stage = [...STAGES].reverse().find((s) => elapsed >= s.at) ?? STAGES[0];

  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] px-6 py-8">
      <div className="relative h-1 w-full overflow-hidden rounded-full bg-[var(--border)] mb-5">
        <div className="animate-pulse-bar absolute inset-y-0 left-0 w-1/3 rounded-full bg-[var(--accent)]" />
      </div>
      <p className="text-sm font-medium text-[var(--foreground)]">{stage.text}</p>
      <p className="mt-1 text-xs text-[var(--muted)]">
        경과 시간 {(elapsed / 1000).toFixed(0)}초 · 보통 최대 1분 정도 걸립니다
      </p>
    </div>
  );
}
