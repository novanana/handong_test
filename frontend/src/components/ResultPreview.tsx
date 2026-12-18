"use client";

import { AggregateResult, Cell, FileReport, JobResult, ResultCheck, RowsResult } from "@/lib/api";

const STATUS = {
  ok: { text: "검산 정상", cls: "bg-emerald-100 text-emerald-800" },
  warn: { text: "검산 경고", cls: "bg-amber-100 text-amber-800" },
  error: { text: "검산 오류", cls: "bg-rose-100 text-rose-800" },
} as const;
const MARK: Record<ResultCheck["level"], string> = { ok: "✓", info: "·", warn: "!", error: "✗" };
const MARK_CLS: Record<ResultCheck["level"], string> = {
  ok: "text-emerald-700", info: "text-slate-500", warn: "text-amber-700", error: "text-rose-700",
};

export function StatusBadge({ status }: { status: keyof typeof STATUS }) {
  return <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${STATUS[status].cls}`}>{STATUS[status].text}</span>;
}

function Checks({ checks }: { checks: ResultCheck[] }) {
  if (!checks.length) return null;
  const problems = checks.filter((c) => c.level === "error" || c.level === "warn");
  const rest = checks.filter((c) => c.level === "ok" || c.level === "info");
  const line = (c: ResultCheck, i: number) => (
    <li key={i} className="flex gap-1.5"><span className={MARK_CLS[c.level]}>{MARK[c.level]}</span><span>{c.message}</span></li>
  );
  return (
    <div className="mt-2 text-xs text-slate-700">
      {problems.length > 0 && <ul className="space-y-0.5">{problems.map(line)}</ul>}
      {rest.length > 0 && (
        <details className="mt-1">
          <summary className="cursor-pointer text-slate-500">검산 통과 항목 {rest.length}개</summary>
          <ul className="mt-1 space-y-0.5">{rest.map(line)}</ul>
        </details>
      )}
    </div>
  );
}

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
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
            {s.title} <span className="font-normal text-slate-500">· {s.rows.length}행</span>
            {s.check_status && <StatusBadge status={s.check_status} />}
          </h3>
          <div className="max-h-[28rem] overflow-auto">
            {s.kind === "aggregate" ? <AggregateTable res={s} /> : <RowsTable res={s} />}
          </div>
          <FileReports files={s.files} />
          <Checks checks={s.checks ?? []} />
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
