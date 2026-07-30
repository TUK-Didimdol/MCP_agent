"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Header } from "../components/Header";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type RunSummary = {
  run_id: string;
  query: string;
  status: string;
  error_message?: string | null;
  created_at: string;
};

const STATUS_LABEL: Record<string, string> = {
  done: "완료",
  error: "오류",
  processing: "진행 중",
};

const STATUS_STYLE: Record<string, string> = {
  done: "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  error: "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300",
  processing: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
};

export default function HistoryPage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`${API_URL}/analyses`)
      .then((r) => r.json())
      .then((data) => setRuns(data.runs || []))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-3xl px-4 py-10">
        <h1 className="text-xl font-semibold text-[var(--foreground)] mb-6">분석 이력</h1>

        {loading && <p className="text-sm text-[var(--muted)]">불러오는 중...</p>}
        {!loading && runs.length === 0 && (
          <p className="text-sm text-[var(--muted)]">아직 분석 기록이 없습니다.</p>
        )}

        <ul className="space-y-2">
          {runs.map((run) => (
            <li key={run.run_id}>
              <Link
                href={`/results/${run.run_id}`}
                className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 hover:border-[var(--accent)] transition-colors"
              >
                <div className="min-w-0">
                  <p className="text-sm font-medium text-[var(--foreground)] truncate">
                    {run.query}
                  </p>
                  <p className="text-xs text-[var(--muted)] mt-0.5">{run.created_at}</p>
                  {run.status === "error" && run.error_message && (
                    <p className="mt-1 truncate text-xs text-red-600 dark:text-red-300">
                      {run.error_message}
                    </p>
                  )}
                </div>
                <span
                  className={`shrink-0 text-xs font-medium rounded-full px-2 py-1 ${
                    STATUS_STYLE[run.status] || ""
                  }`}
                >
                  {STATUS_LABEL[run.status] || run.status}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
