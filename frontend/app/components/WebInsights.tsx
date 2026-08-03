"use client";

import { useEffect, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";

type WebInsight = {
  district: string | null;
  adm_dong: string | null;
  intent: string;
  query: string;
  summary: string | null;
  sources: string[];
  error: string | null;
};

const INTENT_LABEL: Record<string, string> = {
  trend: "상권 변화",
  development: "개발 호재",
  competitor: "경쟁 동향",
  risk: "리스크",
  general: "종합",
};

function compactSummary(text: string, maxLength = 180) {
  const normalized = text.replace(/\s+/g, " ").trim();
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength)}...` : normalized;
}

export function WebInsights({ runId }: { runId: string }) {
  const [insights, setInsights] = useState<WebInsight[]>([]);

  useEffect(() => {
    let cancelled = false;
    fetch(`${API_URL}/analyze/${runId}/insights`)
      .then((res) => (res.ok ? res.json() : { insights: [] }))
      .then((data) => {
        if (!cancelled) setInsights(data.insights || []);
      })
      .catch(() => {
        if (!cancelled) setInsights([]);
      });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const visible = insights.filter((item) => item.summary).slice(0, 3);
  if (visible.length === 0) return null;

  return (
    <section className="rounded-xl border border-[var(--border)] bg-[var(--surface)]">
      <div className="flex items-center justify-between gap-3 border-b border-[var(--border)] px-4 py-3">
        <h2 className="text-sm font-semibold text-[var(--foreground)]">최신 웹 인사이트</h2>
        <span className="text-xs text-[var(--muted)]">Tavily 검색 기반</span>
      </div>
      <div className="divide-y divide-[var(--border)]">
        {visible.map((item, index) => {
          const area = [item.district, item.adm_dong].filter(Boolean).join(" ");
          return (
            <article key={`${item.intent}-${item.query}-${index}`} className="px-4 py-3">
              <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="text-xs font-semibold text-[var(--accent)]">
                  {INTENT_LABEL[item.intent] || item.intent}
                </span>
                {area && <span className="text-xs text-[var(--muted)]">{area}</span>}
              </div>
              <p className="text-sm leading-relaxed text-[var(--foreground)]/85">
                {compactSummary(item.summary || "")}
              </p>
              {item.sources.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
                  {item.sources.slice(0, 3).map((source, sourceIndex) => (
                    <a
                      key={source}
                      href={source}
                      target="_blank"
                      rel="noreferrer"
                      className="text-xs text-[var(--muted)] hover:text-[var(--accent)] hover:underline"
                    >
                      출처 {sourceIndex + 1}
                    </a>
                  ))}
                </div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
