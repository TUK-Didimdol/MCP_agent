# MFC 입지 최적화 에이전트

서울 내 MFC(Micro Fulfillment Center) 최적 입지를 분석하는 AI 에이전트입니다.  
Gemini 2.5 Flash + ReAct 패턴으로 건물 탐색 → 데이터 수집 → 필터링 → 순위화까지 자동으로 수행합니다.

## 주요 기능

- **건물 탐색**: 서울시 건축물대장 CSV에서 연면적·층수·용도 조건으로 후보 발굴
- **Hard Filter**: 주거 전용 건물(단독주택·공동주택 등) 자동 제외
- **Soft Filter**: 유동인구·직장인 비율·노인 비율을 가중치 점수로 평가
- **웹 검색**: Tavily API로 상권 트렌드·개발 호재 실시간 수집
- **인접 구 확장**: 후보 부족 시 인접 자치구로 자동 탐색 범위 확대
- **결과 저장**: `results/` 폴더에 분석 리포트 텍스트 파일 저장

## 기술 스택

| 구분 | 내용 |
|---|---|
| AI 모델 | Gemini 2.5 Flash (ReAct 패턴) |
| 데이터 | 서울시 건축물대장, 생활인구 (전부 로컬 CSV, `data/` 폴더에 수동 배치) |
| API | Gemini API, Kakao Local API, Tavily Search API |
| DB | SQLite |
| 런타임 | Python 3.11+ |

## 설치

```bash
git clone https://github.com/ryeoeunn/MCP_agent.git
cd MCP_agent

python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## 환경 변수 설정

`.env.example`을 복사해 `.env`를 만들고 API 키를 입력합니다.

```bash
cp .env.example .env
```

| 변수 | 발급처 |
|---|---|
| `KAKAO_REST_KEY` | [Kakao Developers](https://developers.kakao.com) |
| `GEMINI_API_KEY` | [Google AI Studio](https://aistudio.google.com) |
| `TAVILY_API_KEY` | [Tavily](https://tavily.com) |

## 데이터 파일 준비

아래 파일을 `data/` 폴더에 배치합니다.

| 파일 | 출처 |
|---|---|
| `data/seoul_buildings.csv` | 서울시 건축물대장 (공공데이터포털) |
| `data/living_population.csv` | 서울 생활인구 (서울 열린데이터광장) |

## DB 초기화

```bash
python db_setup.py
```

## 실행

### 대화형 모드

```bash
python agent.py
```

```
질문: 강남구 MFC 후보 찾아줘
질문: 연면적 500㎡ 이상으로 마포구 분석해줘
질문: 후보 없으면 인접 구까지 넓혀서 역삼1동 분석해줘
```

### 단일 쿼리 모드

```bash
python agent.py --query "강남구 MFC 후보 찾아줘"
```

## 프로젝트 구조

```
MCP_agent/
├── agent.py          # 에이전트 진입점 (ReAct 루프)
├── config.py         # 전역 상수
├── collector.py      # 데이터 수집 (좌표 변환, 인구)
├── districts.py      # 자치구 지리 데이터 조회 (인접구·BBOX)
├── hard_filter.py    # Hard Filter (즉시 제외)
├── soft_filter.py    # Soft Filter (가중 점수화)
├── ranker.py         # Gemini 최종 순위화
├── notifier.py       # 결과 출력 및 파일 저장
├── db_setup.py       # DB 초기화 및 필터 룰·지역 데이터 시드
├── run_overrides.py  # 분석(run_id)별 filter_rules 임시 조정 저장소
├── utils.py          # 공통 유틸 (CSV 인코딩, Gemini 재시도)
├── tools/
│   ├── buildings.py      # search_buildings 툴
│   ├── filter_rules.py   # load/adjust_filter_rules 툴
│   ├── pipeline.py       # collect_and_filter 툴
│   └── web.py            # search_web, expand_search_area, get_rejection_log 툴
└── data/             # 입력 데이터 (gitignore)
```

## 에이전트 동작 흐름

```
load_filter_rules
       ↓
(조건 있으면) adjust_filter_rules
       ↓
search_buildings
       ↓
(필요 시) search_web
       ↓
collect_and_filter
       ↓
passed_count < 3 → relax_threshold 재시도
                → expand_search_area 후 재탐색
       ↓
Gemini 최종 순위화 → 결과 저장
```

## 향후 확장 가능성

**임대료**: 부동산 API로 매물 단위 데이터를
확보하면, `collector.py`에 임대료 조회 함수를 추가하고 `db_setup.py`에
`rent_ratio` soft filter 룰을 등록하는 방식으로 확장할 수 있다.
