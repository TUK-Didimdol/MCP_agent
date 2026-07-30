// agent.py의 SYSTEM_PROMPT에 문서화된 문구 → 파라미터 매핑을 그대로 따른다.
// (예: "연면적 500㎡ 이상" → min_floor_area=500, "지상 3층 이하" → max_floors=3,
//  "지하층 있는 건물만" → min_basement_floors=1, "2010년 이후 건물" → min_build_year=2010,
//  "창고시설만" → allowed_usages=["창고시설"])
// 자유 입력 문장이 아니라 이 정해진 패턴으로만 조합하므로 Gemini가 안정적으로 파싱한다.

export type Priority = "none" | "demand" | "worker";

export const EXTRA_NOTES_MAX_LEN = 120;

export type Conditions = {
  minFloorArea: number | null;
  maxFloorArea: number | null;
  minFloors: number | null;
  maxFloors: number | null;
  basementRequired: boolean;
  minBuildYear: number | null;
  allowedUsages: string[];
  priority: Priority;
  extraNotes: string;
};

export const EMPTY_CONDITIONS: Conditions = {
  minFloorArea: null,
  maxFloorArea: null,
  minFloors: null,
  maxFloors: null,
  basementRequired: false,
  minBuildYear: null,
  allowedUsages: [],
  priority: "none",
  extraNotes: "",
};

function isPositive(value: number | null) {
  return value == null || (Number.isFinite(value) && value > 0);
}

function isPositiveInteger(value: number | null) {
  return value == null || (Number.isInteger(value) && value > 0);
}

export function validateConditions(cond: Conditions): string[] {
  const errors: string[] = [];
  const currentYear = new Date().getFullYear();

  if (!isPositive(cond.minFloorArea) || !isPositive(cond.maxFloorArea)) {
    errors.push("연면적은 0보다 큰 숫자로 입력하세요.");
  }
  if (
    cond.minFloorArea != null &&
    cond.maxFloorArea != null &&
    cond.minFloorArea > cond.maxFloorArea
  ) {
    errors.push("최소 연면적은 최대 연면적보다 클 수 없습니다.");
  }

  if (!isPositiveInteger(cond.minFloors) || !isPositiveInteger(cond.maxFloors)) {
    errors.push("층수는 1 이상의 정수로 입력하세요.");
  }
  if (cond.minFloors != null && cond.maxFloors != null && cond.minFloors > cond.maxFloors) {
    errors.push("최소 지상층은 최대 지상층보다 클 수 없습니다.");
  }

  if (
    cond.minBuildYear != null &&
    (!Number.isInteger(cond.minBuildYear) ||
      cond.minBuildYear < 1900 ||
      cond.minBuildYear > currentYear)
  ) {
    errors.push(`건축연도는 1900년부터 ${currentYear}년 사이의 정수로 입력하세요.`);
  }

  return errors;
}

export function buildQuery(district: string, cond: Conditions): string {
  const parts: string[] = [];

  if (cond.minFloorArea != null && cond.maxFloorArea != null) {
    parts.push(`연면적 ${cond.minFloorArea}~${cond.maxFloorArea}㎡`);
  } else if (cond.minFloorArea != null) {
    parts.push(`연면적 ${cond.minFloorArea}㎡ 이상`);
  } else if (cond.maxFloorArea != null) {
    parts.push(`연면적 ${cond.maxFloorArea}㎡ 이하`);
  }

  if (cond.minFloors != null && cond.maxFloors != null) {
    parts.push(`지상 ${cond.minFloors}~${cond.maxFloors}층`);
  } else if (cond.maxFloors != null) {
    parts.push(`지상 ${cond.maxFloors}층 이하`);
  } else if (cond.minFloors != null) {
    parts.push(`지상 ${cond.minFloors}층 이상`);
  }

  if (cond.basementRequired) {
    parts.push("지하층 있는 건물만");
  }

  if (cond.minBuildYear != null) {
    parts.push(`${cond.minBuildYear}년 이후 건물`);
  }

  if (cond.allowedUsages.length > 0) {
    parts.push(`${cond.allowedUsages.join("·")}만`);
  }

  if (cond.priority === "demand") {
    parts.push("수요 밀도 최우선");
  } else if (cond.priority === "worker") {
    parts.push("직장인 비율 최우선");
  }

  const conditionText = parts.length > 0 ? `${parts.join(", ")}으로 ` : "";
  const query = `${district} MFC 후보 찾아줘. ${conditionText}분석해줘.`;

  const extraNotes = cond.extraNotes.trim();
  return extraNotes ? `${query} ${extraNotes}` : query;
}
