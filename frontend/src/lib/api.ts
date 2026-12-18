export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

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
  const form = new FormData();
  for (const { file, path } of files) {
    form.append("files", file, file.name);
    form.append("paths", path);
  }
  return request<Batch>("/api/batches", { method: "POST", body: form });
}

export const listBatches = () => request<BatchListItem[]>("/api/batches");
export const getBatch = (id: string) => request<Batch>(`/api/batches/${id}`);
export const getSheet = (fileId: string, index: number) =>
  request<SheetDetail>(`/api/files/${fileId}/sheets/${index}`);
export const patchFile = (fileId: string, body: { district?: string; category?: string }) =>
  request<FileItem>(`/api/files/${fileId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
