"use client";

// 서울시 5개 생활권역 구분 (도심권/동북권/서북권/서남권/동남권).
const REGIONS: { label: string; districts: string[] }[] = [
  { label: "도심권", districts: ["종로구", "중구", "용산구"] },
  {
    label: "동북권",
    districts: [
      "성동구", "광진구", "동대문구", "중랑구",
      "성북구", "강북구", "도봉구", "노원구",
    ],
  },
  { label: "서북권", districts: ["은평구", "서대문구", "마포구"] },
  {
    label: "서남권",
    districts: [
      "양천구", "강서구", "구로구", "금천구",
      "영등포구", "동작구", "관악구",
    ],
  },
  { label: "동남권", districts: ["서초구", "강남구", "송파구", "강동구"] },
];

type Props = {
  mode: "single" | "multi";
  max?: number;
  selected: string[];
  onChange: (districts: string[]) => void;
};

export function DistrictPicker({ mode, max, selected, onChange }: Props) {
  function toggle(district: string) {
    if (mode === "single") {
      onChange([district]);
      return;
    }
    if (selected.includes(district)) {
      onChange(selected.filter((d) => d !== district));
      return;
    }
    if (max != null && selected.length >= max) {
      return; // 최대 개수 도달 — 새로 추가하려면 먼저 하나를 해제해야 함
    }
    onChange([...selected, district]);
  }

  return (
    <div className="space-y-5">
      {mode === "multi" && (
        <p className="text-xs text-[var(--muted)]">
          최대 {max}개까지 선택할 수 있습니다 ({selected.length}/{max})
        </p>
      )}
      {REGIONS.map((region) => (
        <div key={region.label}>
          <p className="text-xs font-semibold text-[var(--muted)] mb-2">{region.label}</p>
          <div className="flex flex-wrap gap-2">
            {region.districts.map((district) => {
              const isSelected = selected.includes(district);
              const isDisabled =
                mode === "multi" &&
                !isSelected &&
                max != null &&
                selected.length >= max;
              return (
                <button
                  key={district}
                  type="button"
                  onClick={() => toggle(district)}
                  disabled={isDisabled}
                  className={`rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors ${
                    isSelected
                      ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--accent-foreground)]"
                      : "border-[var(--border)] bg-[var(--surface)] text-[var(--foreground)] hover:border-[var(--accent)]"
                  } ${isDisabled ? "opacity-30 cursor-not-allowed" : ""}`}
                >
                  {district}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
