"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { uploadFiles } from "@/lib/api";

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
      router.push(`/batch?id=${batch.id}`);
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
    </section>
  );
}
