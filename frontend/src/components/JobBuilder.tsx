"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import AliasList from "@/components/AliasList";
import ChatPanel from "@/components/ChatPanel";
import MappingPanel, { issueKey } from "@/components/MappingPanel";
import DrillPanel from "@/components/DrillPanel";
import ReportPanel from "@/components/ReportPanel";
import ResultPreview, { StatusBadge } from "@/components/ResultPreview";
import {
  CheckIssue, Comparison, DrillResult, DrillTarget, FilterOp, Job, JobResult, OutputSheet, RunMeta, SavedJob, Schema,
  SchemaColumn, SchemaTable, checkJob, compareJob, deleteJob, deleteRun, downloadJob, drillJob, duplicateJob, exportJob,
  getSchema, listJobs, listRuns, renameJob, runJob, saveJob,
} from "@/lib/api";

const KIND_LABEL: Record<OutputSheet["kind"], string> = {
  aggregate: "집계 (조건 + 묶어서 합산)",
  totals: "총계 모으기 (각 파일의 합계 행)",
  list: "목록 (조건에 맞는 행)",
};
const OP_LABEL: Record<FilterOp, string> = {
  in: "다음 중 하나", not_in: "다음 값 제외", eq: "같음", ne: "같지 않음", contains: "포함",
  gt: ">", gte: "≥", lt: "<", lte: "≤", not_empty: "값 있음", empty: "비어 있음",
};
const box = "rounded-md border border-slate-300 bg-white px-2 py-1 text-xs";

export function emptySheet(schema: Schema): OutputSheet {
  const category = Object.keys(schema.categories)[0] ?? "";
  const sheet = schema.categories[category]?.sheets.find((s) => s.tables.some((t) => t.total_rows > 0))
    ?? schema.categories[category]?.sheets[0];
  return {
    title: `시트${Math.floor(Math.random() * 900 + 100)}`,
    kind: "aggregate",
    source: { category, sheet: sheet?.name ?? "", table: 0 },
    filters: [], group_by: [], measures: [], columns: [],
  };
}

function Chips({ options, selected, onToggle }: {
  options: { value: string; text: string }[]; selected: string[]; onToggle: (v: string) => void;
}) {
  return (
    <div className="flex max-h-40 flex-wrap gap-1 overflow-auto">
      {options.map((o) => {
        const on = selected.includes(o.value);
        return (
          <button key={o.value} type="button" onClick={() => onToggle(o.value)} title={o.value}
            className={`rounded-full border px-2 py-0.5 text-[11px] ${
              on ? "border-sky-500 bg-sky-100 text-sky-900" : "border-slate-300 bg-white text-slate-600 hover:bg-slate-50"
            }`}>
            {o.text}
          </button>
        );
      })}
    </div>
  );
}

const toggle = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

export function SheetEditor({ sheet, schema, onChange, onRemove, onCopy }: {
  sheet: OutputSheet; schema: Schema; onChange: (s: OutputSheet) => void; onRemove?: () => void; onCopy?: () => void;
}) {
  const cat = schema.categories[sheet.source.category];
  const sheets = cat?.sheets ?? [];
  const table: SchemaTable | undefined = sheets.find((s) => s.name === sheet.source.sheet)?.tables
    .find((t) => t.index === sheet.source.table);
  const columns = table?.columns ?? [];
  const colByLabel = (ref: string): SchemaColumn | undefined =>
    columns.find((c) => c.label === ref) ?? columns.find((c) => c.name === ref);
  const set = (patch: Partial<OutputSheet>) => {
    if (patch.measures && sheet.chart) {
      const next = patch.measures;
      const same = next.length === sheet.measures.length;
      const moved = sheet.chart.measures
        .map((i) => { const j = next.indexOf(sheet.measures[i]); return j >= 0 ? j : same ? i : -1; })
        .filter((j) => j >= 0 && j < next.length);
      patch = { ...patch, chart: { ...sheet.chart, measures: moved } };
    }
    onChange({ ...sheet, ...patch });
  };
  const numeric = columns.filter((c) => c.kind === "number" || c.kind === "mixed");
  const colOptions = columns.map((c) => ({ value: c.label, text: c.name === c.label ? c.name : `${c.name}` }));

  return (
    <section className="space-y-3 rounded-lg border border-slate-200 bg-white p-3 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <input value={sheet.title} onChange={(e) => set({ title: e.target.value })} className={`${box} w-48 font-semibold`}
          placeholder="결과 시트 이름" />
        <select value={sheet.kind} onChange={(e) => set({ kind: e.target.value as OutputSheet["kind"] })} className={box}>
          {Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {onCopy && <button type="button" onClick={onCopy} className="ml-auto text-sky-700 hover:underline">시트 복사</button>}
        {onRemove && <button type="button" onClick={onRemove} className="text-rose-600 hover:underline">시트 삭제</button>}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <span className="w-16 text-slate-500">원본</span>
        <select value={sheet.source.category} className={box}
          onChange={(e) => set({ source: { category: e.target.value, sheet: schema.categories[e.target.value]?.sheets[0]?.name ?? "", table: 0 },
            filters: [], group_by: [], measures: [], columns: [] })}>
          {Object.entries(schema.categories).map(([k, v]) => <option key={k} value={k}>{k} ({v.file_count}개 파일)</option>)}
        </select>
        <select value={sheet.source.sheet} className={box}
          onChange={(e) => set({ source: { ...sheet.source, sheet: e.target.value, table: 0 }, filters: [], group_by: [], measures: [], columns: [] })}>
          {sheets.map((s) => <option key={s.name} value={s.name}>{s.name} ({s.file_count}개 파일)</option>)}
        </select>
        <select value={sheet.source.table} className={box}
          onChange={(e) => set({ source: { ...sheet.source, table: Number(e.target.value) }, filters: [], group_by: [], measures: [], columns: [] })}>
          {(sheets.find((s) => s.name === sheet.source.sheet)?.tables ?? []).map((t) => (
            <option key={t.index} value={t.index}>
              표 {t.index + 1}{t.title ? ` · ${t.title}` : ""} (데이터 {t.data_rows}행 · 합계 {t.total_rows}행)
            </option>
          ))}
        </select>
      </div>

      {sheet.kind !== "totals" && (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <span className="w-16 text-slate-500">조건</span>
            <button type="button" className="text-sky-700 hover:underline"
              onClick={() => set({ filters: [...sheet.filters, { column: columns.find((c) => c.kind === "text")?.label ?? columns[0]?.label ?? "", op: "in", values: [] }] })}>
              + 조건 추가
            </button>
            {sheet.filters.length === 0 && <span className="text-slate-400">조건 없음 (모든 데이터 행)</span>}
          </div>
          {sheet.filters.map((f, i) => {
            const col = colByLabel(f.column);
            const pickable = col && col.kind !== "empty" && col.distinct_count <= 60 && ["in", "not_in"].includes(f.op);
            const update = (patch: Partial<typeof f>) =>
              set({ filters: sheet.filters.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
            return (
              <div key={i} className="ml-16 space-y-1 rounded-md bg-slate-50 p-2">
                <div className="flex flex-wrap items-center gap-2">
                  <select value={col?.label ?? f.column} onChange={(e) => update({ column: e.target.value, values: [] })} className={box}>
                    {columns.map((c) => <option key={c.label} value={c.label}>{c.label}</option>)}
                  </select>
                  <select value={f.op} onChange={(e) => update({ op: e.target.value as FilterOp })} className={box}>
                    {Object.entries(OP_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  {!pickable && !["empty", "not_empty"].includes(f.op) && (
                    <input key={`${f.column}-${f.op}`} className={`${box} w-56`} placeholder="값 (여러 개면 쉼표로)"
                      defaultValue={f.values.join(", ")}
                      onBlur={(e) => update({ values: e.target.value.split(",").map((v) => v.trim()).filter(Boolean) })} />
                  )}
                  <button type="button" onClick={() => set({ filters: sheet.filters.filter((_, j) => j !== i) })}
                    className="ml-auto text-slate-500 hover:text-rose-600">삭제</button>
                </div>
                {pickable && (
                  <Chips options={col.values.map((v) => ({ value: String(v), text: String(v) }))}
                    selected={f.values.map(String)} onToggle={(v) => update({ values: toggle(f.values.map(String), v) })} />
                )}
              </div>
            );
          })}
        </div>
      )}

      {sheet.kind === "aggregate" && (
        <>
          <div className="flex gap-2">
            <span className="w-16 shrink-0 text-slate-500">묶음 기준</span>
            <div className="flex-1">
              <p className="mb-1 text-slate-400">분구는 항상 첫 번째로 묶어요. 추가로 묶을 열:</p>
              <Chips options={colOptions} selected={sheet.group_by.map((g) => colByLabel(g)?.label ?? g)}
                onToggle={(v) => set({ group_by: toggle(sheet.group_by.map((g) => colByLabel(g)?.label ?? g), v) })} />
            </div>
          </div>
          <div className="flex gap-2">
            <span className="w-16 shrink-0 text-slate-500">합산 열</span>
            <div className="flex-1 space-y-2">
              <Chips options={[{ value: "__count__", text: "행 수 세기" }, ...numeric.map((c) => ({ value: c.label, text: c.name }))]}
                selected={sheet.measures.map((m) => (m.agg === "count" ? "__count__" : colByLabel(m.column ?? "")?.label ?? m.column ?? ""))}
                onToggle={(v) => {
                  const keyOf = (m: OutputSheet["measures"][number]) =>
                    m.agg === "count" ? "__count__" : colByLabel(m.column ?? "")?.label ?? m.column ?? "";
                  const exists = sheet.measures.some((m) => keyOf(m) === v);
                  set({ measures: exists ? sheet.measures.filter((m) => keyOf(m) !== v)
                    : [...sheet.measures, v === "__count__" ? { agg: "count", label: "행 수" } : { column: v, agg: "sum" }] });
                }} />
              {sheet.measures.length > 0 && (
                <ol className="space-y-1">
                  {sheet.measures.map((m, i) => (
                    <li key={i} className="flex items-center gap-2">
                      <span className="w-40 truncate text-slate-600" title={m.column ?? ""}>
                        {i + 1}. {m.agg === "count" ? "행 수" : colByLabel(m.column ?? "")?.name ?? m.column}
                      </span>
                      <select value={m.agg} disabled={m.agg === "count"} className={box}
                        onChange={(e) => set({ measures: sheet.measures.map((x, j) => (j === i ? { ...x, agg: e.target.value as typeof m.agg } : x)) })}>
                        <option value="sum">합계</option><option value="avg">평균</option>
                        <option value="min">최소</option><option value="max">최대</option>
                        {m.agg === "count" && <option value="count">개수</option>}
                      </select>
                      <input className={`${box} w-36`} placeholder="결과 열 이름 (비우면 원래 이름)" value={m.label ?? ""}
                        onChange={(e) => set({ measures: sheet.measures.map((x, j) => (j === i ? { ...x, label: e.target.value || null } : x)) })} />
                      <button type="button" disabled={i === 0} className="text-slate-500 disabled:opacity-30"
                        onClick={() => { const ms = [...sheet.measures]; [ms[i - 1], ms[i]] = [ms[i], ms[i - 1]]; set({ measures: ms }); }}>↑</button>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          </div>
          <div className="flex gap-2">
            <span className="w-16 shrink-0 pt-1 text-slate-500">차트</span>
            <div className="flex-1 space-y-1">
              <select className={box} value={sheet.chart?.type ?? ""}
                onChange={(e) => set({ chart: e.target.value
                  ? { type: e.target.value as "bar" | "line", measures: sheet.chart?.measures ?? [] } : null })}>
                <option value="">없음</option>
                <option value="bar">막대</option>
                <option value="line">선</option>
              </select>
              {sheet.chart && sheet.measures.length > 0 && (
                <>
                  <p className="text-slate-400">그릴 합산 열 (고르지 않으면 첫 번째 열). 미리보기와 엑셀에 같이 들어가요. 단위가 다른 열은 따로 그리는 게 좋아요.</p>
                  <Chips options={sheet.measures.map((m, i) => ({
                    value: String(i),
                    text: m.label || (m.agg === "count" ? "행 수" : colByLabel(m.column ?? "")?.name ?? m.column ?? ""),
                  }))}
                    selected={sheet.chart.measures.map(String)}
                    onToggle={(v) => sheet.chart && set({ chart: { ...sheet.chart,
                      measures: toggle(sheet.chart.measures, Number(v)).sort((a, b) => a - b) } })} />
                </>
              )}
            </div>
          </div>
        </>
      )}

      {sheet.kind !== "aggregate" && (
        <div className="flex gap-2">
          <span className="w-16 shrink-0 text-slate-500">보일 열</span>
          <div className="flex-1">
            <p className="mb-1 text-slate-400">
              {sheet.columns.length ? `${sheet.columns.length}개 선택` : "선택하지 않으면 모든 열"}
              {sheet.kind === "totals" && " · 합계 행이 비어 있는 열은 자동으로 빠지고, 열 이름은 머리글 전체를 써요"}
            </p>
            <Chips options={colOptions} selected={sheet.columns.map((c) => colByLabel(c)?.label ?? c)}
              onToggle={(v) => set({ columns: toggle(sheet.columns.map((c) => colByLabel(c)?.label ?? c), v) })} />
          </div>
        </div>
      )}
    </section>
  );
}

/** A job JSON written by hand may leave out lists the engine treats as empty: fill them in so the editor can show it. */
export function withDefaults(raw: unknown): Job {
  const job = raw as Partial<Job> | null;
  if (!job || !Array.isArray(job.sheets)) throw new Error("sheets가 없어요");
  return {
    name: job.name ?? "",
    auto_run: !!job.auto_run,
    sheets: job.sheets.map((s) => ({
      ...s,
      source: { ...s.source, table: s.source?.table ?? 0 },
      filters: (s.filters ?? []).map((f) => ({ ...f, op: f.op ?? "in", values: f.values ?? [] })),
      group_by: s.group_by ?? [],
      measures: (s.measures ?? []).map((m) => ({ ...m, agg: m.agg ?? "sum" })),
      columns: s.columns ?? [],
      chart: s.chart ? { type: s.chart.type ?? "bar", measures: s.chart.measures ?? [] } : null,
    })),
  };
}

function runText(r: RunMeta): string {
  return `${r.ran_at.replace("T", " ").slice(0, 16)} 내려받음 · 자료 ${r.batch_created_at.replace("T", " ").slice(0, 16)}`;
}

export default function JobBuilder({ batchId, onOpenRow, requested }: {
  batchId: string;
  onOpenRow?: (fileId: string, sheetIndex: number, row: number) => void;
  requested?: { job: Job; nonce: number } | null; // a job opened from 자동 집계
}) {
  const [schema, setSchema] = useState<Schema | null>(null);
  const [job, setJob] = useState<Job>({ name: "집계", sheets: [] });
  const [result, setResult] = useState<JobResult | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<SavedJob[]>([]);
  const [showJson, setShowJson] = useState(false);
  const [jsonText, setJsonText] = useState("");
  const [history, setHistory] = useState<Job[]>([]); // specs replaced by chat proposals, for 되돌리기
  const [issues, setIssues] = useState<CheckIssue[] | null>(null);
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const [aliasVersion, setAliasVersion] = useState(0);
  const importInput = useRef<HTMLInputElement>(null);
  // stage 4: 직전 회차 비교 and 근거 추적
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [runs, setRuns] = useState<RunMeta[]>([]);
  const [baseRun, setBaseRun] = useState<string>("auto"); // "auto" | "none" | a run id
  const [drill, setDrill] = useState<DrillResult | null>(null);

  useEffect(() => {
    getSchema(batchId).then((s) => {
      setSchema(s);
      setJob((j) => (j.sheets.length ? j : { ...j, sheets: [emptySheet(s)] }));
    }).catch((e) => setError(e.message));
    listJobs().then(setSaved).catch(() => {});
  }, [batchId]);

  useEffect(() => setJsonText(JSON.stringify(job, null, 2)), [job]);
  useEffect(() => {
    if (!requested) return;
    setJob(withDefaults(requested.job));
    setIssues(null);
    setDismissed(new Set());
    preview(withDefaults(requested.job), new Set());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requested?.nonce]);

  const act = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const canRun = useMemo(() => job.sheets.length > 0 && job.sheets.every((s) => s.kind !== "aggregate" || s.measures.length > 0), [job]);

  // 실행 전 점검 first: names the files don't have open the mapping panel instead of failing the run
  const precheck = async (target: Job, skip: Set<string>): Promise<boolean> => {
    const check = await checkJob(batchId, target);
    const open = check.issues.filter((i) => !skip.has(issueKey(i)));
    setIssues(open.length ? open : null);
    return open.length === 0;
  };

  const refreshRuns = async (target: Job, base = baseRun) => {
    const all = await listRuns(target.name).catch(() => [] as RunMeta[]);
    setRuns(all);
    if (base === "none") { setComparison(null); return; }
    setComparison(await compareJob(batchId, target, base === "auto" ? null : base).catch(() => null));
  };

  const preview = (target: Job = job, skip: Set<string> = dismissed) =>
    act("미리보기", async () => {
      setDrill(null);
      if (!(await precheck(target, skip))) { setResult(null); return; }
      setResult(await runJob(batchId, target));
      await refreshRuns(target);
    });

  const openDrill = (t: DrillTarget) => act("근거 찾기", async () => setDrill(await drillJob(batchId, job, t)));

  const download = () =>
    act("내보내기", async () => {
      if (!(await precheck(job, dismissed))) return;
      const checked = await runJob(batchId, job);
      setResult(checked);
      if (checked.check_status === "error"
        && !window.confirm("검산 오류가 있어요. 결과 화면의 검산 항목을 확인하세요. 그래도 내려받을까요?")) return;
      await exportJob(batchId, job);
      await refreshRuns(job); // the download saved this result as a run
    });

  const current = saved.find((s) => s.name === job.name);
  const importJson = async (file: File | undefined) => {
    if (!file) return;
    try {
      const parsed = withDefaults(JSON.parse(await file.text()));
      setJob({ ...parsed, name: parsed.name || file.name.replace(/\.json$/i, "") });
      setResult(null);
      setIssues(null);
    } catch (e) {
      setError(`작업 파일을 읽지 못했어요: ${(e as Error).message}`);
    }
  };

  const applyJob = (next: Job, remember: boolean) => {
    if (remember) setHistory((h) => [...h, job]);
    setJob(next);
    preview(next);
  };
  const undo = () => {
    const prev = history[history.length - 1];
    if (!prev) return;
    setHistory((h) => h.slice(0, -1));
    applyJob(prev, false);
  };

  if (!schema) return <p className="text-xs text-slate-500">{error ?? "열 정보를 불러오는 중…"}</p>;

  return (
    <div className="flex min-h-0 flex-1 gap-4">
      <div className="w-[34rem] shrink-0 space-y-3 overflow-auto pr-1">
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white p-3 text-xs">
          <span className="text-slate-500">파일 이름</span>
          <input value={job.name} onChange={(e) => setJob({ ...job, name: e.target.value })} className={`${box} w-56`} />
          <select className={box} value="" onChange={(e) => {
            const found = saved.find((s) => s.id === e.target.value);
            if (found) { setJob(found.spec); setResult(null); setIssues(null); setDismissed(new Set()); }
          }}>
            <option value="">저장한 작업 불러오기…</option>
            {saved.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <button type="button" className="text-sky-700 hover:underline"
            onClick={() => act("저장", async () => { await saveJob(job.name, job); setSaved(await listJobs()); })}>
            작업 저장
          </button>
          <label className="flex items-center gap-1 text-slate-600" title="저장하면, 자료를 올릴 때마다 자동 집계 탭에서 바로 실행돼요">
            <input type="checkbox" checked={!!job.auto_run} onChange={(e) => setJob({ ...job, auto_run: e.target.checked })} />
            업로드할 때 자동 실행
          </label>
          {current && (
            <>
              <button type="button" className="text-sky-700 hover:underline"
                onClick={() => act("복제", async () => {
                  const copy = await duplicateJob(current.id);
                  setSaved(await listJobs());
                  setJob(copy.spec);
                })}>복제</button>
              <button type="button" className="text-sky-700 hover:underline"
                onClick={() => {
                  const name = window.prompt("새 작업 이름", current.name)?.trim();
                  if (name && name !== current.name)
                    act("이름 바꾸기", async () => {
                      const renamed = await renameJob(current.id, name);
                      setSaved(await listJobs());
                      setJob({ ...job, name: renamed.name });
                    });
                }}>이름 바꾸기</button>
              <button type="button" className="text-sky-700 hover:underline"
                onClick={() => act("파일 저장", () => downloadJob(current))}>JSON 내보내기</button>
              <button type="button" className="text-slate-500 hover:text-rose-600"
                onClick={() => {
                  if (window.confirm(`'${current.name}' 작업을 삭제할까요?`))
                    act("삭제", async () => { await deleteJob(current.id); setSaved(await listJobs()); });
                }}>저장본 삭제</button>
            </>
          )}
          <button type="button" className="text-sky-700 hover:underline" onClick={() => importInput.current?.click()}>
            JSON 가져오기
          </button>
          <input ref={importInput} type="file" accept=".json,application/json" hidden
            onChange={(e) => { importJson(e.target.files?.[0]); e.target.value = ""; }} />
          <button type="button" onClick={() => setShowJson((v) => !v)} className="ml-auto text-slate-500 hover:underline">
            {showJson ? "명세 JSON 닫기" : "명세 JSON"}
          </button>
        </div>
        {!current && saved.length > 0 && (
          <p className="-mt-2 px-1 text-[11px] text-slate-500">저장하지 않은 작업이에요. 작업 저장을 누르면 이 이름으로 저장돼요.</p>
        )}

        {showJson && (
          <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
            <textarea value={jsonText} onChange={(e) => setJsonText(e.target.value)} spellCheck={false}
              className="h-64 w-full rounded border border-slate-300 p-2 font-mono text-[11px]" />
            <button type="button" className="mt-1 text-sky-700 hover:underline" onClick={() => {
              try { setJob(withDefaults(JSON.parse(jsonText))); setError(null); } catch (e) { setError(`JSON 오류: ${(e as Error).message}`); }
            }}>JSON 적용</button>
          </div>
        )}

        {job.sheets.map((s, i) => (
          <SheetEditor key={i} sheet={s} schema={schema}
            onChange={(next) => setJob({ ...job, sheets: job.sheets.map((x, j) => (j === i ? next : x)) })}
            onRemove={() => setJob({ ...job, sheets: job.sheets.filter((_, j) => j !== i) })}
            onCopy={() => setJob({ ...job, sheets: [...job.sheets.slice(0, i + 1),
              { ...structuredClone(s), title: `${s.title} (복사)` }, ...job.sheets.slice(i + 1)] })} />
        ))}
        <button type="button" onClick={() => setJob({ ...job, sheets: [...job.sheets, emptySheet(schema)] })}
          className="w-full rounded-lg border border-dashed border-slate-300 py-2 text-xs text-slate-600 hover:bg-white">
          + 결과 시트 추가
        </button>
        <AliasList refreshKey={aliasVersion} />
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex items-center gap-2">
          <button type="button" disabled={!canRun || !!busy}
            onClick={() => preview()}
            className="rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
            {busy === "미리보기" ? "계산하는 중…" : "미리보기"}
          </button>
          <button type="button" disabled={!canRun || !!busy}
            onClick={download}
            className="rounded-md border border-sky-600 px-3 py-1.5 text-xs font-semibold text-sky-700 hover:bg-sky-50 disabled:opacity-50">
            {busy === "내보내기" ? "만드는 중…" : "엑셀 내려받기"}
          </button>
          {!canRun && <span className="text-xs text-slate-500">집계 시트에는 합산 열이 하나 이상 필요해요.</span>}
          {busy && !["미리보기", "내보내기"].includes(busy) && <span className="text-xs text-slate-500">{busy} 중…</span>}
        </div>
        {error && <p className="rounded-md bg-rose-50 p-2 text-xs text-rose-700">{error}</p>}
        <div className="min-h-0 flex-1 space-y-3 overflow-auto">
          {issues && (
            <MappingPanel issues={issues} onClose={() => setIssues(null)}
              onMapped={() => { setAliasVersion((v) => v + 1); preview(); }}
              onDismiss={(issue) => {
                const next = new Set(dismissed).add(issueKey(issue));
                setDismissed(next);
                preview(job, next);
              }} />
          )}
          {result ? (
            <>
              <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                전체 <StatusBadge status={result.check_status} />
                <span className="ml-3 text-slate-500">비교</span>
                <select className={box} value={baseRun}
                  onChange={(e) => { setBaseRun(e.target.value); act("비교", () => refreshRuns(job, e.target.value)); }}>
                  <option value="auto">직전 회차 (자동)</option>
                  <option value="none">비교 안 함</option>
                  {runs.filter((r) => r.batch_id !== batchId).map((r) => <option key={r.id} value={r.id}>{runText(r)}</option>)}
                </select>
                {comparison?.base
                  ? <span>· {runText(comparison.base)} 결과와 비교 중 (▲ 늘어남 · ▼ 줄어듦 · 신규)</span>
                  : baseRun !== "none" && <span className="text-slate-500">· 비교할 이전 회차가 없어요. 엑셀을 내려받으면 그 결과가 회차로 저장돼요.</span>}
              </div>
              {runs.length > 0 && (
                <details className="text-xs text-slate-600">
                  <summary className="cursor-pointer">&apos;{job.name}&apos; 실행 이력 {runs.length}회</summary>
                  <ul className="mt-1 space-y-0.5">
                    {runs.map((r) => (
                      <li key={r.id} className="flex items-center gap-2">
                        <span>{runText(r)}{r.batch_id === batchId && " (지금 자료)"}</span>
                        {r.check_status && <StatusBadge status={r.check_status} />}
                        <button type="button" className="text-slate-400 hover:text-rose-600"
                          onClick={() => window.confirm("이 회차 기록을 지울까요?")
                            && act("회차 삭제", async () => { await deleteRun(r.id); await refreshRuns(job); })}>지우기</button>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <ReportPanel batchId={batchId} job={job} compare={baseRun} resultKey={result} />
              {drill && <DrillPanel drill={drill} onClose={() => setDrill(null)} onOpenRow={onOpenRow} />}
              <ResultPreview result={result} comparison={comparison} onDrill={openDrill} onOpenRow={onOpenRow} />
            </>
          ) : !issues && <p className="text-xs text-slate-500">조건을 고르거나 저장한 작업을 불러온 뒤 미리보기를 누르세요.</p>}
        </div>
      </div>

      <ChatPanel batchId={batchId} job={job} onApply={(next) => applyJob(next, true)}
        canUndo={history.length > 0} onUndo={undo} />
    </div>
  );
}
