/// <reference lib="webworker" />
// Runs the backend's Python (app/browser.py) in Pyodide, off the main thread.
// Uploaded files are parsed here and never leave the browser. Jobs, aliases and the last few upload batches
// are kept in IndexedDB so they are still there on the next visit.
// Not bundled by Next: scripts/prepare-python.mjs transpiles this file to public/pyodide/worker.mjs.
import type { WorkerCall, WorkerReply, WorkerRequest } from "./runtime";

/* eslint-disable @typescript-eslint/no-explicit-any */
declare const self: DedicatedWorkerGlobalScope;

const KEEP_BATCHES = 5;
let py: any = null;
let app: any = null;
let ready: Promise<void> | null = null;

const status = (text: string | null, progress?: { done: number; total: number }) =>
  self.postMessage({ type: "status", text, progress } satisfies WorkerReply);

// ------------------------------------------------------------ IndexedDB (one key-value store)

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open("report-app", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("kv");
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function store<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDb();
  return new Promise<T>((resolve, reject) => {
    const tx = db.transaction("kv", mode);
    const req = fn(tx.objectStore("kv"));
    tx.oncomplete = () => {
      db.close();
      resolve(req.result);
    };
    tx.onerror = () => reject(tx.error);
  });
}

const kvGet = (key: string) => store<string | undefined>("readonly", (s) => s.get(key) as IDBRequest<string | undefined>);
const kvSet = (key: string, value: string) => store("readwrite", (s) => s.put(value, key));
const kvDel = (key: string) => store("readwrite", (s) => s.delete(key));
const kvKeys = () => store<IDBValidKey[]>("readonly", (s) => s.getAllKeys());

const saveState = () => kvSet("state", app.dump_state());

async function saveBatch(batchId: string) {
  await kvSet(`batch:${batchId}`, app.dump_batch(batchId));
  // keep only the newest few batches: parse results of big workbooks take room
  const batches = JSON.parse(app.request_json("GET", "/api/batches")).data as { id: string }[];
  for (const old of batches.slice(KEEP_BATCHES)) {
    app.drop_batch(old.id);
    await kvDel(`batch:${old.id}`);
  }
}

// ------------------------------------------------------------ start-up

async function start(base: string) {
  status("Python 실행 환경을 불러오는 중… (처음 한 번은 조금 걸려요)");
  const manifest = await (await fetch(`${base}manifest.json`, { cache: "no-cache" })).json();
  const { loadPyodide } = await import(`${base}pyodide.mjs`);
  py = await loadPyodide({ indexURL: base });
  status("엑셀 처리 도구를 불러오는 중…");
  await py.loadPackage(manifest.packages.map((p: string) => (p.endsWith(".whl") ? `${base}${p}` : p)));
  const sources: Record<string, string> = await (await fetch(`${base}${manifest.sources}?v=${manifest.built}`)).json();
  for (const [rel, text] of Object.entries(sources)) {
    const full = `/home/pyodide/${rel}`;
    py.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
    py.FS.writeFile(full, text);
  }
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide')");
  app = py.pyimport("app.browser").BrowserApp("/tmp/report");

  status("저장해 둔 작업을 불러오는 중…");
  const state = await kvGet("state");
  if (state) app.load_state(state);
  for (const key of await kvKeys()) {
    if (typeof key !== "string" || !key.startsWith("batch:")) continue;
    const text = await kvGet(key);
    try {
      if (text) app.load_batch(text);
    } catch {
      await kvDel(key); // written by an older version this one cannot read
    }
  }
  status(null);
}

// ------------------------------------------------------------ requests

function batchIdOf(path: string): string | null {
  const m = path.match(/^\/api\/batches\/(\w+)/);
  if (m) return m[1];
  const f = path.match(/^\/api\/files\/(\w+)/);
  if (f) return app.batch_of(f[1]) ?? null;
  return null;
}

async function handle(msg: WorkerCall): Promise<WorkerReply> {
  if (msg.type === "upload") {
    const dir = `/tmp/incoming/${Date.now()}`;
    py.FS.mkdirTree(dir);
    const pairs = msg.files.map((f, i) => {
      py.FS.writeFile(`${dir}/${i}`, new Uint8Array(f.data));
      return [f.path, `${dir}/${i}`];
    });
    const total = pairs.length;
    const progress = (done: number, name: string) => status(`분석하는 중… ${name}`, { done, total });
    let text: string;
    try {
      text = app.upload_json(JSON.stringify(pairs), progress);
    } finally {
      status(null);
    }
    const out = JSON.parse(text);
    if (out.status !== 200) return { type: "error", id: msg.id, status: out.status, detail: out.detail };
    await saveBatch(out.data.id);
    return { type: "result", id: msg.id, data: out.data };
  }

  if (msg.type === "download") {
    try {
      const bytes = app.request(msg.method, msg.path, msg.body ?? null);
      const data: Uint8Array = bytes.toJs();
      bytes.destroy?.();
      if (/\/export$/.test(msg.path)) await saveState(); // the download saved a run (실행 이력)
      return { type: "bytes", id: msg.id, data };
    } catch (e: any) {
      return { type: "error", id: msg.id, status: 500, detail: pyError(e) };
    }
  }

  const out = JSON.parse(app.request_json(msg.method, msg.path, msg.body ?? null));
  if (out.status !== 200) return { type: "error", id: msg.id, status: out.status, detail: out.detail };
  const method = msg.method.toUpperCase();
  if (method !== "GET") {
    if (/^\/api\/(jobs|aliases|runs|templates|backup)/.test(msg.path)) await saveState();
    else if (method === "PATCH") {
      const batchId = batchIdOf(msg.path);
      if (batchId) await saveBatch(batchId);
    }
  }
  return { type: "result", id: msg.id, data: out.data };
}

function pyError(e: any): string {
  const text = String(e?.message ?? e);
  // Python tracebacks end with "ApiError: 작업을 찾지 못했어요" — show only that last line
  const last = text.trim().split("\n").pop() ?? text;
  return last.replace(/^\w+(Error|Exception): /, "");
}

self.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const msg = event.data;
  if (msg.type === "init") {
    ready ??= start(msg.base).catch((e) => {
      status(`Python 실행 환경을 불러오지 못했어요: ${pyError(e)}`);
      throw e;
    });
    return;
  }
  try {
    await ready;
    self.postMessage(await handle(msg));
  } catch (e) {
    self.postMessage({ type: "error", id: msg.id, status: 500, detail: pyError(e) } satisfies WorkerReply);
  }
};
