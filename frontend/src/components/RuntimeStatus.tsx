"use client";

import { useEffect, useState } from "react";
import { IN_BROWSER } from "@/lib/api";
import { RuntimeStatus as Status, subscribeStatus, warmUp } from "@/lib/runtime";

/** Bottom bar for the in-browser build: Python loading and per-file progress while files are analysed. */
export default function RuntimeStatus() {
  const [status, setStatus] = useState<Status>({ text: null });

  useEffect(() => {
    if (!IN_BROWSER) return;
    warmUp(); // start loading Python as soon as any page opens
    return subscribeStatus(setStatus);
  }, []);

  if (!status.text) return null;
  const { progress } = status;
  return (
    <div role="status" className="fixed inset-x-0 bottom-0 z-50 border-t border-sky-200 bg-sky-50 px-4 py-2 text-xs text-sky-900 shadow">
      <div className="mx-auto flex max-w-5xl items-center gap-3">
        <span className="h-3 w-3 shrink-0 animate-spin rounded-full border-2 border-sky-600 border-t-transparent" />
        <span className="truncate">{status.text}</span>
        {progress && (
          <>
            <div className="ml-auto h-1.5 w-40 shrink-0 overflow-hidden rounded bg-sky-100">
              <div className="h-full bg-sky-600 transition-all" style={{ width: `${(progress.done / progress.total) * 100}%` }} />
            </div>
            <span className="shrink-0 tabular-nums">{progress.done + 1}/{progress.total}</span>
          </>
        )}
      </div>
    </div>
  );
}
