"use client";

import { useState } from "react";

import { SheetEditor, emptySheet, withDefaults } from "@/components/JobBuilder";
import { Job, OutputSheet, SavedJob, Schema, renameJob, saveJob } from "@/lib/api";

const box = "rounded-md border border-slate-300 bg-white px-2 py-1 text-xs";
const PRESETS: { kind: OutputSheet["kind"]; text: string; hint: string }[] = [
  { kind: "totals", text: "합계 행만 모으기", hint: "파일마다 그 시트의 합계 행만 모아요 (예: summary 시트의 합계)" },
  { kind: "list", text: "조건에 맞는 행 목록", hint: "조건에 맞는 데이터 행을 그대로 나열해요" },
  { kind: "aggregate", text: "조건에 맞는 행 합산", hint: "조건에 맞는 행을 분구·묶음별로 더해요" },
];

/** Excel sheet names: at most 31 characters, none of []:*?/\ */
export const sheetTitle = (name: string) => name.replace(/[[\]:*?/\\]/g, " ").trim().slice(0, 31) || "결과";

/** Make or edit one 집계 조건 (a saved job with one result sheet). The sheets and columns offered come from `schema`
 * (an upload's); without one, or for a job with several result sheets, only the name can be changed here.
 * Give it a `key` per condition so it starts from that condition's values. */
export default function ConditionForm({ schema, schemaNote, jobs, editing, saveLabel, onSaved, onClose }: {
  schema: Schema | null;
  schemaNote?: string; // where the sheets and columns come from, when not from the upload on screen
  jobs: SavedJob[];
  editing: SavedJob | null; // null = a new condition
  saveLabel: string;
  onSaved: (saved: SavedJob, spec: Job, renamedFrom: string | null) => void | Promise<void>;
  onClose?: () => void;
}) {
  const nameOnly = !!editing && (editing.spec.sheets.length !== 1 || !schema);
  const [name, setName] = useState(editing?.name ?? "");
  const [draft, setDraft] = useState<OutputSheet | null>(
    editing && editing.spec.sheets.length === 1 ? withDefaults(editing.spec).sheets[0] : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const startDraft = (kind: OutputSheet["kind"]) => {
    if (!schema) return;
    const base = draft ?? { ...emptySheet(schema), title: sheetTitle(name) };
    setDraft({ ...base, kind });
  };

  const rename = (next: string) => {
    // the result sheet is named after the condition until the user names it otherwise
    if (draft && (draft.title === sheetTitle(name) || /^시트\d+$/.test(draft.title))) setDraft({ ...draft, title: sheetTitle(next) });
    setName(next);
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const clean = name.trim();
      if (!clean) throw new Error("조건 이름을 적어 주세요");
      const clash = jobs.find((j) => j.name === clean && j.id !== editing?.id);
      if (clash && editing) throw new Error(`'${clean}' 이름의 조건이 이미 있어요. 다른 이름을 적어 주세요`);
      let spec: Job;
      if (nameOnly && editing) {
        spec = { ...editing.spec, name: clean };
      } else {
        if (!draft) throw new Error("만들 방식을 먼저 고르세요");
        if (draft.kind === "aggregate" && !draft.measures.length) throw new Error("합산 방식에는 합산 열이 하나 이상 필요해요");
        if (clash && !window.confirm(`'${clean}' 작업이 이미 있어요. 이 조건으로 바꿀까요?`)) return;
        const title = /^시트\d+$/.test(draft.title) ? sheetTitle(clean) : draft.title;
        spec = { ...(editing?.spec ?? { auto_run: true }), name: clean, sheets: [{ ...draft, title }] };
      }
      const renamed = editing && editing.name !== clean ? editing.name : null;
      if (editing && renamed) await renameJob(editing.id, clean);
      const saved = await saveJob(clean, spec);
      await onSaved(saved, spec, renamed);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="space-y-3 rounded-lg border border-sky-200 bg-sky-50/40 p-3 text-xs text-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-900">{editing ? `'${editing.name}' 조건 수정` : "새 조건"}</span>
        <input className={`${box} w-64`} placeholder="조건 이름 (예: 조건A · summary 합계)" value={name}
          onChange={(e) => rename(e.target.value)} aria-label="조건 이름" />
        <span className="flex-1" />
        {onClose && <button type="button" className="text-slate-500 hover:underline" onClick={onClose}>{editing ? "취소" : "닫기"}</button>}
      </div>
      {nameOnly ? (
        <p className="text-slate-600">
          {editing && editing.spec.sheets.length !== 1
            ? "결과 시트가 여러 개인 조건이라 여기서는 이름만 바꿀 수 있어요. 내용은 자료를 올린 뒤 집계 화면에서 고쳐요."
            : "시트·열 목록을 보려면 자료를 한 번 올려야 해요. 지금은 이름만 바꿀 수 있어요."}
        </p>
      ) : (
        <>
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
          {draft && schema && (
            <>
              <p className="text-slate-600">
                원본(조사 종류·시트·표)을 고르세요.
                {draft.kind === "totals" ? " 합계 행이 있는 표만 결과가 나와요. 보여 줄 열을 고르지 않으면 모든 열이 들어가요."
                  : draft.kind === "list" ? " 조건을 추가하면 그 조건에 맞는 행만 나와요."
                    : " 조건과 묶음 기준, 합산 열을 고르세요."}
                {schemaNote && <span className="text-slate-500"> {schemaNote}</span>}
              </p>
              <SheetEditor sheet={draft} schema={schema} onChange={setDraft} />
            </>
          )}
        </>
      )}
      {error && <p className="rounded bg-rose-50 p-2 text-rose-700">{error}</p>}
      {(nameOnly || draft) && (
        <div className="flex items-center gap-2">
          <button type="button" disabled={busy} onClick={save}
            className="rounded-md bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
            {busy ? "저장하는 중…" : saveLabel}
          </button>
          <span className="text-slate-500">저장한 조건은 &apos;작업&apos;으로도 보여서 집계 화면에서 더 고칠 수 있어요.</span>
        </div>
      )}
    </section>
  );
}
