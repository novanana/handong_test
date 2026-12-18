# 업무자료 자동 집계

조사 엑셀(CCTV·맨홀·연막 등)을 올리면 시트마다 머리글·데이터·합계 행을 찾아 보여주고, 이후 단계에서 조건별 집계와 엑셀 내보내기를 합니다. 요구사항은 PRD(Claude Docs) 참고.

현재 단계: **1단계 · 기반·엑셀 읽기**

## 구성

| 폴더 | 내용 |
| --- | --- |
| `backend/` | FastAPI + SQLite. 업로드, 엑셀 파서(`app/parser/excel.py`), 분구·조사 종류 판별(`app/classify.py`, 별칭 사전 `app/data/aliases.json`) |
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
