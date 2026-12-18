"use client";

import { useState } from "react";
import { CheckIssue, addAlias } from "@/lib/api";

const TITLE: Record<CheckIssue["kind"], (i: CheckIssue) => string> = {
  missing_category: (i) => `조사 종류 '${i.name}' 파일이 없어요`,
  missing_sheet: (i) => `시트 '${i.name}'를 찾지 못했어요`,
  missing_column: (i) => `열 '${i.name}'을 찾지 못했어요`,
  missing_value: (i) => `조건 값 '${i.name}'이 '${i.column}' 열에 없어요`,
};

export const issueKey = (i: CheckIssue) => [i.kind, i.category, i.sheet, i.column ?? "", i.name].join("|");

function IssueRow({ issue, onMapped, onDismiss }: {
  issue: CheckIssue; onMapped: () => void; onDismiss: () => void;
}) {
  const options = [...issue.candidates, ...(issue.options ?? []).filter((o) => !issue.candidates.includes(o))];
  const [choice, setChoice] = useState(issue.candidates[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await addAlias({
        kind: issue.kind === "missing_sheet" ? "sheet" : issue.kind === "missing_column" ? "column" : "value",
        category: issue.category,
        sheet: issue.sheet,
        column: issue.column,
        canonical: issue.name,
        alias: choice,
      });
      onMapped();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <li className={`rounded-md border p-2 ${issue.level === "error" ? "border-rose-200 bg-rose-50" : "border-amber-200 bg-amber-50"}`}>
      <p className="font-semibold text-slate-800">{TITLE[issue.kind](issue)}</p>
      <p className="mt-0.5 text-[11px] text-slate-600">
        {issue.category} · {issue.sheet} · 쓰인 곳: {issue.used_in.join(", ")}
      </p>
      {issue.files.length > 0 && (
        <p className="text-[11px] text-slate-500">해당 파일: {issue.files.join(", ")}</p>
      )}
      {issue.note && <p className="text-[11px] text-rose-700">{issue.note}</p>}
      {issue.kind === "missing_category" ? (
        <p className="mt-1 text-[11px] text-slate-600">
          올린 자료에 있는 조사 종류: {issue.candidates.join(", ") || "없음"}. 시트 설정에서 원본 조사 종류를 바꿔 주세요.
        </p>
      ) : (
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-slate-600">새 파일에서는</span>
          <select value={choice} onChange={(e) => setChoice(e.target.value)}
            className="max-w-xs rounded border border-slate-300 bg-white px-1.5 py-1 text-xs">
            {options.length === 0 && <option value="">고를 수 있는 이름이 없어요</option>}
            {issue.candidates.length > 0 && (
              <optgroup label="비슷한 이름">
                {issue.candidates.map((o) => <option key={`c-${o}`} value={o}>{o}</option>)}
              </optgroup>
            )}
            {options.length > issue.candidates.length && (
              <optgroup label="전체">
                {options.slice(issue.candidates.length).map((o) => <option key={o} value={o}>{o}</option>)}
              </optgroup>
            )}
          </select>
          <button type="button" disabled={!choice || busy} onClick={save}
            className="rounded bg-sky-600 px-2.5 py-1 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">
            {busy ? "저장 중…" : "이 이름으로 연결"}
          </button>
          {issue.level === "warn" && (
            <button type="button" onClick={onDismiss} className="text-[11px] text-slate-600 hover:underline">
              이번 자료에는 없어도 괜찮아요
            </button>
          )}
        </div>
      )}
      {error && <p className="mt-1 text-[11px] text-rose-700">{error}</p>}
    </li>
  );
}

export default function MappingPanel({ issues, onMapped, onDismiss, onClose }: {
  issues: CheckIssue[]; onMapped: () => void; onDismiss: (issue: CheckIssue) => void; onClose: () => void;
}) {
  const blocking = issues.filter((i) => i.level === "error").length;
  return (
    <section className="rounded-lg border border-amber-300 bg-white p-3 text-xs">
      <div className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-800">실행 전 점검: 새 파일에서 이름이 바뀐 곳 {issues.length}개</h3>
          <p className="text-slate-600">
            저장한 작업에 적힌 이름을 새 파일의 실제 이름에 연결하세요. 연결은 별칭 사전에 저장돼 다음부터 자동으로 적용돼요.
            {blocking > 0 && ` 빨간 항목 ${blocking}개를 연결해야 실행할 수 있어요.`}
          </p>
        </div>
        <button type="button" onClick={onClose} className="text-slate-500 hover:underline">닫기</button>
      </div>
      <ul className="space-y-2">
        {issues.map((i) => (
          <IssueRow key={issueKey(i)} issue={i} onMapped={onMapped} onDismiss={() => onDismiss(i)} />
        ))}
      </ul>
    </section>
  );
}
