"use client";

import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { Header } from "../../components/Header";
import { ProcessingState } from "../../components/ProcessingState";
import { ResultsView } from "../../components/ResultsView";
import type { Candidate } from "../../components/CandidateCard";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type PageStatus = "loading" | "processing" | "done" | "error";

export default function ResultPage() {
  const params = useParams<{ runId: string }>();
  const runId = params.runId;

  const [status, setStatus] = useState<PageStatus>("loading");
  const [step, setStep] = useState<string | undefined>(undefined);
  const [query, setQuery] = useState("");
  const [top3, setTop3] = useState<Candidate[]>([]);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function poll() {
      try {
        const res = await fetch(`${API_URL}/analyze/${runId}`);
        if (cancelled) return;
        if (!res.ok) {
          setStatus("error");
          setError("존재하지 않는 분석입니다.");
          if (pollRef.current) clearInterval(pollRef.current);
          return;
        }
        const data = await res.json();
        if (data.query) setQuery(data.query);

        if (data.status === "done") {
          setStatus("done");
          setTop3(data.top3 || []);
          setResult(data.result ?? null);
          if (pollRef.current) clearInterval(pollRef.current);
        } else if (data.status === "error") {
          setStatus("error");
          setError(data.error || "분석 중 오류가 발생했습니다.");
          if (pollRef.current) clearInterval(pollRef.current);
        } else {
          setStatus("processing");
          if (data.step) setStep(data.step);
        }
      } catch {
        if (cancelled) return;
        setStatus("error");
        setError("서버에 연결할 수 없습니다.");
        if (pollRef.current) clearInterval(pollRef.current);
      }
    }

    poll();
    pollRef.current = setInterval(poll, 2000);
    return () => {
      cancelled = true;
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [runId]);

  return (
    <div className="min-h-screen">
      <Header />
      <main className="mx-auto max-w-3xl px-4 py-10">
        {query && <p className="text-sm text-[var(--muted)] mb-6">&ldquo;{query}&rdquo;에 대한 분석 결과</p>}

        {status === "loading" && <p className="text-sm text-[var(--muted)]">불러오는 중...</p>}
        {status === "processing" && <ProcessingState step={step} />}
        {status === "error" && error && (
          <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
            {error}
          </div>
        )}
        {status === "done" && <ResultsView runId={runId} top3={top3} result={result} />}
      </main>
    </div>
  );
}
