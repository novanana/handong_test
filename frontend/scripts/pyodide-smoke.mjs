// Runs the in-browser build's Python (public/pyodide, made by prepare-python.mjs) under Node's Pyodide,
// the same way py.worker.ts does: upload the 무안 files, run the 무안 job, export the Excel file.
// Checks the PRD reference values. Needs the survey folders next to the repo root (they are not in git).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadPyodide } from "pyodide";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../..");
const base = path.join(here, "../public/pyodide") + path.sep;
const manifest = JSON.parse(fs.readFileSync(base + "manifest.json", "utf-8"));
const clock = performance.now();
const lap = (label) => console.log(`${label}: ${((performance.now() - clock) / 1000).toFixed(1)}s`);

const py = await loadPyodide({ indexURL: base });
// forward slashes: Pyodide takes the wheel name from after the last "/", so a Windows path would confuse it
const slashed = base.replaceAll("\\", "/");
await py.loadPackage(manifest.packages.map((p) => (p.endsWith(".whl") ? slashed + p : p)));
for (const [rel, text] of Object.entries(JSON.parse(fs.readFileSync(base + manifest.sources, "utf-8")))) {
  const full = `/home/pyodide/${rel}`;
  py.FS.mkdirTree(full.slice(0, full.lastIndexOf("/")));
  py.FS.writeFile(full, text);
}
py.runPython("import sys; sys.path.insert(0, '/home/pyodide')");
const app = py.pyimport("app.browser").BrowserApp("/tmp/report");
lap("ready");

const pairs = [];
py.FS.mkdirTree("/tmp/incoming");
for (const folder of ["CCTV조사", "맨홀조사", "연막조사"]) {
  const dir = path.join(root, folder);
  if (!fs.existsSync(dir)) {
    console.log(`skipped: ${folder} not found (survey files are kept out of git)`);
    process.exit(0);
  }
  for (const name of fs.readdirSync(dir)) {
    const dst = `/tmp/incoming/${pairs.length}`;
    py.FS.writeFile(dst, fs.readFileSync(path.join(dir, name)));
    pairs.push([`${folder}/${name}`, dst]);
  }
}
let calls = 0;
const up = JSON.parse(app.upload_json(JSON.stringify(pairs), () => calls++));
if (up.status !== 200) throw new Error(up.detail);
const parsed = up.data.files.filter((f) => f.status === "parsed").length;
lap(`upload (${parsed} parsed, ${calls} progress calls)`);

const job = fs.readFileSync(path.join(root, "backend/tests/fixtures/muan_job.json"), "utf-8");
const run = JSON.parse(app.request_json("POST", `/api/batches/${up.data.id}/run`, job));
if (run.status !== 200) throw new Error(run.detail);
const sheet = run.data.sheets[0];
const col = sheet.measure_labels.indexOf("부분굴착(m)");
const got = Object.fromEntries(sheet.rows.map((r) => [`${r.district} ${r.groups[0]}`, r.values[col]]));
const want = { "사창 200": 60.4, "사창 250": 93, "사창 300": 48, "둔전 200": 34.3, "영해 250": 4.5 };
const xlsx = app.request("POST", `/api/batches/${up.data.id}/export`, job).toJs();
lap("run + export");
const reportBody = JSON.stringify({ job: JSON.parse(job), compare: "none" });
const docx = app.request("POST", `/api/batches/${up.data.id}/report`, reportBody).toJs();
const reportCheck = JSON.parse(app.request_json("POST", `/api/batches/${up.data.id}/report/check`, reportBody));
lap("Word report");

// state and batch round trip, as the worker does with IndexedDB
const fresh = py.pyimport("app.browser").BrowserApp("/tmp/report2");
fresh.load_batch(app.dump_batch(up.data.id));
const rerun = JSON.parse(fresh.request_json("POST", `/api/batches/${up.data.id}/run`, job));

const problems = [];
if (parsed !== 9) problems.push(`parsed ${parsed} files, expected 9`);
if (JSON.stringify(got) !== JSON.stringify(want)) problems.push(`부분굴착(m) ${JSON.stringify(got)}`);
if (run.data.check_status !== "ok") problems.push(`check ${run.data.check_status}`);
if (!(xlsx instanceof Uint8Array) || xlsx[0] !== 0x50 || xlsx[1] !== 0x4b) problems.push("export is not an xlsx file");
if (!(docx instanceof Uint8Array) || docx[0] !== 0x50) problems.push("report is not a docx file");
if (reportCheck.status !== 200 || reportCheck.data.missing.length) problems.push(`report marks ${JSON.stringify(reportCheck)}`);
if (rerun.data?.check_status !== "ok") problems.push("reloaded batch did not run");
console.log(problems.length ? `FAIL\n- ${problems.join("\n- ")}` : `OK: PRD values match, xlsx ${xlsx.length} bytes, docx ${docx.length} bytes`);
process.exit(problems.length ? 1 : 0);
