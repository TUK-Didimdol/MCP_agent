# MFC 입지 최적화 에이전트

서울 지역 MFC(Micro Fulfillment Center) 후보지를 건축물대장, 주민등록 인구, 최신 웹 인사이트로 분석하는 AI 도구입니다. 백엔드는 Gemini ReAct 에이전트와 FastAPI, 프론트엔드는 Next.js로 구성되어 있습니다.

프로젝트의 주요 수정 내용과 현재 분석 기준은 [`docs/MFC_분석_로직_수정사항_정리.md`](docs/MFC_분석_로직_수정사항_정리.md)에서 비개발자도 이해할 수 있는 형태로 확인할 수 있습니다.

## 주요 기능

- 클릭형 위저드(모드 선택 → 구 선택 → 조건 설정)로 분석 시작
- 지역별 MFC 분석(구 1곳) / 지역 간 MFC 비교(최대 3곳) 두 모드 제공
- 자치구/행정동과 세부 조건으로 건축물대장 후보 건물 검색
- 건축물대장상 건물 전체 연면적, 층수, 지하층, 건축연도, 건물 용도 조건 반영
- MFC 부적합 용도 Hard Filter, 배후 인구/20~59세 인구 비율 기반 Soft Score 평가
- 분석 요청 비동기 처리와 `run_id` 기반 결과 조회
- Tavily 기반 최신 상권/개발/경쟁 인사이트 수집
- TOP 3 추천, 지도, 탈락 사유, 최근 분석 이력, 지역 비교 화면 제공

## 후보 발굴 기준

초기 후보는 `tools/buildings.py`의 `search_buildings`가 건축물대장 CSV에서 찾습니다.

- 기본 최소 연면적은 `config.py`의 `DEFAULT_MIN_FLOOR_AREA`를 사용합니다.
- 이 프로젝트는 후보 건물 전체를 하나의 MFC가 사용하는 것으로 가정합니다. 화면의 연면적은 건축물대장상 건물 전체 연면적이며 MFC가 확보할 전체 건물 규모의 대리지표로 사용합니다.
- 화면에서 입력한 건물 전체 연면적, 층수, 지하층, 건축연도, 용도 조건을 후보 검색에 반영합니다.
- 별도 허용 용도를 지정하지 않으면 주거 전용 등 MFC에 맞지 않는 용도는 제외합니다.
- 필터 통과 건물 중 연면적이 큰 순서로 샘플링하고 주소 중복을 제거합니다.
- 조건에 맞는 건물이 0개이면 그대로 0개를 반환하며 임의의 데모 주소로 대체하지 않습니다.

## 지역 간 비교 기준

지역 비교는 Gemini의 문장 판단이 아니라 `comparison.py`의 고정 공식으로 계산하므로 같은 분석 run은 항상 같은 결과를 냅니다.

- 비교 대상: 완료된 run 중 요청 자치구 안에 실제 통과 후보가 있는 지역
- 비교 전제: 연면적·층수·용도·우선순위 등 분석 조건이 동일한 서로 다른 자치구 2~3곳(조건이 다르면 추천 점수를 산출하지 않음)
- 후보 범위: `candidate.district`가 요청 자치구와 일치하고 `soft_score`가 있는 후보만 사용
- 주소 중복 제거 후 Soft Score, 연면적, 주소 순으로 비교용 TOP 3 선정
- 지역 수요 50%: 주민등록 총인구 50%, 20~59세 비율 35%, 고령 인구 비율 역점수 15%
- 후보 확보력 20%: `min(자치구 내 고유 통과 후보 수 / 10, 1) × 100`
- 건물 적합도 20%: 건물 전체 연면적 60%, 저층 구조 25%, 지하층 15%. 지하층은 1층마다 건물 적합도 5점씩 가산하고 3층 이상은 15점으로 제한
- 임대료 10%: 2026년 1분기 조사상권 단가를 후보 주소·좌표에 매칭하고, 상위 10개 후보의 평균 단위임대료를 `서울 전체 상세 조사상권 최저 단가 ÷ 지역 대표 단가 × 100`으로 환산
- 지역 수요는 비교 가능한 2~3개 지역 안에서 최적값 대비 비율로 정규화
- 후보 카드의 월 환산 임대료는 `조사상권 1층 단가 × 건물 전체 연면적` 단순 추정치이며 실제 계약가가 아님
- 임대료를 읽거나 매칭할 수 없는 비교에서는 임대료를 제외하고 기존 비중(수요 55%·후보 20%·건물 25%)으로 자동 복귀
- 종합 점수 차이가 1점 미만이면 한 지역을 억지로 고르지 않고 공동 추천

비교 응답에는 점수뿐 아니라 공식 버전, 가중치, 제외 후보 수, 비교 제외 사유와 경고가 함께 포함됩니다.

## Tavily 사용 방식

Tavily는 모든 분석마다 호출하지 않고, 최신/상권/개발/경쟁/트렌드 같은 의도가 있거나 후보 간 점수 차이가 작을 때만 사용합니다.

- 기본 자동 호출: `trend`, `development` 최대 2회
- 경쟁 의도 포함 시: `competitor` 추가로 최대 3회
- 요청당 `max_results=3`, `timeout=4초`
- 한국어로 읽기 어려운 요약은 노출하지 않음 (저장은 되지만 조회 시 필터링)
- 결과는 Soft Score를 직접 바꾸지 않고, Gemini 최종 TOP 3 순위화 근거와 화면의 보조 인사이트로 사용

## 설치

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

루트에 `.env`를 만듭니다.

```env
KAKAO_REST_KEY=your_kakao_rest_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash-lite
TAVILY_API_KEY=your_tavily_api_key_here
API_ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
ANALYZE_API_TOKEN=
ANALYZE_RATE_LIMIT_PER_MINUTE=10
ANALYZE_MAX_ACTIVE_JOBS=3
NEXT_PUBLIC_SHOW_AI_RAW_REPORT=false
```

`TAVILY_API_KEY`는 선택값입니다. 없으면 최신 웹 인사이트만 생략됩니다.

필요 CSV는 `data/` 폴더에 둡니다.

| 파일 | 용도 |
| --- | --- |
| `data/seoul_buildings.csv` | 건축물대장 후보 검색 |
| `data/living_population.csv` | 주민등록 총인구, 20~59세 및 65세 이상 인구 계산 |
| `data/rent.csv` | 2026년 1분기 서울 조사상권별 상가 임대료 단가 |
| `mappings/rent_market_locations.csv` | 조사상권명·자치구·중심 좌표·매칭 반경·주소 키워드 |
| `mappings/legal_to_admin_dong.csv` | 명시적 법정동-행정동 매칭(그 외는 동명 stem 합산, 매칭 불가 시 같은 자치구 행정동 중앙값으로 근사하고 결과에 표시) |

DB 초기화:

```powershell
.\.venv\Scripts\python.exe db_setup.py
```

프론트엔드 설치:

```powershell
cd frontend
npm install
```

`frontend/.env.local`:

```env
NEXT_PUBLIC_API_URL=http://localhost:8002
NEXT_PUBLIC_KAKAO_JS_KEY=your_kakao_javascript_key_here
```

## 실행

백엔드:

```powershell
.\.venv\Scripts\python.exe -m uvicorn api:app --host 127.0.0.1 --port 8002 --reload
```    

프론트엔드:

```powershell
cd frontend
npm run dev
```

브라우저에서 `http://localhost:3000`을 엽니다.

(참고) CLI 실행:

```powershell
.\.venv\Scripts\python.exe agent.py --query "강남구 MFC 후보 찾아줘"
```

## API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| `POST` | `/analyze` | 분석 시작, `run_id` 반환 |
| `GET` | `/analyze/{run_id}` | 분석 상태와 TOP 3 조회 |
| `GET` | `/analyses` | 최근 분석 이력 |
| `GET` | `/analyze/{run_id}/candidates` | 지도용 후보 좌표 |
| `GET` | `/analyze/{run_id}/insights` | Tavily 인사이트 |
| `GET` | `/analyze/{run_id}/rejections` | 탈락 사유 |
| `GET` | `/compare?run_ids={id1},{id2}[,{id3}]` | 2~3개 완료 분석의 결정론적 지역 비교 |
| `GET` | `/health` | 서버 상태 |

## 구조

```text
MCP_agent/
├─ agent.py              # Gemini ReAct 에이전트
├─ api.py                # FastAPI 서버
├─ comparison.py         # 지역 간 결정론적 비교 점수/추천
├─ db_setup.py           # SQLite 스키마/시드
├─ collector.py          # 좌표/주민등록 인구 수집
├─ hard_filter.py        # Hard Filter
├─ soft_filter.py        # Soft Score
├─ ranker.py             # 최종 TOP 3 순위화
├─ tools/
│  ├─ buildings.py       # 건축물대장 후보 검색
│  ├─ pipeline.py        # 후보 수집/필터링
│  └─ web.py             # Tavily/탈락 로그/인접구 확장
└─ frontend/app/
   ├─ page.tsx            # 위저드 (모드/구 선택, 조건 설정)
   ├─ results/[runId]/    # 단일 분석 결과 화면
   ├─ compare/            # 최대 3개 지역 비교 화면
   ├─ history/            # 최근 분석 이력 화면
   └─ components/         # 지도, 카드, 조건 패널, 인사이트 UI
```

## 검증

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall agent.py api.py comparison.py collector.py ranker.py tools
cd frontend
npm run lint
npm run build
```
