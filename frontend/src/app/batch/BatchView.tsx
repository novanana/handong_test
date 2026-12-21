"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import AutoRunPanel from "@/components/AutoRunPanel";
import JobBuilder from "@/components/JobBuilder";
import SheetView, { Legend } from "@/components/SheetView";
import { Batch, FileItem, Job, SheetDetail, getBatch, getSheet, listJobs, patchFile } from "@/lib/api";

function DistrictEditor({ file, onSaved }: { file: FileItem; onSaved: (f: FileItem) => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(file.district ?? "");
  if (!editing)
    return (
      <button type="button" onClick={() => setEditing(true)} title={`출처: ${file.district_source ?? "-"} (눌러서 수정)`}
        className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] font-medium text-emerald-800 hover:bg-emerald-100">
        {file.district ?? "분구 없음"}
      </button>
    );
  return (
    <form className="flex gap-1" onSubmit={async (e) => {
      e.preventDefault();
      onSaved(await patchFile(file.id, { district: value.trim() }));
      setEditing(false);
    }}>
      <input autoFocus value={value} onChange={(e) => setValue(e.target.value)}
        className="w-20 rounded border border-slate-300 px-1 text-[11px]" />
      <button className="text-[11px] text-sky-700">저장</button>
    </form>
  );
}

export default function BatchView({ id, runIds }: { id: string; runIds: string[] | null }) {
  const [batch, setBatch] = useState<Batch | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fileId, setFileId] = useState<string | null>(null);
  const [sheetIndex, setSheetIndex] = useState(0);
  const [sheet, setSheet] = useState<SheetDetail | null>(null);
  const [loadingSheet, setLoadingSheet] = useState(false);
  const [view, setView] = useState<"auto" | "sheets" | "aggregate">("sheets");
  const [backTo, setBackTo] = useState<"auto" | "aggregate">("aggregate"); // where 근거 추적 returns to
  const [requested, setRequested] = useState<{ job: Job; nonce: number } | null>(null); // 자동 집계 → 집계 화면
  // 근거 추적: a source row opened from the 집계 screen, highlighted in the sheet view
  const [target, setTarget] = useState<{ fileId: string; sheetIndex: number; row: number } | null>(null);

  useEffect(() => {
    getBatch(id)
      .then((b) => {
        setBatch(b);
        const first = b.files.find((f) => f.status === "parsed");
        if (first) setFileId(first.id);
      })
      .catch((e) => setError(e.message));
    // with 자동 집계 conditions saved, their results are what the upload is for: open them first
    if (runIds) {
      if (runIds.length) setView("auto");
    } else {
      listJobs().then((jobs) => { if (jobs.some((j) => j.spec.auto_run)) setView("auto"); }).catch(() => {});
    }
    // runIds comes from the address and only matters when the page opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const file = batch?.files.find((f) => f.id === fileId) ?? null;

  const openFile = useCallback((f: FileItem) => {
    setFileId(f.id);
    // jump to the sheet with a total row if there is one: that is usually the sheet people want
    const preferred = f.sheets.find((s) => s.total_row_count > 0 && s.state === "visible") ?? f.sheets[0];
    setSheetIndex(preferred?.index ?? 0);
    setTarget(null);
  }, []);

  useEffect(() => {
    if (file && !file.sheets.some((s) => s.index === sheetIndex)) setSheetIndex(0);
  }, [file, sheetIndex]);

  useEffect(() => {
    if (!fileId) return;
    setLoadingSheet(true);
    const wanted = target && target.fileId === fileId && target.sheetIndex === sheetIndex ? target.row : 0;
    getSheet(fileId, sheetIndex, Math.max(300, wanted + 30))
      .then(setSheet)
      .catch((e) => setError(e.message))
      .finally(() => setLoadingSheet(false));
  }, [fileId, sheetIndex, target]);

  const openSource = useCallback((fid: string, index: number, row: number) => {
    setTarget({ fileId: fid, sheetIndex: index, row });
    setFileId(fid);
    setSheetIndex(index);
    setView("sheets");
  }, []);

  const groups = useMemo(() => {
    const parsed = (batch?.files ?? []).filter((f) => f.status === "parsed");
    const map = new Map<string, FileItem[]>();
    for (const f of parsed) map.set(f.category ?? "기타", [...(map.get(f.category ?? "기타") ?? []), f]);
    return [...map.entries()];
  }, [batch]);
  const others = (batch?.files ?? []).filter((f) => f.status !== "parsed");

  const replaceFile = (updated: FileItem) =>
    setBatch((b) => (b ? { ...b, files: b.files.map((f) => (f.id === updated.id ? updated : f)) } : b));

  if (error) return <main className="p-6 text-sm text-rose-600">{error}</main>;
  if (!batch) return <main className="p-6 text-sm text-slate-500">불러오는 중…</main>;

  return (
    <main className="flex h-screen flex-col gap-3 p-4">
      <header className="flex items-center justify-between">
        <div>
          <Link href="/" className="text-xs text-sky-700 hover:underline">← 처음으로</Link>
          <h1 className="text-lg font-bold text-slate-900">
            올린 자료 · {batch.created_at.replace("T", " ")}
          </h1>
        </div>
        <div className="flex items-center gap-4">
          <div className="flex rounded-md border border-slate-300 bg-white p-0.5 text-xs">
            {([["auto", "조건 집계"], ["sheets", "시트 보기"], ["aggregate", "집계"]] as const).map(([key, label]) => (
              <button key={key} type="button" onClick={() => setView(key)}
                className={`rounded px-3 py-1 ${view === key ? "bg-sky-600 text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                {label}
              </button>
            ))}
          </div>
          {view === "sheets" && <Legend />}
        </div>
      </header>

      {/* kept mounted while the sheet view is open, so a source row can be checked without losing the result */}
      <div className={view === "aggregate" ? "flex min-h-0 flex-1" : "hidden"}>
        <JobBuilder batchId={batch.id} onOpenRow={(f, i, r) => { setBackTo("aggregate"); openSource(f, i, r); }}
          requested={requested} />
      </div>
      <div className={view === "auto" ? "flex min-h-0 flex-1" : "hidden"}>
        <AutoRunPanel batchId={batch.id} selected={runIds}
          onOpenJob={(job) => { setRequested({ job, nonce: Date.now() }); setView("aggregate"); }}
          onOpenRow={(f, i, r) => { setBackTo("auto"); openSource(f, i, r); }} />
      </div>

      <div className={`min-h-0 flex-1 gap-4 ${view === "sheets" ? "flex" : "hidden"}`}>
        <nav className="w-72 shrink-0 space-y-4 overflow-auto">
          {groups.map(([category, files]) => (
            <section key={category}>
              <h2 className="mb-1 text-xs font-semibold text-slate-500">{category} · {files.length}개</h2>
              <ul className="space-y-1">
                {files.map((f) => (
                  <li key={f.id}>
                    <div onClick={() => openFile(f)} role="button"
                      className={`cursor-pointer rounded-md border px-2 py-1.5 text-xs ${
                        f.id === fileId ? "border-sky-400 bg-sky-50" : "border-slate-200 bg-white hover:bg-slate-50"
                      }`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-slate-800" title={f.rel_path}>{f.name}</span>
                        <DistrictEditor file={f} onSaved={replaceFile} />
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">시트 {f.sheet_count}개</div>
                      {f.warning && <div className="mt-0.5 text-[11px] text-amber-700">{f.warning}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {others.length > 0 && (
            <section>
              <h2 className="mb-1 text-xs font-semibold text-slate-500">제외된 파일 · {others.length}개</h2>
              <ul className="space-y-1">
                {others.map((f) => (
                  <li key={f.id} className="rounded-md border border-dashed border-slate-300 px-2 py-1.5 text-xs text-slate-500">
                    <div className="truncate" title={f.rel_path}>{f.name}</div>
                    <div className={f.status === "error" ? "text-rose-600" : ""}>{f.status_reason}</div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </nav>

        <section className="flex min-w-0 flex-1 flex-col gap-2">
          {file && (
            <div className="flex gap-1 overflow-x-auto border-b border-slate-200 pb-1">
              {file.sheets.map((s) => (
                <button key={s.index} type="button" onClick={() => setSheetIndex(s.index)}
                  className={`whitespace-nowrap rounded-t-md px-3 py-1 text-xs ${
                    s.index === sheetIndex ? "bg-sky-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  } ${s.state !== "visible" ? "italic opacity-70" : ""}`}
                  title={`${s.max_row}행 · 표 ${s.table_count}개${s.state !== "visible" ? " · 숨김 시트" : ""}`}>
                  {s.name}
                  {s.total_row_count > 0 && <span className="ml-1 text-[10px] opacity-80">합계</span>}
                  {s.error_count > 0 && <span className="ml-1 text-[10px] text-rose-300">오류</span>}
                </button>
              ))}
            </div>
          )}
          {target && target.fileId === fileId && target.sheetIndex === sheetIndex && (
            <p className="flex items-center gap-3 rounded-md bg-sky-50 px-2 py-1 text-xs text-sky-900">
              집계에 들어간 원본 행: {target.row}행
              <button type="button" className="font-semibold text-sky-700 hover:underline" onClick={() => setView(backTo)}>
                ← {backTo === "auto" ? "조건 집계" : "집계"}로 돌아가기
              </button>
            </p>
          )}
          {loadingSheet && <p className="text-xs text-slate-500">시트를 불러오는 중…</p>}
          {sheet && !loadingSheet && (
            <SheetView sheet={sheet}
              highlightRow={target && target.fileId === fileId && target.sheetIndex === sheetIndex ? target.row : undefined} />
          )}
        </section>
      </div>
    </main>
  );
}
