"use client";

import { useEffect, useRef, useState } from "react";
import { AssistantStatus, ChatEntry, ChatEvent, Job, assistantStatus, createChat, getChat, sendChatMessage } from "@/lib/api";

const EXAMPLES = [
  "CCTV는 summary 시트에서 종합판정이 부분굴착, 부분굴착(+부분비굴착)인 것만 관경별로 정비공법 수량을 합쳐줘",
  "맨홀 총계는 굴착보수·부분보수 개소만 남겨줘",
  "사창 250mm 부분굴착 숫자는 어디서 왔어?",
];

const storageKey = (batchId: string) => `chat:${batchId}`;
function readStored(batchId: string): string | null {
  try {
    return localStorage.getItem(storageKey(batchId));
  } catch {
    return null;
  }
}
function writeStored(batchId: string, chatId: string | null) {
  try {
    if (chatId) localStorage.setItem(storageKey(batchId), chatId);
    else localStorage.removeItem(storageKey(batchId));
  } catch {
    /* private window: the chat just won't survive a reload */
  }
}

type Assistant = Extract<ChatEntry, { role: "assistant" }>;

export default function ChatPanel({ batchId, job, onApply, canUndo, onUndo }: {
  batchId: string; job: Job; onApply: (job: Job) => void; canUndo: boolean; onUndo: () => void;
}) {
  const [chatId, setChatId] = useState<string | null>(null);
  const [entries, setEntries] = useState<ChatEntry[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<AssistantStatus | null>(null);
  const [handled, setHandled] = useState<Record<number, "applied" | "ignored">>({});
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    assistantStatus().then(setStatus).catch(() => setStatus({ enabled: false, available: false, model: "", message: null }));
    const stored = readStored(batchId);
    if (stored) {
      getChat(stored)
        .then((c) => { setChatId(c.id); setEntries(c.transcript); })
        .catch(() => writeStored(batchId, null));
    }
  }, [batchId]);

  useEffect(() => bottom.current?.scrollIntoView({ block: "end" }), [entries]);

  const updateLast = (fn: (a: Assistant) => Assistant) =>
    setEntries((list) => {
      const last = list[list.length - 1];
      if (!last || last.role !== "assistant") return list;
      return [...list.slice(0, -1), fn(last)];
    });

  const onEvent = (e: ChatEvent) => {
    if (e.type === "text") updateLast((a) => ({ ...a, text: a.text + e.text }));
    else if (e.type === "tool") updateLast((a) => ({ ...a, tools: [...a.tools, { label: e.label, ok: null, detail: "" }] }));
    else if (e.type === "tool_done")
      updateLast((a) => ({ ...a, tools: a.tools.map((t, i) => (i === a.tools.length - 1 ? { ...t, ok: e.ok, detail: e.detail } : t)) }));
    else if (e.type === "proposal") updateLast((a) => ({ ...a, proposal: { job: e.job, summary: e.summary } }));
    else if (e.type === "error") updateLast((a) => ({ ...a, error: e.message }));
  };

  const send = async (text: string) => {
    if (!text.trim() || busy) return;
    setBusy(true);
    setInput("");
    setEntries((list) => [...list, { role: "user", text }, { role: "assistant", text: "", tools: [], proposal: null, error: null }]);
    try {
      let id = chatId;
      if (!id) {
        id = (await createChat(batchId)).id;
        setChatId(id);
        writeStored(batchId, id);
      }
      await sendChatMessage(id, text, job, onEvent);
    } catch (err) {
      updateLast((a) => ({ ...a, error: err instanceof Error ? err.message : String(err) }));
    } finally {
      setBusy(false);
    }
  };

  const reset = () => {
    writeStored(batchId, null);
    setChatId(null);
    setEntries([]);
    setHandled({});
  };

  // the AI chat is an optional feature that is off unless the backend runs with REPORT_ENABLE_CHAT=1
  if (!status?.enabled) return null;

  return (
    <aside className="flex w-[22rem] shrink-0 flex-col rounded-lg border border-slate-200 bg-white text-xs">
      <header className="flex items-center justify-between border-b border-slate-200 px-3 py-2">
        <div>
          <h3 className="font-semibold text-slate-800">정리 지시 채팅</h3>
          <p className="text-[11px] text-slate-500">
            {status?.available ? `AI가 조건을 명세로 바꿔 제안해요 · ${status.model}` : status?.message ?? "확인하는 중…"}
          </p>
        </div>
        <div className="flex gap-2">
          {canUndo && <button type="button" onClick={onUndo} className="text-sky-700 hover:underline">되돌리기</button>}
          {entries.length > 0 && <button type="button" onClick={reset} className="text-slate-500 hover:underline">새 대화</button>}
        </div>
      </header>

      <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
        {entries.length === 0 && (
          <div className="space-y-2 text-slate-500">
            <p>어떻게 정리할지 말로 지시하세요. 예:</p>
            {EXAMPLES.map((ex) => (
              <button key={ex} type="button" onClick={() => setInput(ex)}
                className="block w-full rounded-md border border-slate-200 px-2 py-1.5 text-left text-slate-700 hover:bg-slate-50">
                {ex}
              </button>
            ))}
          </div>
        )}
        {entries.map((entry, i) =>
          entry.role === "user" ? (
            <div key={i} className="ml-8 whitespace-pre-wrap rounded-lg bg-sky-600 px-3 py-2 text-white">{entry.text}</div>
          ) : (
            <div key={i} className="mr-4 space-y-1.5">
              {entry.tools.map((t, j) => (
                <div key={j} className="flex items-start gap-1.5 text-[11px] text-slate-500">
                  <span>{t.ok === null ? "…" : t.ok ? "✓" : "✗"}</span>
                  <span>{t.label}{t.detail && <span className={t.ok === false ? "text-rose-600" : ""}> · {t.detail}</span>}</span>
                </div>
              ))}
              {(entry.text || (busy && i === entries.length - 1)) && (
                <div className="whitespace-pre-wrap rounded-lg bg-slate-100 px-3 py-2 text-slate-800">
                  {entry.text || "생각하는 중…"}
                </div>
              )}
              {entry.proposal && (
                <div className="rounded-lg border border-sky-300 bg-sky-50 p-2">
                  <p className="font-semibold text-sky-900">명세 제안</p>
                  <p className="mt-0.5 text-slate-700">{entry.proposal.summary}</p>
                  <p className="mt-1 text-[11px] text-slate-500">
                    결과 시트 {entry.proposal.job.sheets.length}개: {entry.proposal.job.sheets.map((s) => s.title).join(", ")}
                  </p>
                  {handled[i] ? (
                    <p className="mt-1 text-[11px] text-slate-500">{handled[i] === "applied" ? "적용했어요" : "무시했어요"}</p>
                  ) : (
                    <div className="mt-1.5 flex gap-2">
                      <button type="button" onClick={() => { onApply(entry.proposal!.job); setHandled((h) => ({ ...h, [i]: "applied" })); }}
                        className="rounded bg-sky-600 px-2.5 py-1 font-semibold text-white hover:bg-sky-700">적용</button>
                      <button type="button" onClick={() => setHandled((h) => ({ ...h, [i]: "ignored" }))}
                        className="rounded border border-slate-300 px-2.5 py-1 text-slate-600 hover:bg-white">무시</button>
                    </div>
                  )}
                </div>
              )}
              {entry.error && <p className="rounded-md bg-rose-50 p-2 text-rose-700">{entry.error}</p>}
            </div>
          ),
        )}
        <div ref={bottom} />
      </div>

      <form className="border-t border-slate-200 p-2" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={3} disabled={busy || status?.available === false}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(input); } }}
          placeholder={status?.available === false ? "API 키를 설정하면 쓸 수 있어요" : "예: 모니터링도 포함해줘 (Enter 보내기, Shift+Enter 줄바꿈)"}
          className="w-full resize-none rounded-md border border-slate-300 p-2 disabled:bg-slate-50" />
        <button type="submit" disabled={busy || !input.trim() || status?.available === false}
          className="mt-1 w-full rounded-md bg-sky-600 py-1.5 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
          {busy ? "답하는 중…" : "보내기"}
        </button>
      </form>
    </aside>
  );
}
