"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { BatchListItem, listBatches } from "@/lib/api";

export default function RecentBatches() {
  const [items, setItems] = useState<BatchListItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listBatches().then(setItems).catch((e) => setError(String(e.message ?? e)));
  }, []);

  if (error) return <p className="text-sm text-rose-600">백엔드에 연결하지 못했어요: {error}</p>;
  if (!items) return <p className="text-sm text-slate-500">불러오는 중…</p>;
  if (!items.length) return <p className="text-sm text-slate-500">아직 올린 자료가 없어요.</p>;

  return (
    <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white text-sm">
      {items.map((b) => (
        <li key={b.id}>
          <Link href={`/batches/${b.id}`} className="flex items-center justify-between px-4 py-2 hover:bg-slate-50">
            <span className="text-slate-700">{b.created_at.replace("T", " ")}</span>
            <span className="text-slate-500">파일 {b.parsed_count}/{b.file_count}개 분석</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
