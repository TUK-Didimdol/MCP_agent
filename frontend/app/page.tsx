"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Header } from "./components/Header";
import { ProcessingState } from "./components/ProcessingState";
import { CandidateCard, type Candidate } from "./components/CandidateCard";
import { RejectedList } from "./components/RejectedList";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type JobStatus = "idle" | "processing" | "done" | "error";

const EXAMPLES = [
  "강남구 MFC 후보 찾아줘",
  "연면적 500㎡ 이상으로 마포구 분석해줘",
  "수요 밀도 최우선으로 구로구 MFC 찾아줘",
];

export default function Home() {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<JobStatus>("idle");
  const [runId, setRunId] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [top3, setTop3] = useState<Candidate[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showReport, setShowReport] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  function stopPolling() {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  function startPolling(id: string) {
    stopPolling();
    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch(`${API_URL}/analyze/${id}`);
        if (!res.ok) {
          setStatus("error");
          setError("분석 상태를 확인할 수 없습니다.");
          stopPolling();
          return;
        }
        const data = await res.json();
        if (data.status === "done") {
          setStatus("done");
          setResult(data.result);
          setTop3(data.top3 || []);
          stopPolling();
        } else if (data.status === "error") {
          setStatus("error");
          setError(data.error || "분석 중 오류가 발생했습니다.");
          stopPolling();
        }
      } catch {
        setStatus("error");
        setError("서버에 연결할 수 없습니다.");
        stopPolling();
      }
    }, 2000);
  }

  async function submitQuery(q: string) {
    const trimmed = q.trim();
    if (!trimmed || status === "processing") return;

    setStatus("processing");
    setResult(null);
    setTop3([]);
    setError(null);
    setShowReport(false);
    setRunId(null);

    try {
      const res = await fetch(`${API_URL}/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed }),
      });

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        setStatus("error");
        setError(body.detail || "요청을 처리할 수 없습니다.");
        return;
      }

      const { run_id } = await res.json();
      setRunId(run_id);
      startPolling(run_id);
    } catch {
      setStatus("error");
      setError("서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해주세요.");
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    submitQuery(query);
  }

  return (
    <div className="min-h-screen">
      <Header />

      <main className="mx-auto max-w-3xl px-4 py-10">
        <h1 className="text-xl font-semibold text-[var(--foreground)] mb-1">
          어느 지역의 MFC 입지를 분석할까요?
        </h1>
        <p className="text-sm text-[var(--muted)] mb-6">
          자치구·행정동, 연면적·층수 조건을 자연어로 입력하면 건물 탐색부터 순위화까지
          자동으로 진행합니다.
        </p>

        <form onSubmit={handleSubmit} className="flex gap-2 mb-3">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="예: 강남구 MFC 후보 찾아줘"
            disabled={status === "processing"}
            className="flex-1 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-[var(--foreground)] placeholder:text-[var(--muted)] outline-none focus:ring-2 focus:ring-[var(--accent)] disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={status === "processing" || !query.trim()}
            className="rounded-xl bg-[var(--accent)] px-6 py-3 font-medium text-[var(--accent-foreground)] disabled:opacity-40 transition-opacity hover:opacity-90"
          >
            분석
          </button>
        </form>

        <div className="flex flex-wrap gap-2 mb-10">
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => {
                setQuery(ex);
                submitQuery(ex);
              }}
              disabled={status === "processing"}
              className="rounded-full border border-[var(--border)] px-3 py-1 text-sm text-[var(--muted)] hover:bg-[var(--surface)] hover:text-[var(--foreground)] disabled:opacity-40 transition-colors"
            >
              {ex}
            </button>
          ))}
        </div>

        {status === "processing" && <ProcessingState />}

        {status === "error" && error && (
          <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
            {error}
          </div>
        )}

        {status === "done" && top3.length > 0 && (
          <div className="space-y-4">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-[var(--muted)]">
              추천 TOP {top3.length}
            </h2>
            {top3.map((c) => (
              <CandidateCard key={c.address} candidate={c} />
            ))}

            {runId && <RejectedList runId={runId} />}

            {result && (
              <div className="mt-8">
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
        )}

        {status === "done" && top3.length === 0 && result && (
          <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 prose prose-sm dark:prose-invert max-w-none">
            <ReactMarkdown>{result}</ReactMarkdown>
          </div>
        )}
      </main>
    </div>
  );
}
