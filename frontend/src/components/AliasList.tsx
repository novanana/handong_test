"use client";

import { useEffect, useState } from "react";
import { Alias, deleteAlias, listAliases } from "@/lib/api";

const KIND: Record<Alias["kind"], string> = { sheet: "시트", column: "열", value: "값" };

export default function AliasList({ refreshKey }: { refreshKey: number }) {
  const [aliases, setAliases] = useState<Alias[]>([]);

  useEffect(() => {
    listAliases().then(setAliases).catch(() => setAliases([]));
  }, [refreshKey]);

  return (
    <details className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
      <summary className="cursor-pointer font-semibold text-slate-700">열 별칭 사전 {aliases.length}개</summary>
      {aliases.length === 0 ? (
        <p className="mt-2 text-slate-500">아직 저장한 대응이 없어요. 실행 전 점검에서 이름을 연결하면 여기에 쌓여요.</p>
      ) : (
        <table className="mt-2 w-full border-collapse">
          <thead>
            <tr className="text-left text-slate-500">
              <th className="py-1 font-normal">종류</th><th className="font-normal">위치</th>
              <th className="font-normal">작업의 이름</th><th className="font-normal">새 파일의 이름</th><th />
            </tr>
          </thead>
          <tbody>
            {aliases.map((a) => (
              <tr key={a.id} className="border-t border-slate-100">
                <td className="py-1">{KIND[a.kind]}</td>
                <td className="text-slate-500">
                  {[a.category, a.sheet, a.column_name].filter(Boolean).join(" · ")}
                </td>
                <td>{a.canonical}</td>
                <td>{a.alias}</td>
                <td className="text-right">
                  <button type="button" className="text-slate-400 hover:text-rose-600"
                    onClick={async () => { await deleteAlias(a.id); setAliases(await listAliases()); }}>
                    삭제
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}
