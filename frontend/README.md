# MFC 프론트엔드

Next.js 16 기반 분석 UI입니다. 루트 FastAPI 서버에 분석을 요청하고 `run_id`로 결과를 조회합니다.

## 환경 변수

`frontend/.env.local`:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_KAKAO_JS_KEY=your_kakao_javascript_key_here
NEXT_PUBLIC_ANALYZE_API_TOKEN=
NEXT_PUBLIC_SHOW_AI_RAW_REPORT=false
```

## 실행

```powershell
npm install
npm run dev
```

주요 화면은 `/`, `/results/[runId]`, `/compare`, `/history`입니다. 자세한 백엔드 설정은 루트 README를 참고하세요.
