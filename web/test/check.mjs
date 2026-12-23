// Headless check of the browser engine: the same Pyodide version and the same python.<build>.zip
// as the page, run in Node. It runs the pipeline as the page does (hfo_web.pipeline_*) on a
// folder: discover, check each recording, process each one, then the run's files, written to
// OUT_DIR. They must be the same as
//   hfo-pipeline run FOLDER -o OUT -c SETTINGS   with   detect: processing: {max_whole_samples: 10000000}
// (the page's block-processing threshold), apart from the paths and times in the logs.
//
//   python3 web/build.py && cd web && npm install
//   node test/check.mjs FOLDER [OUT_DIR] [BANDS.yaml] [--edf] [--scratch DIR]
//
//   OUT_DIR      default web/check-out
//   BANDS.yaml   the bands: a settings file like configs/pipeline.yaml (its detect.bands, written
//                in it), or a YAML list of band configs (default: configs/pipeline.yaml)
//   --edf        also analyze EDF files
//   --scratch D  block processing's scratch arrays in files under D, through objects with the
//                same read/write/truncate/flush methods as the browser's OPFS sync access
//                handles (default: in memory)

import { readFileSync, readdirSync, mkdirSync, writeFileSync, openSync, readSync, writeSync,
  ftruncateSync, fsyncSync, closeSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { loadPyodide } from "pyodide";

const web = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const opt = (name) => {
  const i = args.indexOf(name);
  return i < 0 ? null : args.splice(i, 2)[1];
};
const flag = (name) => {
  const i = args.indexOf(name);
  return i >= 0 && args.splice(i, 1).length > 0;
};
const scratchDir = opt("--scratch");
const withEdf = flag("--edf");
if (!args[0]) { console.error("usage: node test/check.mjs FOLDER [OUT_DIR] [BANDS.yaml] [--edf] [--scratch DIR]"); process.exit(2); }
const inDir = resolve(args[0]);
const outDir = resolve(args[1] ?? `${web}/check-out`);
const bandsFile = args[2] ? resolve(args[2]) : `${web}/../configs/pipeline.yaml`;

const t0 = performance.now();
const py = await loadPyodide();
await py.loadPackage(["numpy", "scipy", "pyyaml"], { messageCallback: () => {} });
py.unpackArchive(new Uint8Array(readFileSync(`${web}/dist/${readdirSync(`${web}/dist`).find((f) => /^python\..*\.zip$/.test(f))}`)), "zip");
const api = py.pyimport("hfo_web");
console.log(`engine ready in ${((performance.now() - t0) / 1000).toFixed(1)} s:`,
  py.runPython("import sys, numpy, scipy; f'Python {sys.version.split()[0]}, numpy {numpy.__version__}, scipy {scipy.__version__}'"));

// File-backed stand-ins for FileSystemSyncAccessHandle.
function fileHandle(path) {
  const fd = openSync(path, "w+");
  return {
    read: (buf, { at }) => readSync(fd, buf, 0, buf.length, at),
    write: (buf, { at }) => writeSync(fd, buf, 0, buf.length, at),
    truncate: (n) => ftruncateSync(fd, n),
    flush: () => fsyncSync(fd),
    close: () => closeSync(fd),
  };
}
let scratch = null;
if (scratchDir) {
  mkdirSync(scratchDir, { recursive: true });
  scratch = {};
  for (const name of api.SCRATCH_NAMES) scratch[name] = fileHandle(`${scratchDir}/${name}.f64`);
}
// the bands: a settings file's detect.bands, or a YAML list
const yamlToJson = (text) => JSON.parse(py.runPython(`import yaml, json; json.dumps(yaml.safe_load(${JSON.stringify(text)}))`));
const bandsYaml = yamlToJson(readFileSync(bandsFile, "utf8"));
const bands = Array.isArray(bandsYaml) ? bandsYaml : bandsYaml.detect.bands;
mkdirSync(outDir, { recursive: true });

// The pipeline as the page runs it (hfo_web.pipeline_*).
{
  const t = performance.now();
  py.FS.mkdirTree("/data");
  py.FS.mount(py.FS.filesystems.NODEFS, { root: inDir }, "/data");
  const items = JSON.parse(api.pipeline_discover(JSON.stringify(["labchart", "neuralynx", ...(withEdf ? ["edf"] : [])])));
  const settings = { inputs: { edf: withEdf }, steps: { metadata: true, edf: false, detect: true },
    detect: { bands, processing: { max_whole_samples: 10_000_000 } } };
  const logs = {}, lines = [];
  const all = {};
  for (const it of items.filter((i) => i.kind)) {
    const c = JSON.parse(api.pipeline_check(it.path, it.kind));
    console.log(`check ${it.path}: ${c.error ?? c.blocks.map((b) => `${b.name} ${b.subject} ${b.duration_s} s`).join(", ")}`);
    const r = JSON.parse(api.pipeline_process(it.path, it.kind, JSON.stringify(settings),
      (m) => { const x = JSON.parse(m); if (x.step) lines.push({ type: "progress", recording: x.recording, text: x.step }); }, scratch));
    logs[it.path] = r.files.find((f) => f.path.endsWith("_log.jsonl"));
    for (const f of r.files) {
      all[f.path] = f.text;
    }
    console.log(`${it.path}: ${r.log.run.status}, ${r.files.length} files`);
  }
  const fin = JSON.parse(api.pipeline_finish(JSON.stringify(items), JSON.stringify(logs),
    JSON.stringify(settings), JSON.stringify(lines), new Date().toISOString(), "input"));
  Object.assign(all, fin.files);
  for (const [p, text] of Object.entries(all)) {
    mkdirSync(dirname(`${outDir}/${p}`), { recursive: true });
    writeFileSync(`${outDir}/${p}`, text);
  }
  console.log(`pipeline: ${JSON.stringify(fin.counts)}, ${((performance.now() - t) / 1000).toFixed(1)} s`);
}

if (scratch) for (const h of Object.values(scratch)) h.close();
