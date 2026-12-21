# frontend

업무자료 자동 집계의 화면(Next.js 15 + Tailwind). 전체 설명은 저장소 루트의 README를 보세요.

- 웹 버전: https://novanana.github.io/handong_test/ (`main`에 푸시하면 `.github/workflows/pages.yml`이 배포)
- `NEXT_PUBLIC_API_BASE`가 없으면 브라우저 안 Python(Pyodide, `src/lib/py.worker.ts`)을 쓰고, 있으면 FastAPI 서버를 씁니다.
- `npm run dev` / `npm run build` 전에 `scripts/prepare-python.mjs`가 `public/pyodide/`를 준비합니다.
- 정적 빌드: `STATIC_EXPORT=1 NEXT_PUBLIC_BASE_PATH=/handong_test npm run build` → `out/`
- `npm run smoke:py`: Node의 Pyodide로 무안 파일을 처리해 PRD 기준값을 확인합니다(조사자료 폴더 필요).
