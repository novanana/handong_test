"use client";

import { useCallback, useEffect, useState } from "react";

import ConditionForm from "@/components/ConditionForm";
import ResultPreview, { StatusBadge } from "@/components/ResultPreview";
import {
  Job, JobResult, SavedJob, Schema, deleteJob, downloadReport, exportJob, getSchema, listJobs, runJob,
} from "@/lib/api";

type OpenRow = (fileId: string, sheetIndex: number, row: number) => void;
type Outcome = { result: JobResult | null; error: string | null };

const withoutKey = <T,>(o: Record<string, T>, key: string) =>
  Object.fromEntries(Object.entries(o).filter(([k]) => k !== key)) as Record<string, T>;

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

  const closeForm = () => {
    setCreating(false);
    setEditing(null);
  };

  const startEdit = (j: SavedJob) => {
    if (j.spec.sheets.length !== 1) {
      // a condition with several result sheets is edited in the 집계 screen, which shows them all
      onOpenJob(j.spec);
      return;
    }
    setEditing(j);
    setCreating(true);
    setError(null);
  };

  const onSaved = async (saved: SavedJob, spec: Job, renamedFrom: string | null) => {
    setJobs(await listJobs());
    setActive((a) => (a.includes(saved.id) ? a : [...a, saved.id]));
    if (renamedFrom) setOutcomes((o) => withoutKey(o, renamedFrom));
    closeForm();
    await runAll([{ ...saved, spec }]);
  };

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
        <ConditionForm key={editing?.id ?? "new"} schema={schema} jobs={jobs} editing={editing}
          saveLabel={editing ? "수정 저장하고 실행" : "조건 저장하고 실행"} onSaved={onSaved}
          onClose={auto.length > 0 || editing ? closeForm : undefined} />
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
