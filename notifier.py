"""
notifier.py — 결과 저장 모듈
분석 결과를 results/ 폴더에 텍스트 파일로 저장하고 콘솔에 출력한다.
"""

import os
import re
from datetime import datetime

from config import RESULTS_DIR, DISPLAY_WIDTH

os.makedirs(RESULTS_DIR, exist_ok=True)

W = DISPLAY_WIDTH
RANK_LABEL = {1: "1위", 2: "2위", 3: "3위"}


def _strip_markdown(text: str) -> str:
    """마크다운 문법을 일반 텍스트로 변환한다."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)   # **bold**
    text = re.sub(r"\*(.+?)\*",     r"\1", text)   # *italic*
    text = re.sub(r"#+\s*",         "",    text)   # ## 헤더
    return text.strip()


def _render(result: dict, run_id: str) -> list[str]:
    """결과 딕셔너리를 줄 목록으로 변환한다 (파일·콘솔 공용)."""
    top3 = result.get("top3", [])
    now  = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        "─" * W,
        f"  MFC 입지 분석 결과",
        f"  run_id: {run_id}  |  {now}",
        "─" * W,
        "",
    ]

    valid = [it for it in top3 if it.get("address") and it.get("score", 0) > 0]

    if valid:
        for item in valid:
            rank   = item.get("rank", "?")
            label  = RANK_LABEL.get(rank, f"{rank}위")
            addr   = item["address"]
            score  = float(item.get("score", 0))
            reason = _strip_markdown(item.get("reason", ""))
            lines += [
                f"  [ {label} ]  {addr}",
                f"  점수  {score:.1f}점",
            ]
            if reason:
                lines.append(f"  사유  {reason}")
            lines.append("")
    else:
        lines += ["  후보 없음 — 조건을 완화하거나 다른 지역을 시도하세요.", ""]

    lines.append("─" * W)
    return lines


def save_result(result: dict, run_id: str) -> str:
    """분석 결과를 results/ 폴더에 저장하고 파일 경로를 반환한다."""
    now      = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(RESULTS_DIR, f"MFC_{now}_{run_id}.txt")
    content  = "\n".join(_render(result, run_id))
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return filepath


def print_result(result: dict, run_id: str):
    """분석 결과를 콘솔에 출력한다."""
    rank_emoji = {1: "🥇", 2: "🥈", 3: "🥉"}
    top3       = result.get("top3", [])
    now        = datetime.now().strftime("%Y-%m-%d %H:%M")

    print(f"\n{'─'*W}")
    print(f"  MFC 입지 분석 결과  |  run_id: {run_id}  |  {now}")
    print(f"{'─'*W}")

    valid = [it for it in top3 if it.get("address") and it.get("score", 0) > 0]
    if valid:
        for item in valid:
            rank   = int(item.get("rank", 0))
            emoji  = rank_emoji.get(rank, f"{rank}위")
            score  = float(item.get("score", 0))
            reason = _strip_markdown(item.get("reason", ""))
            print(f"\n  {emoji}  {item['address']}")
            print(f"     점수  {score:.1f}점")
            if reason:
                print(f"     사유  {reason}")
    else:
        print("\n  후보 없음 — 조건을 완화하거나 다른 지역을 시도하세요.")

    print(f"\n{'─'*W}")


def notify(result: dict, run_id: str) -> str:
    """콘솔 출력 + 파일 저장. 파일 경로 반환."""
    print_result(result, run_id)
    filepath = save_result(result, run_id)
    print(f"  결과 저장: {filepath}")
    return filepath


# ── 실행 예시 ──────────────────────────────────────────────
if __name__ == "__main__":
    dummy = {
        "top3": [
            {"rank": 1, "address": "서울특별시 영등포구 여의도동 22",
             "score": 72.5, "reason": "배후 인구 33,981명으로 수요 규모가 큼."},
            {"rank": 2, "address": "서울특별시 영등포구 문래동3가 55-20",
             "score": 68.1, "reason": "20~59세 인구 비율 60.4%, 수요 연령층 비중이 높음."},
            {"rank": 3, "address": "서울특별시 영등포구 당산동4가 80",
             "score": 58.2, "reason": "배후 인구는 충분하나 65세 이상 비율이 다소 높음."},
        ],
        "summary": "여의도동이 배후 인구 면에서 가장 우수합니다.\n문래동은 20~59세 인구 비율이 높아 퀵커머스 수요가 기대됩니다.",
    }
    notify(dummy, run_id="test-001")
