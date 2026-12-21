// Main-thread side of the in-browser build: sends API calls to the Pyodide worker (py.worker.ts).
"use client";

export type WorkerRequest =
  | { type: "init"; base: string; id?: undefined }
  | { type: "request"; id: number; method: string; path: string; body?: string | null }
  | { type: "download"; id: number; method: string; path: string; body?: string | null }
  | { type: "upload"; id: number; files: { path: string; data: ArrayBuffer }[] };

export type WorkerCall = Exclude<WorkerRequest, { type: "init" }>;
type WithoutId<T> = T extends unknown ? Omit<T, "id"> : never;

export type RuntimeStatus = { text: string | null; progress?: { done: number; total: number } };

export type WorkerReply =
  | { type: "status"; text: string | null; progress?: { done: number; total: number } }
  | { type: "result"; id: number; data: unknown }
  | { type: "bytes"; id: number; data: Uint8Array }
  | { type: "error"; id: number; status: number; detail: string };

type Pending = { resolve: (v: unknown) => void; reject: (e: Error) => void };

let worker: Worker | null = null;
let nextId = 1;
const pending = new Map<number, Pending>();
let current: RuntimeStatus = { text: null };
const listeners = new Set<(s: RuntimeStatus) => void>();

export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

function getWorker(): Worker {
  if (worker) return worker;
  // a static module file next to the Pyodide files (see scripts/prepare-python.mjs), not a Next bundle
  worker = new Worker(`${BASE_PATH}/pyodide/worker.mjs?v=${process.env.NEXT_PUBLIC_BUILD_ID ?? ""}`, { type: "module" });
  worker.onmessage = (event: MessageEvent<WorkerReply>) => {
    const msg = event.data;
    if (msg.type === "status") {
      current = { text: msg.text, progress: msg.progress };
      listeners.forEach((l) => l(current));
      return;
    }
    const p = pending.get(msg.id);
    if (!p) return;
    pending.delete(msg.id);
    if (msg.type === "error") p.reject(new Error(msg.detail));
    else p.resolve(msg.data);
  };
  worker.onerror = (e) => {
    current = { text: `Python 실행 환경에 문제가 생겼어요: ${e.message}` };
    listeners.forEach((l) => l(current));
  };
  const base = new URL(`${BASE_PATH}/pyodide/`, window.location.origin).href;
  worker.postMessage({ type: "init", base } satisfies WorkerRequest);
  return worker;
}

function send<T>(msg: WithoutId<WorkerCall>, transfer: Transferable[] = []): Promise<T> {
  const id = nextId++;
  return new Promise<T>((resolve, reject) => {
    pending.set(id, { resolve: resolve as (v: unknown) => void, reject });
    getWorker().postMessage({ ...msg, id }, transfer);
  });
}

export const workerRequest = <T>(method: string, path: string, body?: string | null) =>
  send<T>({ type: "request", method, path, body });

export const workerDownload = (method: string, path: string, body?: string | null) =>
  send<Uint8Array>({ type: "download", method, path, body });

export async function workerUpload<T>(files: { file: File; path: string }[]): Promise<T> {
  const items = await Promise.all(files.map(async ({ file, path }) => ({ path, data: await file.arrayBuffer() })));
  return send<T>({ type: "upload", files: items }, items.map((i) => i.data));
}

/** Start loading Python early (e.g. on the first screen) so it is ready by the time it is needed. */
export const warmUp = () => void getWorker();

export function subscribeStatus(listener: (s: RuntimeStatus) => void): () => void {
  listeners.add(listener);
  listener(current);
  return () => listeners.delete(listener);
}
