"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import {
  Job, ReportCheck, ReportTemplate, checkReport, deleteTemplate, downloadReport, downloadSampleTemplate, listTemplates,
  uploadTemplate,
} from "@/lib/api";

const box = "rounded border border-slate-300 bg-white px-1.5 py-1 text-xs";

/** 보고서: fill a Word template with this result's numbers. The 점검 list shows every mark of the template with the
 * value it will get, so a missing name is seen before the file is made (nothing is written by AI). */
export default function ReportPanel({ batchId, job, compare, resultKey }: {
  batchId: string;
  job: Job;
  compare: string; // the comparison chosen above: auto | none | a run id (for .증감 / .직전 marks)
  resultKey: unknown; // changes when the preview is recalculated
}) {
  const [templates, setTemplates] = useState<ReportTemplate[]>([]);
  const [templateId, setTemplateId] = useState<string>(""); // "" = the example template
  const [check, setCheck] = useState<ReportCheck | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [copied, setCopied] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const options = useMemo(() => ({ templateId: templateId || null, compare }), [templateId, compare]);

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

  useEffect(() => { listTemplates().then(setTemplates).catch(() => {}); }, []);
  useEffect(() => {
    let live = true;
    checkReport(batchId, job, options).then((c) => live && setCheck(c)).catch((e) => live && setError(e.message));
    return () => { live = false; };
    // the job is read when the result changes (resultKey), not on every edit of the form
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId, options, resultKey]);

  const upload = (file: File | undefined) => file && act("양식 올리기", async () => {
    const t = await uploadTemplate(file);
    setTemplates(await listTemplates());
    setTemplateId(t.id);
  });

  const remove = () => {
    const t = templates.find((x) => x.id === templateId);
    if (!t || !window.confirm(`'${t.name}' 양식을 지울까요?`)) return;
    act("양식 삭제", async () => {
      await deleteTemplate(t.id);
      setTemplates(await listTemplates());
      setTemplateId("");
    });
  };

  const make = () => {
    const missing = check?.missing ?? [];
    if (missing.length && !window.confirm(
      `값을 찾지 못한 자리 ${missing.length}개는 {{…}} 그대로 남아요.\n${missing.slice(0, 5).join("\n")}\n그래도 만들까요?`)) return;
    act("보고서", () => downloadReport(batchId, job, options));
  };

  const copy = async (name: string) => {
    await navigator.clipboard?.writeText(`{{${name}}}`).catch(() => {});
    setCopied(name);
    setTimeout(() => setCopied((c) => (c === name ? null : c)), 1200);
  };

  const names = (check?.values ?? []).filter((v) => !/\.(증감|직전)$/.test(v.name)); // the variants are described in words
  const shown = names.filter((v) => !filter || v.name.includes(filter.trim()));
  const missingCount = check?.missing.length ?? 0;

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-900">Word 보고서</span>
        <select className={box} value={templateId} onChange={(e) => setTemplateId(e.target.value)} aria-label="보고서 양식">
          <option value="">예시 양식 (시트마다 합계 문장 + 표)</option>
          {templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        <button type="button" className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50"
          onClick={() => fileInput.current?.click()} disabled={!!busy}>양식 올리기 (.docx)</button>
        {templateId && <button type="button" className="text-slate-400 hover:text-rose-600" onClick={remove}>양식 지우기</button>}
        <input ref={fileInput} type="file" accept=".docx" className="hidden"
          onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
        <span className="flex-1" />
        <button type="button" disabled={!!busy} onClick={make}
          className="rounded-md bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
          {busy === "보고서" ? "만드는 중…" : "Word 보고서 내려받기"}
        </button>
      </div>

      {error && <p className="mt-2 rounded bg-rose-50 p-2 text-rose-700">{error}</p>}
      {busy && busy !== "보고서" && <p className="mt-1 text-slate-500">{busy} 중…</p>}

      {check && (
        <div className="mt-2 space-y-2">
          <p className={missingCount ? "text-amber-800" : "text-slate-600"}>
            {missingCount
              ? `양식의 자리 ${check.marks.length}개 중 ${missingCount}개는 값을 찾지 못했어요. 이름을 아래 목록과 맞춰 주세요.`
              : `양식의 자리 ${check.marks.length}개 모두 값을 찾았어요.`}
            {check.base ? ` 증감은 ${check.base.ran_at.slice(0, 10)} 회차와 비교한 값이에요.` : " 비교할 회차가 없어 증감·직전 자리는 '-'로 채워요."}
          </p>
          <details open={missingCount > 0}>
            <summary className="cursor-pointer text-slate-600">양식 점검 (자리마다 들어갈 값)</summary>
            <ul className="mt-1 max-h-48 space-y-0.5 overflow-auto rounded bg-slate-50 p-2 font-mono text-[11px]">
              {check.marks.map((m) => (
                <li key={m.name} className={m.found ? "text-slate-700" : "text-rose-700"}>
                  {m.found ? "✓" : "✕"} {`{{${m.name}}}`}
                  <span className="text-slate-500">
                    {" → "}{m.kind === "table" ? (m.found ? "표" : "그런 결과 시트가 없어요") : (m.found ? m.value || "(빈 값)" : "이런 이름이 없어요")}
                  </span>
                </li>
              ))}
            </ul>
          </details>
          <details>
            <summary className="cursor-pointer text-slate-600">양식에 쓸 수 있는 이름 ({names.length}개 · 누르면 복사)</summary>
            <div className="mt-1 space-y-1 rounded bg-slate-50 p-2">
              <p className="text-slate-500">
                Word 양식 아무 곳에 <code>{"{{이름}}"}</code>을 쓰면 그 값이 들어가요. 표는 한 줄에 <code>{"{{표:시트이름}}"}</code>만 쓰세요
                ({check.tables.map((t) => `표:${t}`).join(", ")}). 이름 뒤에 <code>.증감</code>·<code>.직전</code>을 붙이면 직전 회차 대비 값이에요.
              </p>
              <div className="flex gap-2">
                <input className={`${box} w-64`} placeholder="이름 찾기 (예: 합계, 사창)" value={filter}
                  onChange={(e) => setFilter(e.target.value)} />
                <button type="button" className="rounded border border-slate-300 bg-white px-2 py-1 hover:bg-slate-100"
                  onClick={() => act("예시 양식", () => downloadSampleTemplate(batchId, job))}>예시 양식 내려받기</button>
              </div>
              <ul className="max-h-48 overflow-auto font-mono text-[11px]">
                {shown.slice(0, 300).map((v) => (
                  <li key={v.name}>
                    <button type="button" className="text-left hover:text-sky-700" onClick={() => copy(v.name)}>
                      {`{{${v.name}}}`} <span className="text-slate-500">= {v.value || "(빈 값)"}</span>
                      {copied === v.name && <span className="ml-1 text-emerald-700">복사됨</span>}
                    </button>
                  </li>
                ))}
              </ul>
              {shown.length > 300 && <p className="text-slate-500">처음 300개만 보여요. 찾기로 좁혀 보세요.</p>}
            </div>
          </details>
          <p className="text-slate-500">PDF가 필요하면 내려받은 Word 파일을 Word에서 [다른 이름으로 저장 → PDF]로 저장하세요.</p>
        </div>
      )}
    </section>
  );
}
