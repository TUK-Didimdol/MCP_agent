"use client";

import { useState } from "react";
import { EXTRA_NOTES_MAX_LEN, type Conditions, type Priority } from "../lib/buildQuery";

const USAGE_OPTIONS = [
  "창고시설",
  "근린생활시설",
  "업무시설",
  "판매시설",
  "운수시설",
  "공장",
  "자동차관련시설",
];

const PRIORITY_OPTIONS: { value: Priority; label: string }[] = [
  { value: "none", label: "기본" },
  { value: "demand", label: "수요 밀도 최우선" },
  { value: "worker", label: "직장인 비율 최우선" },
];

type CategoryId = "floorArea" | "floors" | "buildYear" | "usage" | "priority" | "extraNotes";

type Props = {
  conditions: Conditions;
  onChange: (conditions: Conditions) => void;
};

function NumberField({
  label,
  value,
  onChange,
  placeholder,
  min,
  max,
  step,
  error,
}: {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number;
  error?: string;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs text-[var(--muted)]">{label}</span>
      <input
        type="number"
        min={min}
        max={max}
        step={step}
        value={value ?? ""}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        aria-invalid={Boolean(error)}
        className={`rounded-lg border bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)] outline-none focus:ring-2 ${
          error
            ? "border-red-500 focus:ring-red-500/40"
            : "border-[var(--border)] focus:ring-[var(--accent)]"
        }`}
      />
      {error && <span className="text-xs text-red-500">{error}</span>}
    </label>
  );
}

function CategoryRow({
  label,
  summary,
  expanded,
  onToggle,
  children,
}: {
  label: string;
  summary: string | null;
  expanded: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)]">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
      >
        <span className="flex items-center gap-2">
          <span className="text-xs text-[var(--muted)]">{expanded ? "▾" : "▸"}</span>
          <span className="text-sm font-medium text-[var(--foreground)]">{label}</span>
        </span>
        <span className="truncate text-xs text-[var(--muted)]">
          {summary ?? "설정 안 함"}
        </span>
      </button>
      {expanded && <div className="border-t border-[var(--border)] px-4 py-4">{children}</div>}
    </div>
  );
}

export function ConditionPanel({ conditions, onChange }: Props) {
  const [expanded, setExpanded] = useState<Set<CategoryId>>(new Set());
  const currentYear = new Date().getFullYear();

  function toggle(id: CategoryId) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function set<K extends keyof Conditions>(key: K, value: Conditions[K]) {
    onChange({ ...conditions, [key]: value });
  }

  function toggleUsage(usage: string) {
    const next = conditions.allowedUsages.includes(usage)
      ? conditions.allowedUsages.filter((u) => u !== usage)
      : [...conditions.allowedUsages, usage];
    set("allowedUsages", next);
  }

  const floorAreaSummary = (() => {
    const { minFloorArea, maxFloorArea } = conditions;
    if (minFloorArea != null && maxFloorArea != null) return `${minFloorArea}~${maxFloorArea}㎡`;
    if (minFloorArea != null) return `${minFloorArea}㎡ 이상`;
    if (maxFloorArea != null) return `${maxFloorArea}㎡ 이하`;
    return null;
  })();

  const floorsSummary = (() => {
    const { minFloors, maxFloors, basementRequired } = conditions;
    const parts: string[] = [];
    if (minFloors != null && maxFloors != null) parts.push(`지상 ${minFloors}~${maxFloors}층`);
    else if (minFloors != null) parts.push(`지상 ${minFloors}층 이상`);
    else if (maxFloors != null) parts.push(`지상 ${maxFloors}층 이하`);
    if (basementRequired) parts.push("지하층 필수");
    return parts.length > 0 ? parts.join(", ") : null;
  })();

  const buildYearSummary = conditions.minBuildYear != null ? `${conditions.minBuildYear}년 이후` : null;
  const usageSummary = conditions.allowedUsages.length > 0 ? conditions.allowedUsages.join("·") : null;
  const prioritySummary =
    conditions.priority === "none"
      ? null
      : PRIORITY_OPTIONS.find((o) => o.value === conditions.priority)?.label ?? null;
  const extraNotesSummary = conditions.extraNotes.trim() ? conditions.extraNotes.trim() : null;

  const minFloorAreaError =
    conditions.minFloorArea != null && conditions.minFloorArea <= 0
      ? "0보다 크게 입력하세요."
      : undefined;
  const maxFloorAreaError =
    conditions.maxFloorArea != null && conditions.maxFloorArea <= 0
      ? "0보다 크게 입력하세요."
      : undefined;
  const floorAreaRangeError =
    conditions.minFloorArea != null &&
    conditions.maxFloorArea != null &&
    conditions.minFloorArea > conditions.maxFloorArea
      ? "최소 연면적은 최대 연면적보다 클 수 없습니다."
      : undefined;

  const minFloorsError =
    conditions.minFloors != null &&
    (!Number.isInteger(conditions.minFloors) || conditions.minFloors <= 0)
      ? "1 이상의 정수만 입력하세요."
      : undefined;
  const maxFloorsError =
    conditions.maxFloors != null &&
    (!Number.isInteger(conditions.maxFloors) || conditions.maxFloors <= 0)
      ? "1 이상의 정수만 입력하세요."
      : undefined;
  const floorsRangeError =
    conditions.minFloors != null &&
    conditions.maxFloors != null &&
    conditions.minFloors > conditions.maxFloors
      ? "최소 지상층은 최대 지상층보다 클 수 없습니다."
      : undefined;

  const buildYearError =
    conditions.minBuildYear != null &&
    (!Number.isInteger(conditions.minBuildYear) ||
      conditions.minBuildYear < 1900 ||
      conditions.minBuildYear > currentYear)
      ? `1900~${currentYear}년 사이의 정수만 입력하세요.`
      : undefined;

  return (
    <div className="space-y-3">
      <CategoryRow
        label="건물 전체 연면적"
        summary={floorAreaSummary}
        expanded={expanded.has("floorArea")}
        onToggle={() => toggle("floorArea")}
      >
        <p className="mb-3 text-xs text-[var(--muted)]">
          MFC가 건물 전체를 사용하는 기준입니다. 비워두면 기본값(330㎡ 이상)이 적용됩니다.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <NumberField
            label="최소 (㎡)"
            value={conditions.minFloorArea}
            onChange={(v) => set("minFloorArea", v)}
            placeholder="예: 500"
            min={1}
            step={1}
            error={minFloorAreaError}
          />
          <NumberField
            label="최대 (㎡)"
            value={conditions.maxFloorArea}
            onChange={(v) => set("maxFloorArea", v)}
            placeholder="제한 없음"
            min={1}
            step={1}
            error={maxFloorAreaError}
          />
        </div>
        {floorAreaRangeError && <p className="mt-2 text-xs text-red-500">{floorAreaRangeError}</p>}
      </CategoryRow>

      <CategoryRow
        label="층수"
        summary={floorsSummary}
        expanded={expanded.has("floors")}
        onToggle={() => toggle("floors")}
      >
        <div className="mb-3 grid grid-cols-2 gap-3">
          <NumberField
            label="최소 지상층"
            value={conditions.minFloors}
            onChange={(v) => set("minFloors", v)}
            min={1}
            step={1}
            error={minFloorsError}
          />
          <NumberField
            label="최대 지상층"
            value={conditions.maxFloors}
            onChange={(v) => set("maxFloors", v)}
            min={1}
            step={1}
            error={maxFloorsError}
          />
        </div>
        {floorsRangeError && <p className="mb-3 text-xs text-red-500">{floorsRangeError}</p>}
        <label className="flex items-center gap-2 text-sm text-[var(--foreground)]">
          <input
            type="checkbox"
            checked={conditions.basementRequired}
            onChange={(e) => set("basementRequired", e.target.checked)}
            className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
          />
          지하층 있는 건물만
        </label>
      </CategoryRow>

      <CategoryRow
        label="최소 건축연도"
        summary={buildYearSummary}
        expanded={expanded.has("buildYear")}
        onToggle={() => toggle("buildYear")}
      >
        <NumberField
          label="사용승인 연도"
          value={conditions.minBuildYear}
          onChange={(v) => set("minBuildYear", v)}
          placeholder="예: 2010"
          min={1900}
          max={currentYear}
          step={1}
          error={buildYearError}
        />
      </CategoryRow>

      <CategoryRow
        label="허용 건물 용도"
        summary={usageSummary}
        expanded={expanded.has("usage")}
        onToggle={() => toggle("usage")}
      >
        <div className="mb-3 flex items-center justify-between gap-3">
          <p className="text-xs text-[var(--muted)]">
            선택한 용도만 후보에 포함합니다. 비워두면 MFC 부적합 용도만 제외합니다.
          </p>
          {conditions.allowedUsages.length > 0 && (
            <button
              type="button"
              onClick={() => set("allowedUsages", [])}
              className="shrink-0 text-xs font-medium text-[var(--accent)] hover:underline"
            >
              초기화
            </button>
          )}
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          {USAGE_OPTIONS.map((usage) => {
            const active = conditions.allowedUsages.includes(usage);
            return (
              <label
                key={usage}
                className={`flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm transition-colors ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent)]/10 text-[var(--foreground)]"
                    : "border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] hover:border-[var(--accent)]"
                }`}
              >
                <input
                  type="checkbox"
                  checked={active}
                  onChange={() => toggleUsage(usage)}
                  className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
                />
                {usage}
              </label>
            );
          })}
        </div>
      </CategoryRow>

      <CategoryRow
        label="우선순위"
        summary={prioritySummary}
        expanded={expanded.has("priority")}
        onToggle={() => toggle("priority")}
      >
        <div className="flex flex-wrap gap-2">
          {PRIORITY_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => set("priority", opt.value)}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors ${
                conditions.priority === opt.value
                  ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-foreground)]"
                  : "border-[var(--border)] bg-[var(--background)] text-[var(--foreground)] hover:border-[var(--accent)]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </CategoryRow>

      <CategoryRow
        label="기타 요구사항"
        summary={extraNotesSummary}
        expanded={expanded.has("extraNotes")}
        onToggle={() => toggle("extraNotes")}
      >
        <p className="mb-3 text-xs text-[var(--muted)]">
          정량 조건으로 표현하기 어려운 선호만 짧게 적어주세요. 법규·현장 실사·임대 조건은 별도 확인이 필요합니다.
        </p>
        <textarea
          value={conditions.extraNotes}
          onChange={(e) => set("extraNotes", e.target.value.slice(0, EXTRA_NOTES_MAX_LEN))}
          maxLength={EXTRA_NOTES_MAX_LEN}
          rows={3}
          placeholder="예: 대로변 접근성 선호, 야간 하역 민원 위험 낮은 곳"
          className="w-full resize-none rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)] outline-none focus:ring-2 focus:ring-[var(--accent)]"
        />
        <p className="mt-1 text-right text-[11px] text-[var(--muted)]">
          {conditions.extraNotes.length}/{EXTRA_NOTES_MAX_LEN}
        </p>
      </CategoryRow>
    </div>
  );
}
