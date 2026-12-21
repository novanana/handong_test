"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import BatchView from "./BatchView";

// /batch?id=… rather than /batches/[id]: a static site (GitHub Pages) cannot have one page per upload.
function BatchFromQuery() {
  const id = useSearchParams().get("id");
  if (!id) return <main className="p-6 text-sm text-rose-600">어떤 자료를 열지 알 수 없어요. 처음 화면에서 다시 골라 주세요.</main>;
  return <BatchView key={id} id={id} />;
}

export default function BatchPage() {
  return (
    <Suspense fallback={<main className="p-6 text-sm text-slate-500">불러오는 중…</main>}>
      <BatchFromQuery />
    </Suspense>
  );
}
