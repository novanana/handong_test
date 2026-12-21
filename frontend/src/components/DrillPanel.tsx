"use client";

import { Cell, DrillResult } from "@/lib/api";

const AGG: Record<DrillResult["agg"], string> = { sum: "합계", count: "행 수", avg: "평균", min: "최솟값", max: "최댓값" };

const show = (v: Cell) =>
  v === null || v === undefined ? "" : typeof v === "number" ? v.toLocaleString("ko-KR", { maximumFractionDigits: 3 }) : String(v);

function scopeText(d: DrillResult): string {
  if (d.scope === "total") return "전체 합계";
  if (d.scope === "district") return `${d.district ?? "(분구 없음)"} 소계`;
  return [d.district ?? "(분구 없음)", ...(d.groups ?? [])].map(show).join(" ");
}

/** 근거 추적: the source rows behind one number. A row opens the source sheet at that row. */
export default function DrillPanel({ drill, onClose, onOpenRow }: {
  drill: DrillResult;
  onClose: () => void;
  onOpenRow?: (fileId: string, sheetIndex: number, row: number) => void;
}) {
  const th = "border border-slate-200 bg-slate-50 px-2 py-1 text-left font-medium text-slate-700";
  const td = "border border-slate-200 px-2 py-0.5";
  return (
    <section className="rounded-lg border border-sky-300 bg-white p-3 text-xs shadow-sm">
      <header className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">
            근거: {drill.title} · {scopeText(drill)} · {drill.measure_label} = {show(drill.result)}
          </h3>
          <p className="mt-0.5 text-slate-600">
            원본 {drill.rows.length}행의 {drill.column_label ? `'${drill.column_label}' ` : ""}{AGG[drill.agg]}예요.
            {onOpenRow && " 행을 누르면 원본 시트의 그 행으로 가요."}
          </p>
        </div>
        <button type="button" onClick={onClose} className="shrink-0 text-slate-500 hover:text-slate-800">닫기</button>
      </header>
      <div className="max-h-72 overflow-auto">
        <table className="border-collapse">
          <thead className="sticky top-0">
            <tr>
              <th className={th}>분구</th>
              <th className={th}>파일</th>
              <th className={th}>시트 · 행</th>
              {drill.group_labels.map((l) => <th key={`g-${l}`} className={th}>{l}</th>)}
              {drill.filter_labels.map((l, i) => <th key={`f-${i}`} className={th}>{l}</th>)}
              <th className={`${th} text-right`}>{drill.column_label ?? "개수"}</th>
            </tr>
          </thead>
          <tbody>
            {drill.rows.map((r, i) => {
              const open = onOpenRow && r.sheet_index !== null ? () => onOpenRow(r.file_id, r.sheet_index as number, r.row) : undefined;
              return (
                <tr key={i} onClick={open} className={open ? "cursor-pointer hover:bg-sky-50" : ""}>
                  <td className={td}>{r.district ?? "(분구 없음)"}</td>
                  <td className={`${td} max-w-64 truncate`} title={r.file}>{r.file}</td>
                  <td className={`${td} whitespace-nowrap text-sky-700`}>{r.sheet} · {r.row}행</td>
                  {r.groups.map((g, j) => <td key={`g${j}`} className={td}>{show(g)}</td>)}
                  {r.filters.map((f, j) => <td key={`f${j}`} className={td}>{show(f)}</td>)}
                  <td className={`${td} text-right tabular-nums ${r.counted ? "" : "text-amber-700"}`}
                    title={r.counted ? undefined : "숫자가 아니라 0으로 계산했어요"}>
                    {drill.column_label ? show(r.value) : 1}
                  </td>
                </tr>
              );
            })}
            {drill.rows.length === 0 && (
              <tr><td className={td} colSpan={4 + drill.group_labels.length + drill.filter_labels.length}>이 숫자에 들어간 행이 없어요.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
