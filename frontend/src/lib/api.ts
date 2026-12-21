import { workerDownload, workerRequest, workerUpload } from "./runtime";

// With NEXT_PUBLIC_API_BASE set, the screen talks to the FastAPI server (local use, Docker).
// Without it, the same API is answered by Python running in the browser (GitHub Pages build).
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";
export const IN_BROWSER = !API_BASE;

export type SheetSummary = {
  index: number;
  name: string;
  state: string;
  max_row: number;
  max_col: number;
  table_count: number;
  total_row_count: number;
  error_count: number;
};

export type FileItem = {
  id: string;
  name: string;
  rel_path: string;
  category: string | null;
  district: string | null;
  district_source: string | null;
  warning: string | null;
  status: "parsed" | "skipped" | "error";
  status_reason: string | null;
  size: number;
  sheet_count: number;
  sheets: SheetSummary[];
};

export type Batch = { id: string; created_at: string; files: FileItem[] };
export type BatchListItem = { id: string; created_at: string; file_count: number; parsed_count: number };

export type Cell = string | number | boolean | null;
export type Column = { index: number; letter: string; label: string; name: string };
export type TableRow = { row: number; values: Cell[] };
export type ExcludedRow = TableRow & { reason: string };
export type RowKind = "title" | "meta" | "header" | "data" | "total" | "excluded" | "note";

export type TableInfo = {
  index: number;
  title: string | null;
  meta: Record<string, Cell>;
  header_rows: number[];
  first_col: number;
  last_col: number;
  columns: Column[];
  data_row_count: number;
  totals: TableRow[];
  excluded: ExcludedRow[];
};

export type SheetDetail = {
  file_id: string;
  index: number;
  name: string;
  state: string;
  max_row: number;
  max_col: number;
  shown_rows: number;
  grid: Cell[][];
  row_kinds: Record<string, { kind: RowKind; table: number | null; reason?: string }>;
  merged: [number, number, number, number][];
  errors: { row: number; col: number; value: string }[];
  tables: TableInfo[];
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (IN_BROWSER) return workerRequest<T>(init?.method ?? "GET", path, (init?.body as string | undefined) ?? null);
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export function uploadFiles(files: { file: File; path: string }[]): Promise<Batch> {
  if (IN_BROWSER) return workerUpload<Batch>(files);
  const form = new FormData();
  for (const { file, path } of files) {
    form.append("files", file, file.name);
    form.append("paths", path);
  }
  return request<Batch>("/api/batches", { method: "POST", body: form });
}

export const listBatches = () => request<BatchListItem[]>("/api/batches");
export const getBatch = (id: string) => request<Batch>(`/api/batches/${id}`);
export const getSheet = (fileId: string, index: number, maxRows = 300) =>
  request<SheetDetail>(`/api/files/${fileId}/sheets/${index}?max_rows=${maxRows}`);
export const patchFile = (fileId: string, body: { district?: string; category?: string }) =>
  request<FileItem>(`/api/files/${fileId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

// ---------------------------------------------------------------- stage 2: 집계

export type FilterOp = "in" | "not_in" | "eq" | "ne" | "contains" | "gt" | "gte" | "lt" | "lte" | "not_empty" | "empty";
export type SpecFilter = { column: string; op: FilterOp; values: (string | number)[] };
export type SpecMeasure = { column?: string | null; agg: "sum" | "count" | "avg" | "min" | "max"; label?: string | null };
export type OutputSheet = {
  title: string;
  kind: "aggregate" | "totals" | "list";
  source: { category: string; sheet: string; table: number };
  filters: SpecFilter[];
  group_by: string[];
  measures: SpecMeasure[];
  columns: string[];
  skip_empty_columns?: boolean;
  chart?: SheetChart | null;
};
/** aggregate sheets: one bar/point per result row, one series per measure (indexes into measures) */
export type SheetChart = { type: "bar" | "line"; measures: number[] };
export type Job = { name: string; sheets: OutputSheet[]; auto_run?: boolean }; // auto_run: 업로드할 때 자동 실행

export type SchemaColumn = {
  label: string;
  name: string;
  kind: "number" | "text" | "mixed" | "empty";
  values: (string | number)[];
  distinct_count: number;
};
export type SchemaTable = {
  index: number;
  title: string | null;
  file_count: number;
  data_rows: number;
  total_rows: number;
  columns: SchemaColumn[];
};
export type SchemaSheet = { name: string; file_count: number; tables: SchemaTable[] };
export type Schema = { categories: Record<string, { file_count: number; districts: string[]; sheets: SchemaSheet[] }> };

export type FileReport = {
  file_id: string;
  file: string;
  district: string | null;
  rows: number;
  included: number;
  excluded: { reason: string; count: number }[];
  warning: string | null;
};
export type AggregateResult = {
  title: string;
  kind: "aggregate";
  group_labels: string[];
  measure_labels: string[];
  rows: { district: string | null; groups: Cell[]; values: (number | null)[] }[];
  files: FileReport[];
  warnings: string[];
  checks: ResultCheck[];
  check_status: "ok" | "warn" | "error";
  chart: SheetChart | null;
};
export type RowsResult = {
  title: string;
  kind: "totals" | "list";
  labels: string[];
  numeric: boolean[];
  rows: { district: string | null; file: string; file_id: string; sheet_index: number | null; row: number; values: Cell[] }[];
  files: FileReport[];
  warnings: string[];
  checks: ResultCheck[];
  check_status: "ok" | "warn" | "error";
};
export type JobResult = { name: string; sheets: (AggregateResult | RowsResult)[]; check_status: "ok" | "warn" | "error" };
export type SavedJob = { id: string; name: string; spec: Job; updated_at: string };

export const getSchema = (batchId: string) => request<Schema>(`/api/batches/${batchId}/schema`);

const jsonInit = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const runJob = (batchId: string, job: Job) => request<JobResult>(`/api/batches/${batchId}/run`, jsonInit("POST", job));

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function download(path: string, init: RequestInit, type: string): Promise<Blob> {
  if (IN_BROWSER) {
    const bytes = await workerDownload(init.method ?? "GET", path, (init.body as string | undefined) ?? null);
    return new Blob([bytes as BlobPart], { type });
  }
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `${res.status} ${res.statusText}`);
  }
  return res.blob();
}

const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

export async function exportJob(batchId: string, job: Job): Promise<void> {
  saveBlob(await download(`/api/batches/${batchId}/export`, jsonInit("POST", job), XLSX), `${job.name || "집계"}.xlsx`);
}

export const listJobs = () => request<SavedJob[]>("/api/jobs");
export const saveJob = (name: string, spec: Job) => request<SavedJob>("/api/jobs", jsonInit("POST", { name, spec }));
export const deleteJob = (id: string) => request<{ status: string }>(`/api/jobs/${id}`, { method: "DELETE" });

// ---------------------------------------------------------------- stage 3: 채팅 지시

export type ChatTool = { label: string; ok: boolean | null; detail: string };
export type ChatEntry =
  | { role: "user"; text: string }
  | { role: "assistant"; text: string; tools: ChatTool[]; proposal: { job: Job; summary: string } | null; error: string | null };
export type ChatEvent =
  | { type: "text"; text: string }
  | { type: "tool"; name: string; label: string }
  | { type: "tool_done"; name: string; ok: boolean; detail: string }
  | { type: "proposal"; job: Job; summary: string }
  | { type: "error"; message: string }
  | { type: "done" };

export type AssistantStatus = { enabled: boolean; available: boolean; model: string; message: string | null };
export const assistantStatus = () => request<AssistantStatus>("/api/assistant/status");
export const createChat = (batchId: string) =>
  request<{ id: string; transcript: ChatEntry[] }>(`/api/batches/${batchId}/chats`, { method: "POST" });
export const getChat = (chatId: string) => request<{ id: string; transcript: ChatEntry[] }>(`/api/chats/${chatId}`);

export async function sendChatMessage(chatId: string, text: string, job: Job, onEvent: (e: ChatEvent) => void) {
  const res = await fetch(`${API_BASE}/api/chats/${chatId}/messages`, jsonInit("POST", { text, job }));
  if (!res.ok || !res.body) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail ?? `${res.status} ${res.statusText}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)) as ChatEvent);
    }
  }
}

// ---------------------------------------------------------------- stage 3: 작업 재사용·열 매핑·검산

export type CheckIssue = {
  kind: "missing_category" | "missing_sheet" | "missing_column" | "missing_value";
  level: "error" | "warn";
  sheet_index: number;
  sheet_title: string;
  sheet_titles: string[];
  category: string;
  sheet: string;
  name: string;
  column?: string;
  files: string[];
  used_in: string[];
  candidates: string[];
  options?: string[];
  note?: string | null;
};
export type CheckResult = { issues: CheckIssue[]; blocking: boolean };
export type Alias = {
  id: string;
  kind: "sheet" | "column" | "value";
  category: string;
  sheet: string;
  column_name: string;
  canonical: string;
  alias: string;
  created_at: string;
};
export type ResultCheck = { level: "error" | "warn" | "info" | "ok"; message: string };

export const checkJob = (batchId: string, job: Job) =>
  request<CheckResult>(`/api/batches/${batchId}/check`, jsonInit("POST", job));
export const listAliases = () => request<Alias[]>("/api/aliases");
export const addAlias = (body: { kind: Alias["kind"]; category: string; sheet?: string; column?: string; canonical: string; alias: string }) =>
  request<Alias>("/api/aliases", jsonInit("POST", body));
export const deleteAlias = (id: string) => request<{ status: string }>(`/api/aliases/${id}`, { method: "DELETE" });
export const renameJob = (id: string, name: string) => request<SavedJob>(`/api/jobs/${id}`, jsonInit("PATCH", { name }));
export const duplicateJob = (id: string) => request<SavedJob>(`/api/jobs/${id}/duplicate`, { method: "POST" });

export async function downloadJob(job: SavedJob): Promise<void> {
  saveBlob(await download(`/api/jobs/${job.id}/download`, { method: "GET" }, "application/json"), `${job.name}.json`);
}

// ---------------------------------------------------------------- stage 4: 근거 추적·실행 이력

export type DrillScope = "row" | "district" | "total";
export type DrillRow = {
  file_id: string;
  file: string;
  district: string | null;
  sheet: string;
  sheet_index: number | null;
  row: number;
  groups: Cell[];
  filters: Cell[];
  value: Cell;
  counted: boolean;
};
export type DrillResult = {
  title: string;
  measure_label: string;
  column_label: string | null;
  agg: SpecMeasure["agg"];
  scope: DrillScope;
  district: string | null;
  groups: Cell[] | null;
  group_labels: string[];
  filter_labels: string[];
  result: number;
  rows: DrillRow[];
};
export type DrillTarget = { sheet_index: number; measure_index: number; scope: DrillScope; district?: string | null; groups?: Cell[] | null };
export const drillJob = (batchId: string, job: Job, target: DrillTarget) =>
  request<DrillResult>(`/api/batches/${batchId}/drill`, jsonInit("POST", { job, ...target }));

export type RunMeta = {
  id: string;
  job_name: string;
  batch_id: string;
  batch_created_at: string;
  ran_at: string;
  check_status: "ok" | "warn" | "error" | null;
  sheet_titles: string[];
};
export type SheetComparison =
  | { title: string; comparable: false; reason: string }
  | {
      title: string;
      comparable: true;
      rows: { status: "same" | "changed" | "new"; deltas: (number | null)[] }[];
      gone: { district: string | null; groups?: Cell[]; file?: string; values: Cell[]; labels: string[] }[];
      totals: { current: (number | null)[]; base: (number | null)[]; delta: (number | null)[] };
      missing_labels: string[];
    };
export type Comparison = { base: RunMeta | null; sheets: SheetComparison[] };
export const listRuns = (jobName?: string) =>
  request<RunMeta[]>(`/api/runs${jobName ? `?job=${encodeURIComponent(jobName)}` : ""}`);
export const deleteRun = (id: string) => request<{ status: string }>(`/api/runs/${id}`, { method: "DELETE" });
export const compareJob = (batchId: string, job: Job, runId?: string | null) =>
  request<Comparison>(`/api/batches/${batchId}/compare`, jsonInit("POST", { job, run_id: runId ?? null }));

// ---------------------------------------------------------------- stage 5: 보고서 양식·백업

export type ReportTemplate = { id: string; name: string; size: number; created_at: string; marks: string[] };
export type ReportMark = { name: string; kind: "value" | "table"; found: boolean; value: string | null };
export type ReportCheck = {
  marks: ReportMark[];
  missing: string[];
  base: RunMeta | null;
  values: { name: string; value: string }[];
  tables: string[];
};
export type ReportOptions = { templateId: string | null; compare: string }; // compare: auto | none | a run id

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

async function toBase64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

const reportBody = (job: Job, o: ReportOptions) => ({ job, template_id: o.templateId, compare: o.compare });

export const listTemplates = () => request<ReportTemplate[]>("/api/templates");
export async function uploadTemplate(file: File): Promise<ReportTemplate> {
  return request<ReportTemplate>("/api/templates", jsonInit("POST", {
    name: file.name.replace(/\.docx$/i, ""), data: await toBase64(file),
  }));
}
export const deleteTemplate = (id: string) => request<{ status: string }>(`/api/templates/${id}`, { method: "DELETE" });
export const checkReport = (batchId: string, job: Job, o: ReportOptions) =>
  request<ReportCheck>(`/api/batches/${batchId}/report/check`, jsonInit("POST", reportBody(job, o)));

export async function downloadReport(batchId: string, job: Job, o: ReportOptions): Promise<void> {
  saveBlob(await download(`/api/batches/${batchId}/report`, jsonInit("POST", reportBody(job, o)), DOCX),
    `${job.name || "보고서"}.docx`);
}
export async function downloadSampleTemplate(batchId: string, job: Job): Promise<void> {
  saveBlob(await download(`/api/batches/${batchId}/report/sample`, jsonInit("POST", reportBody(job, { templateId: null, compare: "none" })), DOCX),
    `${job.name || "보고서"} 양식.docx`);
}

export type BackupCounts = { jobs: number; aliases: number; runs: number; templates: number };
export async function downloadBackup(): Promise<void> {
  const data = await request<unknown>("/api/backup");
  const day = new Date().toISOString().slice(0, 10);
  saveBlob(new Blob([JSON.stringify(data)], { type: "application/json" }), `업무자료 백업 ${day}.json`);
}
export async function restoreBackup(file: File): Promise<BackupCounts> {
  let data: unknown;
  try {
    data = JSON.parse(await file.text());
  } catch {
    throw new Error("이 앱의 백업 파일이 아니에요");
  }
  return request<BackupCounts>("/api/backup", jsonInit("POST", data));
}
