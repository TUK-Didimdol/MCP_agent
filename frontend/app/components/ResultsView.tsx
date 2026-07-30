"use client";

import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { CandidateCard, type Candidate } from "./CandidateCard";
import { CandidateMap } from "./CandidateMap";
import { RejectedList } from "./RejectedList";
import { WebInsights } from "./WebInsights";

type Props = {
  runId: string;
  top3: Candidate[];
  result: string | null;
};

export function ResultsView({ runId, top3, result }: Props) {
  const [showReport, setShowReport] = useState(false);

  if (top3.length === 0) {
    if (!result) return null;
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 prose prose-sm dark:prose-invert max-w-none">
        <ReactMarkdown>{result}</ReactMarkdown>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <CandidateMap runId={runId} />

      <div className="space-y-4">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-[var(--muted)]">
          추천 TOP {top3.length}
        </h2>
        {top3.map((c) => (
          <CandidateCard key={c.address} candidate={c} />
        ))}
      </div>

      <WebInsights runId={runId} />

      <RejectedList runId={runId} />

      {result && (
        <div>
          <button
            type="button"
            onClick={() => setShowReport((v) => !v)}
            className="text-sm font-medium text-[var(--muted)] hover:text-[var(--foreground)] transition-colors"
          >
            {showReport ? "▾" : "▸"} 전체 분석 리포트 보기
          </button>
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
