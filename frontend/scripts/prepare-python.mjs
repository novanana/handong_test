// Puts everything the in-browser build needs under public/pyodide, so the site never loads code from elsewhere:
//   - the Pyodide runtime (from the `pyodide` npm package)
//   - the wheels the backend needs (pydantic, xlrd, lxml from the Pyodide release; openpyxl, et_xmlfile,
//     python-docx from PyPI)
//   - the backend's own Python sources (app-src.json), minus the server-only parts
//   - the Web Worker (worker.mjs, transpiled from src/lib/py.worker.ts). It is served as a plain module file
//     rather than bundled by Next, because Pyodide needs a module worker and Next bundles classic ones.
// Downloads are cached: a wheel already in public/pyodide is not fetched again.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontend = path.resolve(here, "..");
const backendApp = path.resolve(frontend, "../backend/app");
const out = path.join(frontend, "public/pyodide");
const require = createRequire(import.meta.url);
const pyodideDir = path.dirname(require.resolve("pyodide/package.json"));
const { version } = require("pyodide/package.json");

const CORE = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"];
const FROM_RELEASE = ["pydantic", "xlrd", "lxml", "typing-extensions"]; // plus their dependencies, resolved from the lock file
const FROM_PYPI = [
  ["openpyxl", "3.1.5"],
  ["et_xmlfile", "2.0.0"],
  ["python_docx", "1.2.0"],
]; // same versions as backend/requirements.txt
// server-only modules: FastAPI app, SQLite, the optional Claude chat
const SKIP = new Set(["main.py", "db.py", "config.py", "assistant", "__pycache__"]);

fs.mkdirSync(out, { recursive: true });

async function download(url, dest) {
  if (fs.existsSync(dest)) return false;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: ${res.status} ${res.statusText}`);
  fs.writeFileSync(dest, Buffer.from(await res.arrayBuffer()));
  return true;
}

for (const name of CORE) fs.copyFileSync(path.join(pyodideDir, name), path.join(out, name));

const lock = JSON.parse(fs.readFileSync(path.join(pyodideDir, "pyodide-lock.json"), "utf-8"));
const wanted = new Set();
const visit = (name) => {
  const key = name.toLowerCase().replace(/_/g, "-");
  const pkg = lock.packages[key] ?? lock.packages[name];
  if (!pkg) throw new Error(`${name} is not in the Pyodide ${version} lock file`);
  if (wanted.has(pkg.file_name)) return;
  wanted.add(pkg.file_name);
  pkg.depends.forEach(visit);
};
FROM_RELEASE.forEach(visit);

const fetched = [];
for (const file of wanted) {
  const local = path.join(pyodideDir, file);
  const dest = path.join(out, file);
  if (fs.existsSync(local)) fs.copyFileSync(local, dest);
  else if (await download(`https://cdn.jsdelivr.net/pyodide/v${version}/full/${file}`, dest)) fetched.push(file);
}

const extraWheels = [];
for (const [name, ver] of FROM_PYPI) {
  const meta = await (await fetch(`https://pypi.org/pypi/${name}/${ver}/json`)).json();
  const wheel = meta.urls.find((u) => u.packagetype === "bdist_wheel" && u.filename.endsWith("-none-any.whl"));
  if (!wheel) throw new Error(`no pure-Python wheel for ${name} ${ver}`);
  if (await download(wheel.url, path.join(out, wheel.filename))) fetched.push(wheel.filename);
  extraWheels.push(wheel.filename);
}

const sources = {};
const walk = (dir, rel) => {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (SKIP.has(e.name)) continue;
    const p = path.join(dir, e.name);
    const r = `${rel}/${e.name}`;
    if (e.isDirectory()) walk(p, r);
    else if (/\.(py|json)$/.test(e.name)) sources[r] = fs.readFileSync(p, "utf-8");
  }
};
walk(backendApp, "app");
fs.writeFileSync(path.join(out, "app-src.json"), JSON.stringify(sources));

const workerSrc = fs.readFileSync(path.join(frontend, "src/lib/py.worker.ts"), "utf-8");
const worker = ts.transpileModule(workerSrc, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText;
fs.writeFileSync(path.join(out, "worker.mjs"), worker);

// what the worker loads; the version string also busts the browser cache when sources change
const manifest = {
  pyodide: version,
  packages: [...FROM_RELEASE, ...extraWheels],
  sources: "app-src.json",
  built: new Date().toISOString(),
};
fs.writeFileSync(path.join(out, "manifest.json"), JSON.stringify(manifest, null, 2));
console.log(
  `public/pyodide ready: Pyodide ${version}, ${wanted.size + extraWheels.length} wheels` +
    (fetched.length ? ` (downloaded ${fetched.join(", ")})` : "") +
    `, ${Object.keys(sources).length} Python files`,
);
