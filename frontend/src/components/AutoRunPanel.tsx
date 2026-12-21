"use client";

import { useCallback, useEffect, useState } from "react";

import { SheetEditor, emptySheet, withDefaults } from "@/components/JobBuilder";
import ResultPreview, { StatusBadge } from "@/components/ResultPreview";
import {
  Job, JobResult, OutputSheet, SavedJob, Schema, deleteJob, downloadReport, exportJob, getSchema, listJobs, renameJob,
  runJob, saveJob,
} from "@/lib/api";

type OpenRow = (fileId: string, sheetIndex: number, row: number) => void;
type Outcome = { result: JobResult | null; error: string | null };

const box = "rounded-md border border-slate-300 bg-white px-2 py-1 text-xs";
const PRESETS: { kind: OutputSheet["kind"]; text: string; hint: string }[] = [
  { kind: "totals", text: "합계 행만 모으기", hint: "파일마다 그 시트의 합계 행만 모아요 (예: summary 시트의 합계)" },
  { kind: "list", text: "조건에 맞는 행 목록", hint: "조건에 맞는 데이터 행을 그대로 나열해요" },
  { kind: "aggregate", text: "조건에 맞는 행 합산", hint: "조건에 맞는 행을 분구·묶음별로 더해요" },
];

const withoutKey = <T,>(o: Record<string, T>, key: string) =>
  Object.fromEntries(Object.entries(o).filter(([k]) => k !== key)) as Record<string, T>;

/** Excel sheet names: at most 31 characters, none of []:*?/\ */
const sheetTitle = (name: string) => name.replace(/[[\]:*?/\\]/g, " ").trim().slice(0, 31) || "결과";

/** 조건 집계: the 집계 조건 chosen on upload (or, for a batch opened later, those marked auto_run) are run on this upload
 * as soon as the page opens; others can be added for this upload, and new ones are made here from one condition (which
 * sheet, which rows, how). They are ordinary saved jobs, so the 집계 screen edits them. */
export default function AutoRunPanel({ batchId, selected, onOpenJob, onOpenRow }: {
  batchId: string;
  selected: string[] | null; // job ids chosen on upload; null = the ones marked auto_run
  onOpenJob: (job: Job) => void;
  onOpenRow?: OpenRow;
}) {
  const [schema, setSchema] = useState<Schema | null>(null);
  const [jobs, setJobs] = useState<SavedJob[] | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({});
  const [active, setActive] = useState<string[]>([]); // job ids run on this upload, in the order shown
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<SavedJob | null>(null); // the condition open in the form, null = a new one
  const [name, setName] = useState("");
  const [draft, setDraft] = useState<OutputSheet | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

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

  const runAll = useCallback(async (list: SavedJob[]) => {
    for (const j of list) {
      setOutcomes((o) => ({ ...o, [j.name]: { result: null, error: null } }));
      try {
        const result = await runJob(batchId, j.spec);
        setOutcomes((o) => ({ ...o, [j.name]: { result, error: null } }));
      } catch (e) {
        setOutcomes((o) => ({ ...o, [j.name]: { result: null, error: e instanceof Error ? e.message : String(e) } }));
      }
    }
  }, [batchId]);

  useEffect(() => {
    getSchema(batchId).then(setSchema).catch((e) => setError(e.message));
    listJobs().then((list) => {
      setJobs(list);
      const chosen = selected ? list.filter((j) => selected.includes(j.id)) : list.filter((j) => j.spec.auto_run);
      setActive(chosen.map((j) => j.id));
      if (!list.length) setCreating(true);
      runAll(chosen);
    }).catch((e) => setError(e.message));
    // selected is read once, when the page opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId, runAll]);

  // keep the choice in the address, so a reload runs the same conditions
  useEffect(() => {
    if (!jobs) return;
    const url = new URL(window.location.href);
    url.searchParams.set("run", active.join(","));
    window.history.replaceState(window.history.state, "", url.toString());
  }, [active, jobs]);

  const addToUpload = (j: SavedJob) => {
    setActive((a) => (a.includes(j.id) ? a : [...a, j.id]));
    if (!outcomes[j.name]?.result) runAll([j]);
  };

  const startDraft = (kind: OutputSheet["kind"]) => {
    if (!schema) return;
    const base = draft ?? { ...emptySheet(schema), title: sheetTitle(name) };
    setDraft({ ...base, kind });
  };

  const closeForm = () => {
    setCreating(false);
    setEditing(null);
    setDraft(null);
    setName("");
  };

  const startEdit = (j: SavedJob) => {
    if (j.spec.sheets.length !== 1) {
      // a condition with several result sheets is edited in the 집계 screen, which shows them all
      onOpenJob(j.spec);
      return;
    }
    setEditing(j);
    setCreating(true);
    setName(j.name);
    setDraft(withDefaults(j.spec).sheets[0]);
    setError(null);
  };

  const saveDraft = () => act("조건 저장", async () => {
    if (!draft) throw new Error("만들 방식을 먼저 고르세요");
    const clean = name.trim();
    if (!clean) throw new Error("조건 이름을 적어 주세요");
    if (draft.kind === "aggregate" && !draft.measures.length) throw new Error("합산 방식에는 합산 열이 하나 이상 필요해요");
    const clash = jobs?.find((j) => j.name === clean && j.id !== editing?.id);
    if (clash && editing) throw new Error(`'${clean}' 이름의 조건이 이미 있어요. 다른 이름을 적어 주세요`);
    if (clash && !window.confirm(`'${clean}' 작업이 이미 있어요. 이 조건으로 바꿀까요?`)) return;
    const title = /^시트\d+$/.test(draft.title) ? sheetTitle(clean) : draft.title;
    if (editing && editing.name !== clean) await renameJob(editing.id, clean);
    const spec: Job = { ...(editing?.spec ?? { auto_run: true }), name: clean, sheets: [{ ...draft, title }] };
    const saved = await saveJob(clean, spec);
    const list = await listJobs();
    setJobs(list);
    setActive((a) => (a.includes(saved.id) ? a : [...a, saved.id]));
    if (editing && editing.name !== clean) {
      setOutcomes((o) => withoutKey(o, editing.name));
    }
    closeForm();
    setOutcomes((o) => ({ ...o, [clean]: { result: null, error: null } }));
    try {
      const result = await runJob(batchId, spec);
      setOutcomes((o) => ({ ...o, [clean]: { result, error: null } }));
    } catch (e) {
      setOutcomes((o) => ({ ...o, [clean]: { result: null, error: e instanceof Error ? e.message : String(e) } }));
    }
  });

  const remove = (j: SavedJob) => {
    if (!window.confirm(`'${j.name}' 조건을 지울까요?\n지우면 다음 업로드 목록에서도 빠져요. 내려받은 엑셀과 실행 이력은 남아요.`)) return;
    act("조건 삭제", async () => {
      await deleteJob(j.id);
      setJobs(await listJobs());
      setActive((a) => a.filter((x) => x !== j.id));
      setOutcomes((o) => withoutKey(o, j.name));
      if (editing?.id === j.id) closeForm();
    });
  };

  if (!jobs || !schema) return <p className="p-2 text-xs text-slate-500">{error ?? "저장한 조건을 불러오는 중…"}</p>;
  const auto = active.map((id) => jobs.find((j) => j.id === id)).filter((j): j is SavedJob => !!j);
  const others = jobs.filter((j) => !active.includes(j.id));

  return (
    <div className="min-h-0 flex-1 space-y-3 overflow-auto text-xs text-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-slate-600">
          {auto.length
            ? "업로드할 때 고른 집계 조건을 이 자료에 실행한 결과예요."
            : "이 자료에 실행한 집계 조건이 없어요. 아래에서 저장한 조건을 실행하거나 새로 만드세요."}
        </p>
        <span className="flex-1" />
        {!creating && (
          <button type="button" onClick={() => setCreating(true)}
            className="rounded-md bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700">+ 새 조건 만들기</button>
        )}
      </div>
      {error && <p className="rounded-md bg-rose-50 p-2 text-rose-700">{error}</p>}

      {creating && (
        <section className="space-y-3 rounded-lg border border-sky-200 bg-sky-50/40 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-slate-900">{editing ? `'${editing.name}' 조건 수정` : "새 조건"}</span>
            <input className={`${box} w-64`} placeholder="조건 이름 (예: 조건A · summary 합계)" value={name}
              onChange={(e) => {
                // the result sheet is named after the condition until the user names it otherwise
                if (draft && (draft.title === sheetTitle(name) || /^시트\d+$/.test(draft.title))) {
                  setDraft({ ...draft, title: sheetTitle(e.target.value) });
                }
                setName(e.target.value);
              }} aria-label="조건 이름" />
            <span className="flex-1" />
            {(auto.length > 0 || editing) && <button type="button" className="text-slate-500 hover:underline"
              onClick={closeForm}>{editing ? "취소" : "닫기"}</button>}
          </div>
          <div>
            <p className="mb-1 text-slate-600">무엇을 집계할까요?</p>
            <div className="flex flex-wrap gap-2">
              {PRESETS.map((p) => (
                <button key={p.kind} type="button" onClick={() => startDraft(p.kind)} title={p.hint}
                  className={`rounded-md border px-3 py-1.5 text-left ${draft?.kind === p.kind
                    ? "border-sky-500 bg-white text-sky-800 ring-1 ring-sky-500" : "border-slate-300 bg-white hover:bg-slate-50"}`}>
                  <span className="block font-semibold">{p.text}</span>
                  <span className="block text-[11px] text-slate-500">{p.hint}</span>
                </button>
              ))}
            </div>
          </div>
          {draft && (
            <>
              <p className="text-slate-600">
                원본(조사 종류·시트·표)을 고르세요.
                {draft.kind === "totals" ? " 합계 행이 있는 표만 결과가 나와요. 보여 줄 열을 고르지 않으면 모든 열이 들어가요."
                  : draft.kind === "list" ? " 조건을 추가하면 그 조건에 맞는 행만 나와요."
                    : " 조건과 묶음 기준, 합산 열을 고르세요."}
              </p>
              <SheetEditor sheet={draft} schema={schema} onChange={setDraft} />
              <div className="flex items-center gap-2">
                <button type="button" disabled={!!busy} onClick={saveDraft}
                  className="rounded-md bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
                  {busy === "조건 저장" ? "저장하는 중…" : editing ? "수정 저장하고 실행" : "조건 저장하고 실행"}
                </button>
                <span className="text-slate-500">저장한 조건은 &apos;작업&apos;으로도 보여서 집계 화면에서 더 고칠 수 있어요.</span>
              </div>
            </>
          )}
        </section>
      )}

      {auto.map((j) => {
        const out = outcomes[j.name];
        return (
          <section key={j.id} className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-900">{j.name}</span>
              {out?.result && <StatusBadge status={out.result.check_status} />}
              {!out || (!out.result && !out.error) ? <span className="text-slate-500">계산하는 중…</span> : null}
              <span className="flex-1" />
              <button type="button" disabled={!out?.result || !!busy}
                onClick={() => act("엑셀", () => exportJob(batchId, j.spec))}
                className="rounded border border-sky-600 px-2 py-1 font-semibold text-sky-700 hover:bg-sky-50 disabled:opacity-50">엑셀 내려받기</button>
              <button type="button" disabled={!out?.result || !!busy}
                onClick={() => act("보고서", () => downloadReport(batchId, j.spec, { templateId: null, compare: "auto" }))}
                className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50 disabled:opacity-50">Word 보고서</button>
              <button type="button" onClick={() => startEdit(j)} className="text-sky-700 hover:underline"
                title={j.spec.sheets.length > 1 ? "결과 시트가 여러 개라 집계 화면에서 고쳐요" : undefined}>수정</button>
              <button type="button" onClick={() => onOpenJob(j.spec)} className="text-sky-700 hover:underline">집계 화면에서 열기</button>
              <button type="button" onClick={() => setActive((a) => a.filter((x) => x !== j.id))}
                className="text-slate-400 hover:text-slate-700" title="이 자료의 결과에서만 빠지고, 조건은 그대로 남아요">이 자료에서 빼기</button>
              <button type="button" onClick={() => remove(j)} className="text-rose-600 hover:underline">삭제</button>
            </div>
            {out?.error && (
              <p className="rounded bg-rose-50 p-2 text-rose-700">
                {out.error} · 열 이름이 바뀌었으면 [집계 화면에서 열기]에서 열 매핑을 해 주세요.
              </p>
            )}
            {out?.result && <ResultPreview result={out.result} onOpenRow={onOpenRow} />}
          </section>
        );
      })}

      {others.length > 0 && (
        <details className="rounded-lg border border-slate-200 bg-white p-3" open={!auto.length}>
          <summary className="cursor-pointer text-slate-600">이 자료에 실행하지 않은 저장한 조건 {others.length}개</summary>
          <ul className="mt-2 space-y-1">
            {others.map((j) => (
              <li key={j.id} className="flex items-center gap-2">
                <span>{j.name}</span>
                <span className="text-slate-400">시트 {j.spec.sheets.length}개</span>
                <button type="button" disabled={!!busy} onClick={() => addToUpload(j)}
                  className="text-sky-700 hover:underline">이 자료에 실행</button>
                <button type="button" onClick={() => startEdit(j)} className="text-sky-700 hover:underline">수정</button>
                <button type="button" onClick={() => remove(j)} className="text-rose-600 hover:underline">삭제</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
