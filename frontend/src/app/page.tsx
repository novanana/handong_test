import RecentBatches from "@/components/RecentBatches";
import UploadPanel from "@/components/UploadPanel";

export default function Home() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <h1 className="text-2xl font-bold text-slate-900">업무자료 자동 집계</h1>
      <p className="mt-1 text-sm text-slate-600">
        조사 엑셀을 올리면 시트마다 머리글·데이터·합계 행을 찾아 보여줘요. 1단계: 업로드와 시트 인식.
      </p>
      <div className="mt-6">
        <UploadPanel />
      </div>
      <h2 className="mb-2 mt-10 text-sm font-semibold text-slate-700">최근 올린 자료</h2>
      <RecentBatches />
    </main>
  );
}
