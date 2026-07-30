"use client";

import type { Conditions, Priority } from "../lib/buildQuery";

const USAGE_OPTIONS = [
  "창고시설", "근린생활시설", "업무시설",
  "판매시설", "운수시설", "공장", "자동차관련시설",
];

const PRIORITY_OPTIONS: { value: Priority; label: string }[] = [
  { value: "none", label: "기본" },
  { value: "demand", label: "수요 밀도 최우선" },
  { value: "worker", label: "직장인 비율 최우선" },
];

type Props = {
  conditions: Conditions;
  onChange: (conditions: Conditions) => void;
};

function NumberField({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  placeholder?: string;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs text-[var(--muted)]">{label}</span>
      <input
        type="number"
        value={value ?? ""}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--foreground)] outline-none focus:ring-2 focus:ring-[var(--accent)]"
      />
    </label>
  );
}

export function ConditionPanel({ conditions, onChange }: Props) {
  function set<K extends keyof Conditions>(key: K, value: Conditions[K]) {
    onChange({ ...conditions, [key]: value });
  }

  function toggleUsage(usage: string) {
    const next = conditions.allowedUsages.includes(usage)
      ? conditions.allowedUsages.filter((u) => u !== usage)
      : [...conditions.allowedUsages, usage];
    set("allowedUsages", next);
  }

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm font-medium text-[var(--foreground)] mb-2">연면적 (㎡)</p>
        <p className="text-xs text-[var(--muted)] mb-2">비워두면 기본값(330㎡ 이상)이 적용됩니다.</p>
        <div className="grid grid-cols-2 gap-3">
          <NumberField label="최소" value={conditions.minFloorArea} onChange={(v) => set("minFloorArea", v)} placeholder="예: 500" />
          <NumberField label="최대" value={conditions.maxFloorArea} onChange={(v) => set("maxFloorArea", v)} placeholder="제한 없음" />
        </div>
      </div>

      <div>
        <p className="text-sm font-medium text-[var(--foreground)] mb-2">층수</p>
        <div className="grid grid-cols-2 gap-3 mb-3">
          <NumberField label="최소 지상층" value={conditions.minFloors} onChange={(v) => set("minFloors", v)} />
          <NumberField label="최대 지상층" value={conditions.maxFloors} onChange={(v) => set("maxFloors", v)} />
        </div>
        <label className="flex items-center gap-2 text-sm text-[var(--foreground)]">
          <input
            type="checkbox"
            checked={conditions.basementRequired}
            onChange={(e) => set("basementRequired", e.target.checked)}
            className="h-4 w-4 rounded border-[var(--border)] accent-[var(--accent)]"
          />
          지하층 있는 건물만
        </label>
      </div>

      <div>
        <p className="text-sm font-medium text-[var(--foreground)] mb-2">최소 건축연도</p>
        <NumberField label="사용승인 연도" value={conditions.minBuildYear} onChange={(v) => set("minBuildYear", v)} placeholder="예: 2010" />
      </div>

      <div>
        <p className="text-sm font-medium text-[var(--foreground)] mb-2">허용 건물 용도</p>
        <p className="text-xs text-[var(--muted)] mb-2">선택하지 않으면 주거 전용 건물만 제외한 전체가 대상입니다.</p>
        <div className="flex flex-wrap gap-2">
          {USAGE_OPTIONS.map((usage) => {
            const active = conditions.allowedUsages.includes(usage);
            return (
              <button
                key={usage}
                type="button"
                onClick={() => toggleUsage(usage)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-foreground)]"
                    : "border-[var(--border)] bg-[var(--surface)] text-[var(--muted)] hover:border-[var(--accent)]"
                }`}
              >
                {usage}
              </button>
            );
          })}
        </div>
      </div>

      <div>
        <p className="text-sm font-medium text-[var(--foreground)] mb-2">우선순위</p>
        <div className="flex flex-wrap gap-2">
          {PRIORITY_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => set("priority", opt.value)}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors ${
                conditions.priority === opt.value
                  ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-foreground)]"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--foreground)] hover:border-[var(--accent)]"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
