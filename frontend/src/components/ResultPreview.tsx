"use client";

import ResultChart from "@/components/ResultChart";
import { AggregateResult, Cell, Comparison, DrillTarget, FileReport, JobResult, ResultCheck, RowsResult, SheetComparison } from "@/lib/api";

type Compared = Extract<SheetComparison, { comparable: true }>;
type OpenRow = (fileId: string, sheetIndex: number, row: number) => void;

/** Change since the compared run, under a number: ▲ up, ▼ down; nothing when equal or not comparable. */
function Delta({ d }: { d: number | null | undefined }) {
  if (d === null || d === undefined || d === 0) return null;
  const up = d > 0;
  return (
    <span className={`block text-[10px] leading-tight ${up ? "text-sky-700" : "text-orange-700"}`}>
      {up ? "▲" : "▼"} {Math.abs(d).toLocaleString("ko-KR", { maximumFractionDigits: 3 })}
    </span>
  );
}

const NewChip = () => <span className="ml-1 rounded bg-sky-100 px-1 text-[10px] font-semibold text-sky-800">신규</span>;

function Gone({ cmp }: { cmp: Compared }) {
  if (!cmp.gone.length) return null;
  return (
    <details className="mt-2 text-xs text-slate-700" open={cmp.gone.length <= 5}>
      <summary className="cursor-pointer text-orange-800">직전 회차에만 있던 항목 {cmp.gone.length}개 (이번에는 없음)</summary>
      <ul className="mt-1 space-y-0.5">
        {cmp.gone.map((g, i) => (
          <li key={i}>
            <b>{[g.district ?? "(분구 없음)", ...(g.groups ?? [])].map(String).join(" ")}</b>
            {g.file ? ` · ${g.file}` : ""} ·{" "}
            {g.labels.map((l, j) => (typeof g.values[j] === "number" ? `${l} ${show(g.values[j])}` : null)).filter(Boolean).slice(0, 6).join(", ")}
          </li>
        ))}
      </ul>
    </details>
  );
}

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

function AggregateTable({ res, cmp, onDrill }: {
  res: AggregateResult; cmp?: Compared; onDrill?: (t: Omit<DrillTarget, "sheet_index">) => void;
}) {
  const districts = [...new Set(res.rows.map((r) => r.district))];
  const click = (t: Omit<DrillTarget, "sheet_index">) => (onDrill ? () => onDrill(t) : undefined);
  const cell = onDrill ? `${num} cursor-pointer hover:bg-sky-50 hover:underline` : num;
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
            ...rows.map((r, i) => {
              const c = cmp?.rows[res.rows.indexOf(r)];
              return (
                <tr key={`${d}-${i}`}>
                  <td className={td}>{d ?? "(분구 없음)"}{c?.status === "new" && <NewChip />}</td>
                  {r.groups.map((g, j) => <td key={j} className={typeof g === "number" ? num : td}>{show(g)}</td>)}
                  {r.values.map((v, j) => (
                    <td key={j} className={cell} title={onDrill ? "눌러서 근거(원본 행) 보기" : undefined}
                      onClick={click({ measure_index: j, scope: "row", district: d, groups: r.groups })}>
                      {show(v)}<Delta d={c?.deltas[j]} />
                    </td>
                  ))}
                </tr>
              );
            }),
            res.group_labels.length > 0 && (
              <tr key={`${d}-sub`} className="bg-slate-100 font-semibold">
                <td className={td} colSpan={1 + res.group_labels.length}>{d ?? "(분구 없음)"} 소계</td>
                {res.measure_labels.map((_, j) => (
                  <td key={j} className={cell} onClick={click({ measure_index: j, scope: "district", district: d })}>{show(sum(rows, j))}</td>
                ))}
              </tr>
            ),
          ];
        })}
        <tr className="bg-amber-50 font-semibold">
          <td className={td} colSpan={1 + res.group_labels.length}>합계</td>
          {res.measure_labels.map((_, j) => (
            <td key={j} className={cell} onClick={click({ measure_index: j, scope: "total" })}>
              {show(sum(res.rows, j))}<Delta d={cmp?.totals.delta[j]} />
            </td>
          ))}
        </tr>
      </tbody>
    </table>
  );
}

function RowsTable({ res, cmp, onOpenRow }: { res: RowsResult; cmp?: Compared; onOpenRow?: OpenRow }) {
  return (
    <table className="border-collapse text-xs">
      <thead>
        <tr>
          <th className={th}>분구</th>
          {res.labels.map((l) => <th key={l} className={th}>{l}</th>)}
        </tr>
      </thead>
      <tbody>
        {res.rows.map((r, i) => {
          const c = cmp?.rows[i];
          const open = onOpenRow && r.sheet_index !== null && r.sheet_index !== undefined
            ? () => onOpenRow(r.file_id, r.sheet_index as number, r.row) : undefined;
          return (
            <tr key={i}>
              <td className={`${td} ${open ? "cursor-pointer text-sky-700 hover:underline" : ""}`} onClick={open}
                title={`${r.file} / ${r.row}행${open ? " (눌러서 원본 보기)" : ""}`}>
                {r.district ?? "(분구 없음)"}{c?.status === "new" && <NewChip />}
              </td>
              {r.values.map((v, j) => (
                <td key={j} className={typeof v === "number" ? num : td}>{show(v)}<Delta d={c?.deltas[j]} /></td>
              ))}
            </tr>
          );
        })}
        {res.kind === "totals" && (
          <tr className="bg-amber-50 font-semibold">
            <td className={td}>합계</td>
            {res.labels.map((l, j) => (
              <td key={j} className={num}>
                {res.numeric[j] && !/%|률|율|비율|평균/.test(l)
                  ? show(round(res.rows.reduce((a, r) => a + ((r.values[j] as number) ?? 0), 0)))
                  : ""}
                <Delta d={cmp?.totals.delta[j]} />
              </td>
            ))}
          </tr>
        )}
      </tbody>
    </table>
  );
}

export default function ResultPreview({ result, comparison, onDrill, onOpenRow }: {
  result: JobResult;
  comparison?: Comparison | null;
  onDrill?: (t: DrillTarget) => void;
  onOpenRow?: OpenRow;
}) {
  return (
    <div className="space-y-6">
      {result.sheets.map((s, si) => {
        const c = comparison?.sheets[si];
        const cmp = c && c.comparable ? c : undefined;
        return (
        <section key={s.title} className="rounded-lg border border-slate-200 bg-white p-3">
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
            {s.title} <span className="font-normal text-slate-500">· {s.rows.length}행</span>
            {s.check_status && <StatusBadge status={s.check_status} />}
          </h3>
          <div className="max-h-[28rem] overflow-auto">
            {s.kind === "aggregate"
              ? <AggregateTable res={s} cmp={cmp} onDrill={onDrill && ((t) => onDrill({ ...t, sheet_index: si }))} />
              : <RowsTable res={s} cmp={cmp} onOpenRow={onOpenRow} />}
          </div>
          {s.kind === "aggregate" && <ResultChart res={s} />}
          {c && !c.comparable && comparison?.base && <p className="mt-1 text-xs text-slate-500">비교 안 함: {c.reason}</p>}
          {cmp && cmp.missing_labels.length > 0 && (
            <p className="mt-1 text-xs text-slate-500">직전 회차에 없던 열이라 비교하지 않았어요: {cmp.missing_labels.join(", ")}</p>
          )}
          {cmp && <Gone cmp={cmp} />}
          <FileReports files={s.files} />
          <Checks checks={s.checks ?? []} />
          {s.warnings.length > 0 && (
            <ul className="mt-1 list-inside list-disc text-xs text-amber-700">
              {s.warnings.slice(0, 10).map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
        </section>
        );
      })}
    </div>
  );
}
