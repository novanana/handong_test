"use client";

import { AggregateResult, Cell, FileReport, JobResult, RowsResult } from "@/lib/api";

function show(v: Cell | undefined): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return v.toLocaleString("ko-KR", { maximumFractionDigits: 3 });
  return String(v);
}

const round = (n: number) => Math.round(n * 1e6) / 1e6;

function FileReports({ files }: { files: FileReport[] }) {
  return (
    <ul className="mt-2 space-y-0.5 text-xs text-slate-600">
      {files.map((f) => (
        <li key={f.file_id}>
          <b className="text-slate-800">{f.district ?? "분구 없음"}</b> · {f.file}:{" "}
          {f.warning ? (
            <span className="text-amber-700">{f.warning}</span>
          ) : (
            <>
              {f.rows}행 중 <b>{f.included}</b>행 포함
              {f.excluded.length > 0 && (
                <span className="text-rose-700"> · 제외 {f.excluded.map((e) => `${e.reason} ${e.count}건`).join(", ")}</span>
              )}
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

const th = "border border-slate-200 bg-sky-50 px-2 py-1 text-center font-medium text-sky-900";
const td = "border border-slate-200 px-2 py-0.5";
const num = `${td} text-right tabular-nums`;

function AggregateTable({ res }: { res: AggregateResult }) {
  const districts = [...new Set(res.rows.map((r) => r.district))];
  const sum = (rows: AggregateResult["rows"], i: number) => round(rows.reduce((a, r) => a + (r.values[i] ?? 0), 0));
  return (
    <table className="border-collapse text-xs">
      <thead>
        <tr>
          <th className={th}>분구</th>
          {res.group_labels.map((l) => <th key={l} className={th}>{l}</th>)}
          {res.measure_labels.map((l) => <th key={l} className={th}>{l}</th>)}
        </tr>
      </thead>
      <tbody>
        {districts.map((d) => {
          const rows = res.rows.filter((r) => r.district === d);
          return [
            ...rows.map((r, i) => (
              <tr key={`${d}-${i}`}>
                <td className={td}>{d ?? "(분구 없음)"}</td>
                {r.groups.map((g, j) => <td key={j} className={typeof g === "number" ? num : td}>{show(g)}</td>)}
                {r.values.map((v, j) => <td key={j} className={num}>{show(v)}</td>)}
              </tr>
            )),
            res.group_labels.length > 0 && (
              <tr key={`${d}-sub`} className="bg-slate-100 font-semibold">
                <td className={td} colSpan={1 + res.group_labels.length}>{d ?? "(분구 없음)"} 소계</td>
                {res.measure_labels.map((_, j) => <td key={j} className={num}>{show(sum(rows, j))}</td>)}
              </tr>
            ),
          ];
        })}
        <tr className="bg-amber-50 font-semibold">
          <td className={td} colSpan={1 + res.group_labels.length}>합계</td>
          {res.measure_labels.map((_, j) => <td key={j} className={num}>{show(sum(res.rows, j))}</td>)}
        </tr>
      </tbody>
    </table>
  );
}

function RowsTable({ res }: { res: RowsResult }) {
  return (
    <table className="border-collapse text-xs">
      <thead>
        <tr>
          <th className={th}>분구</th>
          {res.labels.map((l) => <th key={l} className={th}>{l}</th>)}
        </tr>
      </thead>
      <tbody>
        {res.rows.map((r, i) => (
          <tr key={i}>
            <td className={td} title={`${r.file} / ${r.row}행`}>{r.district ?? "(분구 없음)"}</td>
            {r.values.map((v, j) => <td key={j} className={typeof v === "number" ? num : td}>{show(v)}</td>)}
          </tr>
        ))}
        {res.kind === "totals" && (
          <tr className="bg-amber-50 font-semibold">
            <td className={td}>합계</td>
            {res.labels.map((l, j) => (
              <td key={j} className={num}>
                {res.numeric[j] && !/%|률|율|비율|평균/.test(l)
                  ? show(round(res.rows.reduce((a, r) => a + ((r.values[j] as number) ?? 0), 0)))
                  : ""}
              </td>
            ))}
          </tr>
        )}
      </tbody>
    </table>
  );
}

export default function ResultPreview({ result }: { result: JobResult }) {
  return (
    <div className="space-y-6">
      {result.sheets.map((s) => (
        <section key={s.title} className="rounded-lg border border-slate-200 bg-white p-3">
          <h3 className="mb-2 text-sm font-semibold text-slate-800">
            {s.title} <span className="font-normal text-slate-500">· {s.rows.length}행</span>
          </h3>
          <div className="max-h-[28rem] overflow-auto">
            {s.kind === "aggregate" ? <AggregateTable res={s} /> : <RowsTable res={s} />}
          </div>
          <FileReports files={s.files} />
          {s.warnings.length > 0 && (
            <ul className="mt-1 list-inside list-disc text-xs text-amber-700">
              {s.warnings.slice(0, 10).map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}
