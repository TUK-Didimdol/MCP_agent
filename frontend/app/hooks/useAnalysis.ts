"use client";

import { useEffect, useRef, useState } from "react";
import type { Candidate } from "../components/CandidateCard";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";

export type AnalysisStatus = "idle" | "processing" | "done" | "error";

export type AnalysisState = {
  runId: string | null;
  status: AnalysisStatus;
  step?: string;
  query: string;
  top3: Candidate[];
  result: string | null;
  error: string | null;
};

const INITIAL_STATE: AnalysisState = {
  runId: null,
  status: "idle",
  step: undefined,
  query: "",
  top3: [],
  result: null,
  error: null,
};

/**
 * run_id 하나를 폴링해 분석 상태를 추적하는 공용 훅.
 * /results/[runId]와 /compare가 동일한 로직을 공유한다.
 * runId가 null이면 아무 것도 하지 않는다 (비교 모드에서 슬롯이 비어있을 때 안전).
 */
export function useAnalysis(runId: string | null): AnalysisState {
  const [state, setState] = useState<AnalysisState>(INITIAL_STATE);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const consecutiveFailuresRef = useRef(0);

  useEffect(() => {
    let cancelled = false;

    if (!runId) {
      queueMicrotask(() => {
        if (!cancelled) setState(INITIAL_STATE);
      });
      return () => {
        cancelled = true;
        if (intervalRef.current) clearInterval(intervalRef.current);
      };
    }

    queueMicrotask(() => {
      if (!cancelled) setState({ ...INITIAL_STATE, runId, status: "processing" });
    });
    consecutiveFailuresRef.current = 0;

    async function poll() {
      try {
        const res = await fetch(`${API_URL}/analyze/${runId}`);
        if (cancelled) return;
        if (!res.ok) {
          setState((s) => ({ ...s, runId, status: "error", error: "존재하지 않는 분석입니다." }));
          if (intervalRef.current) clearInterval(intervalRef.current);
          return;
        }
        const data = await res.json();
        if (cancelled) return;
        consecutiveFailuresRef.current = 0;

        if (data.status === "done") {
          setState({
            runId,
            status: "done",
            query: data.query || "",
            top3: data.top3 || [],
            result: data.result ?? null,
            error: null,
          });
          if (intervalRef.current) clearInterval(intervalRef.current);
        } else if (data.status === "error") {
          setState((s) => ({
            ...s,
            runId,
            status: "error",
            query: data.query || s.query,
            error: data.error || "분석 중 오류가 발생했습니다.",
          }));
          if (intervalRef.current) clearInterval(intervalRef.current);
        } else {
          setState((s) => ({
            ...s,
            runId,
            status: "processing",
            query: data.query || s.query,
            step: data.step || s.step,
          }));
        }
      } catch {
        if (cancelled) return;
        consecutiveFailuresRef.current += 1;
        setState((s) => ({
          ...s,
          runId,
          status: "processing",
          step: `서버 연결 재시도 중 (${consecutiveFailuresRef.current}회)`,
          error: null,
        }));
      }
    }

    poll();
    intervalRef.current = setInterval(poll, 2000);
    return () => {
      cancelled = true;
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [runId]);

  return state;
}
