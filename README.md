# 업무자료 자동 집계

조사 엑셀(CCTV·맨홀·연막 등)을 올리면 시트마다 머리글·데이터·합계 행을 찾아 보여주고, 이후 단계에서 조건별 집계와 엑셀 내보내기를 합니다. 요구사항은 PRD(Claude Docs) 참고.

현재 단계: **5단계 · 보고서 양식·안정화** 준비 중 (1단계 엑셀 읽기, 2단계 집계·내보내기, 3단계 작업 재사용·열 매핑·검산, 웹 버전 전환, 4단계 근거 추적·이력·차트 완료)

**웹 버전**: https://novanana.github.io/handong_test/ — 서버 없이 브라우저 안에서 Python(Pyodide)이 돌아가요. 올린 엑셀은 어디로도 전송되지 않아요.

## 근거 추적·실행 이력·차트 (4단계)

- **근거 추적**: 집계 시트의 숫자(칸·분구 소계·합계)를 누르면 그 숫자에 들어간 원본 행 목록(파일·시트·행 번호·묶음 값·조건 값·더한 값)이 나옵니다. 행을 누르면 시트 보기에서 그 행으로 가고, [← 집계로 돌아가기]로 결과 화면에 돌아옵니다. 목록 시트는 분구 칸을 누르면 원본 행으로 갑니다. 같은 필터·별칭으로 다시 골라내므로 화면의 숫자와 항상 맞습니다(`app/engine/drill.py`, `POST /api/batches/{id}/drill`).
- **실행 이력**: 엑셀을 내려받으면 그 결과가 작업 이름별 회차로 저장됩니다. 같은 자료로 다시 내려받으면 덮어씁니다. 결과 화면의 "실행 이력"에서 보고 지울 수 있습니다.
- **직전 회차 비교**: 미리보기 때 같은 작업의 가장 최근 회차(다른 업로드)와 자동으로 비교해 숫자 아래에 ▲/▼ 증감, 새 항목에 "신규", 이번에 사라진 항목은 표 아래에 보여줍니다. 집계 시트는 분구+묶음 값, 총계는 분구, 목록은 분구+첫 글자 열(예: 관로번호)로 행을 맞추고 열은 이름으로 맞춥니다. 비교할 회차를 고르거나 끌 수 있습니다(`app/engine/history.py`).
- **차트**: 집계 시트마다 막대·선 차트와 그릴 합산 열을 고르면 미리보기 아래와 내려받는 엑셀(표 오른쪽 차트 데이터 + 차트)에 함께 들어갑니다.
- 테스트: `tests/test_stage4.py`가 서버와 웹 버전 양쪽에서 근거 행의 합 = 화면 숫자(사창 200mm 부분굴착 60.4, 사창 소계 201.4, 합계 240.2), 회차 저장·비교, 엑셀 차트를 확인합니다.

## 웹 버전 (GitHub Pages)

서버 코드의 엑셀 파서·집계 엔진·엑셀 내보내기를 고치지 않고 브라우저에서 그대로 실행합니다.

- `backend/app/browser.py`: 서버(`main.py`)와 같은 API 경로를 메모리 안에서 처리합니다. 화면은 전송 방식만 바꿔 같은 요청을 보냅니다. 업로드·시트 보기·스키마 로직은 `service.py`를 서버와 함께 씁니다.
- `frontend/src/lib/py.worker.ts`: Web Worker 안에서 Pyodide를 띄우고 `browser.py`를 부릅니다. 작업·별칭 사전과 최근 올린 자료 5개는 IndexedDB(이 브라우저)에 저장합니다. 다른 PC에서는 작업 JSON 내보내기·가져오기로 옮깁니다.
- `frontend/scripts/prepare-python.mjs`: Pyodide 실행 파일, 필요한 패키지(pydantic, xlrd, openpyxl), 백엔드 Python 소스, 워커를 `public/pyodide/`에 모읍니다(약 16MB). 사이트는 다른 주소에서 아무것도 불러오지 않습니다. `npm run dev`·`npm run build` 전에 자동으로 실행됩니다.
- 처음 열 때 Python 준비에 몇 초, 무안 9개 파일 분석에 20초쯤 걸립니다(PC에서 서버로 돌릴 때보다 약 1.7배 느림). 화면 아래 막대에 진행 상황이 나옵니다.
- AI 채팅은 웹 버전에 없습니다.
- 배포: `main`에 푸시하면 `.github/workflows/pages.yml`이 백엔드 테스트 → 정적 빌드 → Pages 배포를 합니다.
- 확인: `npm run smoke:py`(frontend)가 Node의 Pyodide로 무안 파일을 처리해 PRD 기준값을 확인합니다. `backend/tests/test_browser.py`는 같은 모듈을 CPython으로 확인합니다.

## 작업 재사용·열 매핑·검산 (3단계)

- **실행 전 점검**: 미리보기·내려받기 전에 저장 작업이 쓰는 시트·열·조건 값이 새 파일에 있는지 확인합니다(`POST /api/batches/{id}/check`). 없으면 이름이 비슷한 후보와 함께 **열 매핑 패널**을 띄웁니다. 같은 이름이 여러 결과 시트에 쓰여도 한 번만 묻습니다.
- **별칭 사전**: 패널에서 고른 대응(작업의 이름 → 새 파일의 이름)을 `aliases` 테이블에 저장하고 다음부터 자동 적용합니다. 작업 명세는 고치지 않으므로 옛 파일과 새 파일을 섞어도 됩니다. 집계 탭 아래 **열 별칭 사전**에서 보고 지울 수 있습니다.
- **자동 검산**: 실행할 때마다 원본 데이터 행의 합이 원본 합계 행과 같은지(비율·평균 열 제외), 시트가 빠진 파일, 쓰인 셀의 오류값(#REF! 등)을 확인합니다. 결과 시트마다 정상·경고·오류로 표시하고, 오류가 있으면 엑셀을 내려받기 전에 확인을 받습니다.
- **작업 관리**: 복제, 이름 바꾸기, JSON 내보내기·가져오기, 결과 시트 복사.
- 테스트(`tests/test_reuse_muan.py`): 열 이름·순서·조건 값·시트 이름을 바꾼 무안 변형 파일에서 점검 → 별칭 저장 → 실행까지 거쳐 PRD 기준값이 그대로 나오는지 확인합니다.

외부 AI API 없이 쓰는 도구입니다(2026-12-18 결정). 조건은 화면에서 고르고, 숫자는 코드가 계산하며, 반복 업무는 저장한 작업을 다시 실행합니다. 업무 데이터는 내 PC 밖으로 나가지 않습니다.

## AI 채팅 (선택 기능, 기본 꺼짐)

먼저 만들어 둔 Claude API 채팅 지시 기능은 기본으로 꺼져 있습니다. 백엔드를 `REPORT_ENABLE_CHAT=1`과 Claude API 키로 실행할 때만 집계 탭 오른쪽에 채팅창이 나타납니다. 정리 방식을 말로 지시하면 Claude가 조회 명세를 만들어 제안하고, **[적용]**을 눌러야 반영되며 **되돌리기**로 이전 명세로 돌아갑니다.

- Claude는 도구 세 개만 씁니다: `get_columns`(열 이름·값 확인), `preview`(명세 실행 결과 확인), `propose_job`(화면에 제안). 숫자는 집계 엔진이 계산하고 Claude는 그 결과만 인용합니다.
- 모델: `claude-opus-5-5`, effort `medium`. 환경변수 `REPORT_CHAT_MODEL`, `REPORT_CHAT_EFFORT`로 바꿀 수 있습니다. 안전 정책으로 거절되면 서버 측 기본 폴백 모델이 이어받습니다(`fallbacks: "default"`).
- 대화는 SQLite에 덧붙이기만 합니다(이전 턴을 고치지 않음).

```bash
# 채팅을 켜고 API 키를 설정한 뒤 백엔드 실행 (PowerShell: $env:REPORT_ENABLE_CHAT="1"; $env:ANTHROPIC_API_KEY="sk-ant-...")
export REPORT_ENABLE_CHAT=1
export ANTHROPIC_API_KEY=sk-ant-...
.venv/Scripts/python -m uvicorn app.main:app --port 8000

# 지시 시나리오 20개 평가 (실제 API 호출, 비용 발생, 통과 기준 18/20)
.venv/Scripts/python evals/chat_scenarios.py
```

## 집계 (2단계)

결과 화면의 **집계** 탭에서 결과 엑셀의 시트를 하나씩 정의합니다. 정의 내용은 조회 명세(JSON, `backend/app/engine/spec.py`)로 저장되고 그대로 다시 실행할 수 있습니다.

| 시트 종류 | 하는 일 | 무안 예 |
| --- | --- | --- |
| 집계 | 조건으로 거른 행을 분구 + 고른 열로 묶어 합산 | CCTV summary에서 종합판정이 부분굴착·부분굴착(+부분비굴착)인 관로를 관경별로 합산 |
| 총계 모으기 | 각 파일의 합계 행을 분구별로 모음 | 맨홀 결함집계(표), 연막 조사결과표 |
| 목록 | 조건에 맞는 행을 그대로 나열 | 집계에 포함된 관로 목록 |

- 숫자는 코드가 계산하고, 파일마다 포함·제외 행 수와 제외 사유(예: `종합판정 = 모니터링 2건`)를 함께 보여줍니다.
- 엑셀의 분구 소계·합계는 SUM 수식이라 엑셀에서 다시 계산됩니다. 불량률(%) 같은 비율 열은 합산하지 않습니다.
- 무안 사례 명세: `backend/tests/fixtures/muan_job.json` (회귀 테스트가 PRD 검증 기준값과 비교)

## 구성

| 폴더 | 내용 |
| --- | --- |
| `backend/` | FastAPI + SQLite. 업로드, 엑셀 파서(`app/parser/excel.py`), 분구·조사 종류 판별(`app/classify.py`, 별칭 사전 `app/data/aliases.json`), 집계 엔진·엑셀 내보내기(`app/engine/`) |
| `frontend/` | Next.js 15 + Tailwind. 업로드·시트 보기·집계 화면. `NEXT_PUBLIC_API_BASE`가 있으면 FastAPI 서버를, 없으면 브라우저 안 Python(Pyodide)을 씁니다 |
| `CCTV조사/` `맨홀조사/` `연막조사/` | 무안 사례 원본. 백엔드 테스트가 이 파일로 인식 결과를 검증 |

## 실행 (Windows, 내 PC)

```bash
# 백엔드 (처음 한 번)
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
# 실행
.venv/Scripts/python -m uvicorn app.main:app --port 8000

# 프론트엔드 (다른 터미널)
cd frontend
npm install
# 서버를 쓰려면 NEXT_PUBLIC_API_BASE를 지정 (PowerShell: $env:NEXT_PUBLIC_API_BASE="http://localhost:8000")
NEXT_PUBLIC_API_BASE=http://localhost:8000 npm run dev   # http://localhost:3000
# 지정하지 않으면 웹 버전과 같이 브라우저 안 Python으로 동작 (백엔드 서버 불필요)
npm run dev
```

Docker가 있으면 `docker compose up --build`로 둘 다 띄울 수 있습니다.

## 테스트

```bash
cd backend
.venv/Scripts/python -m pytest -q
```

무안 9개 파일의 핵심 시트(summary · 결함집계(표) · 조사결과표)에 대해 머리글 행, 데이터 행, 합계 행, 제외 행, 여러 줄 머리글 이름을 검증합니다.

## 파서가 행을 나누는 규칙

- **제목·메타**: 표 위의 1~2칸짜리 행. `처리구역 : 몽탄_사창마을` 같은 값은 메타로 저장
- **머리글**: 글자 위주의 연속된 행. 병합 셀을 채워 위아래를 이어 한 열 이름으로 합침 (예: `구조적결함 균열 수평 대`). 머리글 안의 숫자(가중치)와 `x`는 이름에서 뺌
- **데이터**: 숫자가 30% 이상인 행
- **합계**: 첫 글자 칸이 합계·계·총계·소계·누계인 행
- **제외**: 라벨 칸(표에서 처음 글자가 나오는 열)이 빈 숫자 행. 머리글 바로 아래면 가중치 행, 그 밖은 보조 계산 행
- **설명**: 숫자가 없는 글자 영역
