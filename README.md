# 업무자료 자동 집계

조사 엑셀(CCTV·맨홀·연막 등)을 올리면 시트마다 머리글·데이터·합계 행을 찾아 보여주고, 이후 단계에서 조건별 집계와 엑셀 내보내기를 합니다. 요구사항은 PRD(Claude Docs) 참고.

현재 단계: **3단계 · 작업 재사용·열 매핑·검산** 준비 중 (1단계 엑셀 읽기, 2단계 집계·내보내기 완료)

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
| `frontend/` | Next.js 15 + Tailwind. 업로드 화면, 시트 인식 결과 화면 |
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
npm run dev        # http://localhost:3000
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
