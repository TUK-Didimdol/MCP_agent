"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Header } from "./components/Header";
import { DistrictPicker } from "./components/DistrictPicker";
import { ConditionPanel } from "./components/ConditionPanel";
import {
  EMPTY_CONDITIONS,
  buildQuery,
  validateConditions,
  type Conditions,
} from "./lib/buildQuery";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";
const ANALYZE_API_TOKEN = process.env.NEXT_PUBLIC_ANALYZE_API_TOKEN || "";
const MAX_COMPARE = 3;

type Mode = "single" | "multi";
type WizardStep = "mode" | "district" | "conditions";

async function requestAnalysis(query: string): Promise<string> {
  const headers: HeadersInit = { "Content-Type": "application/json" };
  if (ANALYZE_API_TOKEN) headers["X-API-Key"] = ANALYZE_API_TOKEN;

  const res = await fetch(`${API_URL}/analyze`, {
    method: "POST",
    headers,
    body: JSON.stringify({ query }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || "요청을 처리할 수 없습니다.");
  }
  const { run_id } = await res.json();
  return run_id as string;
}

export default function Home() {
  const router = useRouter();
  const [wizardStep, setWizardStep] = useState<WizardStep>("mode");
  const [mode, setMode] = useState<Mode | null>(null);
  const [districts, setDistricts] = useState<string[]>([]);
  const [conditions, setConditions] = useState<Conditions>(EMPTY_CONDITIONS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const conditionErrors = validateConditions(conditions);
  const hasRequiredDistricts = mode === "multi" ? districts.length >= 2 : districts.length >= 1;

  function chooseMode(m: Mode) {
    setMode(m);
    setDistricts([]);
    setWizardStep("district");
  }

  function goBack() {
    if (wizardStep === "conditions") setWizardStep("district");
    else if (wizardStep === "district") {
      setWizardStep("mode");
      setMode(null);
    }
  }

  function headerText(): { title: string; subtitle: string } {
    if (wizardStep === "mode") {
      return {
        title: "어느 방식으로 MFC 입지를 분석할까요?",
        subtitle: "지역 하나를 깊이 분석할지, 여러 구를 나란히 비교할지 선택하세요.",
      };
    }
    if (wizardStep === "district") {
      return mode === "single"
        ? {
            title: "분석할 구를 선택하세요",
            subtitle: "선택한 구에서 조건에 맞는 MFC 후보지를 찾아 순위를 매깁니다.",
          }
        : {
            title: `비교할 구를 2~${MAX_COMPARE}개 선택하세요`,
            subtitle: "두 곳 이상을 선택하면 동일한 조건으로 분석해 나란히 비교합니다.",
          };
    }
    return {
      title: "세부 조건을 설정하세요",
      subtitle: "숫자 조건은 비워둘 수 있고, 입력한 값은 분석 요청 전에 검증됩니다.",
    };
  }

  async function handleSubmit() {
    if (!mode || !hasRequiredDistricts || submitting) return;
    if (conditionErrors.length > 0) {
      setSubmitError(conditionErrors[0]);
      return;
    }
    setSubmitting(true);
    setSubmitError(null);

    try {
      if (mode === "single") {
        const runId = await requestAnalysis(buildQuery(districts[0], conditions));
        router.push(`/results/${runId}`);
      } else {
        const runIds = await Promise.all(
          districts.map((d) => requestAnalysis(buildQuery(d, conditions)))
        );
        const params = new URLSearchParams({
          ids: runIds.join(","),
          districts: districts.join(","),
        });
        router.push(`/compare?${params.toString()}`);
      }
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "서버에 연결할 수 없습니다.");
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen">
      <Header />

      <main className="mx-auto max-w-3xl px-4 py-10">
        <h1 className="text-xl font-semibold text-[var(--foreground)] mb-1">
          {headerText().title}
        </h1>
        <p className="text-sm text-[var(--muted)] mb-8">
          {headerText().subtitle}
        </p>

        {wizardStep === "mode" && (
          <div className="grid gap-4 sm:grid-cols-2">
            <button
              type="button"
              onClick={() => chooseMode("single")}
              className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 text-left transition-colors hover:border-[var(--accent)]"
            >
              <p className="text-base font-semibold text-[var(--foreground)] mb-1">
                지역별 MFC 분석
              </p>
              <p className="text-sm text-[var(--muted)]">
                구 1곳을 선택해 상세 조건에 맞는 후보지를 분석합니다.
              </p>
            </button>
            <button
              type="button"
              onClick={() => chooseMode("multi")}
              className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 text-left transition-colors hover:border-[var(--accent)]"
            >
              <p className="text-base font-semibold text-[var(--foreground)] mb-1">
                지역 간 MFC 비교
              </p>
              <p className="text-sm text-[var(--muted)]">
                최대 {MAX_COMPARE}개 구를 동시에 선택해 결과를 나란히 비교합니다.
              </p>
            </button>
          </div>
        )}

        {wizardStep === "district" && mode && (
          <div>
            <DistrictPicker
              mode={mode}
              max={mode === "multi" ? MAX_COMPARE : undefined}
              selected={districts}
              onChange={setDistricts}
            />
            <div className="mt-8 flex justify-between">
              <button
                type="button"
                onClick={goBack}
                className="rounded-xl border border-[var(--border)] px-5 py-2.5 text-sm font-medium text-[var(--foreground)] hover:bg-[var(--surface)]"
              >
                이전
              </button>
              <button
                type="button"
                onClick={() => setWizardStep("conditions")}
                disabled={!hasRequiredDistricts}
                className="rounded-xl bg-[var(--accent)] px-6 py-2.5 text-sm font-medium text-[var(--accent-foreground)] disabled:opacity-40 transition-opacity hover:opacity-90"
              >
                다음
              </button>
            </div>
          </div>
        )}

        {wizardStep === "conditions" && (
          <div>
            <p className="text-sm font-medium text-[var(--foreground)] mb-4">
              선택한 지역: {districts.join(", ")}
            </p>
            <ConditionPanel conditions={conditions} onChange={setConditions} />

            {conditionErrors.length > 0 && (
              <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
                {conditionErrors[0]}
              </div>
            )}

            {submitError && (
              <div className="mt-6 rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/50 dark:text-red-300">
                {submitError}
              </div>
            )}

            <div className="mt-8 flex justify-between">
              <button
                type="button"
                onClick={goBack}
                disabled={submitting}
                className="rounded-xl border border-[var(--border)] px-5 py-2.5 text-sm font-medium text-[var(--foreground)] hover:bg-[var(--surface)] disabled:opacity-40"
              >
                이전
              </button>
              <button
                type="button"
                onClick={handleSubmit}
                disabled={submitting || !hasRequiredDistricts || conditionErrors.length > 0}
                className="rounded-xl bg-[var(--accent)] px-6 py-2.5 text-sm font-medium text-[var(--accent-foreground)] disabled:opacity-40 transition-opacity hover:opacity-90"
              >
                {submitting ? "분석 요청 중..." : "분석 시작"}
              </button>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
