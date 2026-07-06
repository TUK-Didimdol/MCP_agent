import time
import pandas as pd
from google.genai import errors as genai_errors
from config import GEMINI_MAX_RETRIES, GEMINI_RETRY_DELAY

_ENCODINGS = ["utf-8-sig", "utf-8", "cp949", "euc-kr"]


def read_csv_with_encoding_fallback(filepath: str, label: str = "", **kwargs) -> pd.DataFrame:
    """인코딩을 순서대로 시도해 CSV를 읽는다. 모두 실패하면 ValueError."""
    for enc in _ENCODINGS:
        try:
            df = pd.read_csv(filepath, encoding=enc, **kwargs)
            if label:
                print(f"  [{label}] 인코딩: {enc}")
            return df
        except UnicodeDecodeError:
            continue
    raise ValueError(f"인코딩 감지 실패: {filepath}")


def gemini_with_retry(call, *args, **kwargs):
    """503/429 일시 오류에 지수 백오프 재시도."""
    delay = GEMINI_RETRY_DELAY
    for attempt in range(1, GEMINI_MAX_RETRIES + 1):
        try:
            return call(*args, **kwargs)
        except (genai_errors.ServerError, genai_errors.ClientError) as e:
            code = getattr(e, "code", 0) or 0
            if code in (503, 429) and attempt < GEMINI_MAX_RETRIES:
                print(f"  [Gemini] {code} 오류 — {delay:.0f}초 후 재시도 ({attempt}/{GEMINI_MAX_RETRIES})")
                time.sleep(delay)
                delay *= 2
            else:
                raise
