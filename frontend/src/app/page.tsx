"use client";

import BackupPanel from "@/components/BackupPanel";
import RecentBatches from "@/components/RecentBatches";
import UploadPanel from "@/components/UploadPanel";
import { IN_BROWSER } from "@/lib/api";

export default function Home() {
  return (
    <main className="mx-auto max-w-3xl px-4 py-10">
      <h1 className="text-2xl font-bold text-slate-900">업무자료 자동 집계</h1>
      <p className="mt-1 text-sm text-slate-600">
        조사 엑셀을 올리면 시트마다 머리글·데이터·합계 행을 찾고, 저장한 작업으로 조건별 집계표를 만들어 엑셀과 Word 보고서로 내려받아요.
      </p>
      {IN_BROWSER && (
        <p className="mt-2 rounded-md bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          올린 파일은 서버로 보내지 않고 이 브라우저 안에서만 처리해요. 작업·별칭 사전과 최근 자료 5개는 이 브라우저에 저장돼요.
          다른 PC에서 쓰려면 아래 백업 파일로 옮기세요.
        </p>
      )}
      <div className="mt-6">
        <UploadPanel />
      </div>
      <h2 className="mb-2 mt-10 text-sm font-semibold text-slate-700">최근 올린 자료</h2>
      <RecentBatches />
      <h2 className="mb-2 mt-10 text-sm font-semibold text-slate-700">백업</h2>
      <BackupPanel />
    </main>
  );
}
