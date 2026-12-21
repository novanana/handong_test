"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import ConditionForm from "@/components/ConditionForm";
import { SavedJob, Schema, deleteJob, getSchema, listBatches, listJobs, saveJob, uploadFiles } from "@/lib/api";

type Picked = { file: File; path: string };

// Walk a dropped folder so files keep their relative path (e.g. "CCTV조사/....xlsx").
async function readEntry(entry: FileSystemEntry, prefix = ""): Promise<Picked[]> {
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) => (entry as FileSystemFileEntry).file(resolve, reject));
    return [{ file, path: prefix + file.name }];
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  const children: FileSystemEntry[] = [];
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
    if (!batch.length) break;
    children.push(...batch);
  }
  const nested = await Promise.all(children.map((c) => readEntry(c, `${prefix}${entry.name}/`)));
  return nested.flat();
}

export default function UploadPanel() {
  const router = useRouter();
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 집계 조건 to run on this upload; the ones marked auto_run start ticked, and the choice becomes the next default
  const [jobs, setJobs] = useState<SavedJob[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  // 조건 수정: the sheets and columns come from the newest upload, as there is none on this screen yet
  const [editing, setEditing] = useState<SavedJob | null>(null);
  const [schema, setSchema] = useState<{ value: Schema | null; note: string } | null>(null);
  const [condError, setCondError] = useState<string | null>(null);

  useEffect(() => {
    listJobs().then((list) => {
      setJobs(list);
      setChosen(new Set(list.filter((j) => j.spec.auto_run).map((j) => j.id)));
    }).catch(() => {});
  }, []);

  const startEdit = async (j: SavedJob) => {
    setCondError(null);
    if (!schema) {
      try {
        const newest = (await listBatches())[0];
        setSchema(newest
          ? { value: await getSchema(newest.id), note: `(시트·열 목록은 ${newest.created_at.replace("T", " ").slice(0, 16)}에 올린 자료 기준이에요)` }
          : { value: null, note: "" });
      } catch {
        setSchema({ value: null, note: "" });
      }
    }
    setEditing(j);
  };

  const removeJob = async (j: SavedJob) => {
    if (!window.confirm(`'${j.name}' 조건을 지울까요?\n내려받은 엑셀과 실행 이력은 남아요.`)) return;
    setCondError(null);
    try {
      await deleteJob(j.id);
      setJobs((list) => list.filter((x) => x.id !== j.id));
      setChosen((c) => { const next = new Set(c); next.delete(j.id); return next; });
      if (editing?.id === j.id) setEditing(null);
    } catch (e) {
      setCondError(e instanceof Error ? e.message : String(e));
    }
  };

  const toggleJob = (id: string) => setChosen((c) => {
    const next = new Set(c);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const add = (items: Picked[]) =>
    setPicked((prev) => {
      const seen = new Set(prev.map((p) => p.path));
      return [...prev, ...items.filter((i) => !seen.has(i.path))];
    });

  const fromInput = (list: FileList | null) =>
    add(Array.from(list ?? []).map((file) => ({ file, path: file.webkitRelativePath || file.name })));

  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const entries = Array.from(e.dataTransfer.items)
      .map((i) => i.webkitGetAsEntry())
      .filter((x): x is FileSystemEntry => !!x);
    add((await Promise.all(entries.map((en) => readEntry(en)))).flat());
  };

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const batch = await uploadFiles(picked);
      for (const j of jobs) {
        const on = chosen.has(j.id);
        if (!!j.spec.auto_run !== on) await saveJob(j.name, { ...j.spec, auto_run: on }).catch(() => {});
      }
      const ids = jobs.filter((j) => chosen.has(j.id)).map((j) => j.id);
      router.push(`/batch?id=${batch.id}&run=${ids.join(",")}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center justify-center gap-3 rounded-lg border-2 border-dashed px-6 py-12 text-center transition ${
          dragging ? "border-sky-500 bg-sky-50" : "border-slate-300 bg-slate-50"
        }`}
      >
        <p className="text-base font-medium text-slate-800">엑셀 파일이나 폴더를 여기에 끌어다 놓으세요</p>
        <p className="text-sm text-slate-500">xlsx · xlsm · xls · csv, 한 번에 30개 · 파일당 50MB까지. 잠금 파일(~$)은 자동으로 빠져요.</p>
        <div className="flex gap-2">
          <button type="button" onClick={() => fileInput.current?.click()}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-100">
            파일 선택
          </button>
          <button type="button" onClick={() => folderInput.current?.click()}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm hover:bg-slate-100">
            폴더 선택
          </button>
        </div>
        <input ref={fileInput} type="file" multiple accept=".xlsx,.xlsm,.xls,.csv" hidden
          onChange={(e) => fromInput(e.target.files)} />
        <input ref={folderInput} type="file" multiple hidden
          webkitdirectory="" onChange={(e) => fromInput(e.target.files)} />
      </div>

      {picked.length > 0 && (
        <div className="mt-5">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-700">선택한 파일 {picked.length}개</h2>
            <button type="button" onClick={() => setPicked([])} className="text-xs text-slate-500 hover:underline">
              모두 지우기
            </button>
          </div>
          <ul className="max-h-60 divide-y divide-slate-100 overflow-auto rounded-md border border-slate-200 text-sm">
            {picked.map((p) => (
              <li key={p.path} className="flex items-center justify-between px-3 py-1.5">
                <span className={p.file.name.startsWith("~$") ? "text-slate-400 line-through" : "text-slate-700"}>
                  {p.path}
                </span>
                <span className="text-xs text-slate-400">{(p.file.size / 1024).toFixed(0)} KB</span>
              </li>
            ))}
          </ul>
          <button type="button" onClick={submit} disabled={busy}
            className="mt-4 w-full rounded-md bg-sky-600 px-4 py-2 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-60">
            {busy ? "분석하는 중…" : "올리고 분석하기"}
          </button>
          {error && <p className="mt-2 text-sm text-rose-600">{error}</p>}
        </div>
      )}

      <div className="mt-4 rounded-md border border-slate-200 p-3">
        <h2 className="text-sm font-semibold text-slate-700">적용할 집계 조건</h2>
        {jobs.length ? (
          <>
            <ul className="mt-2 space-y-1 text-sm">
              {jobs.map((j) => (
                <li key={j.id} className="flex items-center gap-2">
                  <label className="flex items-center gap-2 text-slate-700">
                    <input type="checkbox" checked={chosen.has(j.id)} onChange={() => toggleJob(j.id)} />
                    {j.name}
                    <span className="text-xs text-slate-400">
                      {j.spec.sheets.map((s) => `${s.source.category} ${s.source.sheet}`).filter((v, i, a) => a.indexOf(v) === i).join(", ")}
                    </span>
                  </label>
                  <span className="flex-1" />
                  <button type="button" onClick={() => startEdit(j)} className="text-xs text-sky-700 hover:underline">수정</button>
                  <button type="button" onClick={() => removeJob(j)} className="text-xs text-rose-600 hover:underline">삭제</button>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-slate-500">
              고른 조건은 올리자마자 실행돼요. 이번에 고른 조합은 다음 업로드 때도 미리 선택돼 있어요.
            </p>
          </>
        ) : (
          <p className="mt-1 text-xs text-slate-500">저장한 조건이 없어요. 자료를 올린 뒤 [조건 집계] 탭에서 만들 수 있어요.</p>
        )}
        {condError && <p className="mt-2 text-xs text-rose-600">{condError}</p>}
        {editing && schema && (
          <div className="mt-3">
            <ConditionForm key={editing.id} schema={schema.value} schemaNote={schema.note} jobs={jobs} editing={editing}
              saveLabel="수정 저장" onClose={() => setEditing(null)}
              onSaved={async () => { setJobs(await listJobs()); setEditing(null); }} />
          </div>
        )}
      </div>
    </section>
  );
}
