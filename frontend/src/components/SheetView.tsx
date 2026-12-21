"use client";

import { useEffect, useMemo, useRef } from "react";
import { Cell, RowKind, SheetDetail, TableInfo } from "@/lib/api";

const KIND_STYLE: Record<RowKind, { row: string; label: string; chip: string }> = {
  title: { row: "bg-slate-100 italic text-slate-600", label: "제목", chip: "bg-slate-200 text-slate-700" },
  meta: { row: "bg-slate-50 text-slate-600", label: "메타", chip: "bg-slate-100 text-slate-600" },
  header: { row: "bg-sky-50 font-medium text-sky-900", label: "머리글", chip: "bg-sky-100 text-sky-800" },
  data: { row: "bg-white text-slate-800", label: "데이터", chip: "bg-white text-slate-700 border border-slate-300" },
  total: { row: "bg-amber-50 font-semibold text-amber-900", label: "합계", chip: "bg-amber-100 text-amber-800" },
  excluded: { row: "bg-rose-50 text-rose-700", label: "제외", chip: "bg-rose-100 text-rose-700" },
  note: { row: "bg-white text-slate-400", label: "설명", chip: "bg-slate-50 text-slate-400 border border-slate-200" },
};

function colLetter(n: number): string {
  let s = "";
  while (n > 0) {
    const m = (n - 1) % 26;
    s = String.fromCharCode(65 + m) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

function show(v: Cell): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("ko-KR") : v.toLocaleString("ko-KR", { maximumFractionDigits: 4 });
  return String(v);
}

export function Legend() {
  return (
    <div className="flex flex-wrap gap-1.5 text-xs">
      {(Object.keys(KIND_STYLE) as RowKind[]).map((k) => (
        <span key={k} className={`rounded px-2 py-0.5 ${KIND_STYLE[k].chip}`}>{KIND_STYLE[k].label}</span>
      ))}
    </div>
  );
}

function TableCard({ table }: { table: TableInfo }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
      <div className="flex items-baseline justify-between gap-2">
        <h4 className="font-semibold text-slate-800">
          표 {table.index + 1}{table.title ? ` · ${table.title}` : ""}
        </h4>
        <span className="text-slate-500">
          {colLetter(table.first_col)}~{colLetter(table.last_col)}열 · 머리글 {table.header_rows.join(", ") || "-"}행
        </span>
      </div>
      {Object.keys(table.meta).length > 0 && (
        <p className="mt-1 text-slate-600">
          {Object.entries(table.meta).map(([k, v]) => `${k}: ${show(v)}`).join(" · ")}
        </p>
      )}
      <p className="mt-2 text-slate-700">
        데이터 <b>{table.data_row_count}</b>행 · 합계 <b>{table.totals.length}</b>행
        {table.totals.length > 0 && ` (${table.totals.map((t) => t.row).join(", ")}행)`} · 제외 <b>{table.excluded.length}</b>행
      </p>
      {table.excluded.length > 0 && (
        <ul className="mt-1 list-inside list-disc text-rose-700">
          {table.excluded.map((e) => <li key={e.row}>{e.row}행: {e.reason}</li>)}
        </ul>
      )}
      <details className="mt-2">
        <summary className="cursor-pointer text-slate-600">인식된 열 이름 {table.columns.length}개</summary>
        <ol className="mt-1 max-h-48 space-y-0.5 overflow-auto">
          {table.columns.map((c) => (
            <li key={c.index} className="flex gap-2">
              <span className="w-8 shrink-0 text-slate-400">{c.letter}</span>
              <span className="text-slate-800">{c.label}</span>
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}

export default function SheetView({ sheet, highlightRow }: { sheet: SheetDetail; highlightRow?: number }) {
  const width = useMemo(() => Math.max(1, ...sheet.grid.map((r) => r.length)), [sheet]);
  const highlighted = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    highlighted.current?.scrollIntoView({ block: "center" });
  }, [sheet, highlightRow]);

  // merged ranges: the anchor cell spans, covered cells are skipped
  const { spans, covered } = useMemo(() => {
    const spans = new Map<string, { rowSpan: number; colSpan: number }>();
    const covered = new Set<string>();
    for (const [r1, c1, r2, c2] of sheet.merged) {
      const rEnd = Math.min(r2, sheet.shown_rows);
      if (c1 > width) continue;
      spans.set(`${r1}:${c1}`, { rowSpan: rEnd - r1 + 1, colSpan: Math.min(c2, width) - c1 + 1 });
      for (let r = r1; r <= rEnd; r++)
        for (let c = c1; c <= Math.min(c2, width); c++) if (r !== r1 || c !== c1) covered.add(`${r}:${c}`);
    }
    return { spans, covered };
  }, [sheet, width]);

  const errorCells = useMemo(() => new Set(sheet.errors.map((e) => `${e.row}:${e.col}`)), [sheet]);

  return (
    <div className="flex min-h-0 flex-1 gap-4">
      <div className="min-w-0 flex-1 overflow-auto rounded-lg border border-slate-200 bg-white">
        <table className="border-collapse text-xs">
          <thead className="sticky top-0 z-10 bg-slate-100 text-slate-500">
            <tr>
              <th className="sticky left-0 z-20 w-20 border border-slate-200 bg-slate-100 px-1">행 / 종류</th>
              {Array.from({ length: width }, (_, i) => (
                <th key={i} className="min-w-16 border border-slate-200 px-1 font-normal">{colLetter(i + 1)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sheet.grid.map((row, ri) => {
              const r = ri + 1;
              const info = sheet.row_kinds[String(r)];
              const style = info ? KIND_STYLE[info.kind] : null;
              return (
                <tr key={r} ref={r === highlightRow ? highlighted : undefined} title={info?.reason}
                  className={`${style?.row ?? "text-slate-300"} ${r === highlightRow ? "outline outline-2 -outline-offset-2 outline-sky-500" : ""}`}>
                  <td className="sticky left-0 z-[5] whitespace-nowrap border border-slate-200 bg-inherit px-1 text-slate-500">
                    <span className="inline-block w-7 text-right">{r}</span>{" "}
                    {style && <span className={`rounded px-1 text-[10px] ${style.chip}`}>{style.label}</span>}
                  </td>
                  {Array.from({ length: width }, (_, ci) => {
                    const c = ci + 1;
                    const key = `${r}:${c}`;
                    if (covered.has(key)) return null;
                    const span = spans.get(key);
                    const v = row[ci] ?? null;
                    return (
                      <td key={c} rowSpan={span?.rowSpan} colSpan={span?.colSpan}
                        className={`max-w-56 truncate border border-slate-200 px-1 py-0.5 ${
                          typeof v === "number" ? "text-right tabular-nums" : ""
                        } ${errorCells.has(key) ? "bg-rose-200 font-bold text-rose-800" : ""}`}
                        title={v === null ? undefined : String(v)}>
                        {show(v)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
        {sheet.shown_rows < sheet.max_row && (
          <p className="p-2 text-xs text-slate-500">처음 {sheet.shown_rows}행만 보여줘요 (전체 {sheet.max_row}행).</p>
        )}
      </div>
      <aside className="w-80 shrink-0 space-y-3 overflow-auto">
        <h3 className="text-sm font-semibold text-slate-700">인식된 표 {sheet.tables.length}개</h3>
        {sheet.errors.length > 0 && (
          <p className="rounded-md bg-rose-50 p-2 text-xs text-rose-700">
            오류값 셀 {sheet.errors.length}개: {sheet.errors.slice(0, 5).map((e) => `${colLetter(e.col)}${e.row} ${e.value}`).join(", ")}
          </p>
        )}
        {sheet.tables.map((t) => <TableCard key={t.index} table={t} />)}
        {sheet.tables.length === 0 && <p className="text-xs text-slate-500">숫자 데이터가 있는 표를 찾지 못했어요.</p>}
      </aside>
    </div>
  );
}
