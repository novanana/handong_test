"use client";

import { useRef, useState } from "react";

import { IN_BROWSER, downloadBackup, restoreBackup } from "@/lib/api";

/** 백업: saved jobs, the alias dictionary, run history and report templates in one JSON file (never the uploads). */
export default function BackupPanel() {
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const run = async (fn: () => Promise<string>) => {
    setBusy(true);
    setMessage(null);
    try {
      setMessage({ ok: true, text: await fn() });
    } catch (e) {
      setMessage({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const restore = (file: File | undefined) => file && run(async () => {
    const n = await restoreBackup(file);
    return `복원했어요: 작업 ${n.jobs}개, 별칭 ${n.aliases}개, 실행 이력 ${n.runs}회, 보고서 양식 ${n.templates}개. 이름이 같은 작업은 백업의 것으로 바뀌었어요.`;
  });

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
      <p className="text-slate-600">
        저장한 작업, 열 별칭 사전, 실행 이력, 보고서 양식을 파일 하나로 백업해요. 올린 조사 자료는 들어가지 않아요.
        {IN_BROWSER && " 이 브라우저에만 저장돼 있으니, 브라우저 데이터를 지우기 전이나 다른 PC로 옮길 때 백업하세요."}
      </p>
      <div className="mt-2 flex gap-2">
        <button type="button" disabled={busy} onClick={() => run(async () => { await downloadBackup(); return "백업 파일을 내려받았어요."; })}
          className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50 disabled:opacity-50">백업 파일 내려받기</button>
        <button type="button" disabled={busy} onClick={() => input.current?.click()}
          className="rounded border border-slate-300 px-2 py-1 hover:bg-slate-50 disabled:opacity-50">백업에서 복원</button>
        <input ref={input} type="file" accept=".json,application/json" className="hidden"
          onChange={(e) => { restore(e.target.files?.[0]); e.target.value = ""; }} />
      </div>
      {message && <p className={`mt-2 rounded p-2 ${message.ok ? "bg-emerald-50 text-emerald-900" : "bg-rose-50 text-rose-700"}`}>{message.text}</p>}
    </section>
  );
}
