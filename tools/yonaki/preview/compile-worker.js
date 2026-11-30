import {loadPyodide} from "./pyodide/pyodide.mjs";
import {WASI, File, Directory, PreopenDirectory, ConsoleStdout, OpenFile} from "./wasi/index.js";

const root = "/yonaki";
const output = "build/preview";
let runtime;

async function response(path) {
  const result = await fetch(new URL(path, import.meta.url));
  if (!result.ok) throw new Error(`Could not load ${path} (HTTP ${result.status})`);
  return result;
}

async function initialize() {
  const wasm = async path => WebAssembly.compileStreaming(await response(path));
  const [py, source, ca65, ld65] = await Promise.all([
    loadPyodide({indexURL: new URL("./pyodide/", import.meta.url).href}),
    response("compiler.zip").then(result => result.arrayBuffer()),
    wasm("ca65.wasm"),
    wasm("ld65.wasm"),
  ]);
  py.FS.mkdir(root);
  py.unpackArchive(new Uint8Array(source), "zip", {extractDir: root});
  py.FS.chdir(root);
  py.setStdout({batched() {}});
  py.runPython(`
import json, sys, shutil
from pathlib import Path
sys.path[:0] = ['/yonaki/tools/yonaki/preview', '/yonaki/tools/yonaki']
from compiler import commands, compile_data, read_package
from romfix import finish
`);
  return {py, ca65, ld65};
}

function directory(fs, path) {
  const entries = fs.readdir(path).filter(name => name !== "." && name !== "..");
  return new Directory(new Map(entries.map(name => {
    const child = `${path}/${name}`;
    const entry = fs.isDir(fs.stat(child).mode) ? directory(fs, child) : new File(fs.readFile(child));
    return [name, entry];
  })));
}

async function runTool(module, name, args, files) {
  const lines = [];
  const wasi = new WASI([name, ...args], [], [
    new OpenFile(new File(new Uint8Array())),
    ConsoleStdout.lineBuffered(line => lines.push(line)),
    ConsoleStdout.lineBuffered(line => lines.push(line)),
    new PreopenDirectory(".", files),
  ]);
  const instance = await WebAssembly.instantiate(module, {wasi_snapshot_preview1: wasi.wasiImport});
  const exit = wasi.start(instance);
  if (exit) throw new Error(lines.join("\n") || `${name} exited with code ${exit}`);
}

let assets;

async function loadPackage(py, file) {
  if (file.size > 96 * 1024 * 1024) throw new Error("Yonaki preview package is too large.");
  const path = `${root}/package.zip`;
  py.FS.writeFile(path, new Uint8Array(await file.arrayBuffer()));
  try {
    return JSON.parse(py.runPython(`
preview_package = read_package('package.zip')
json.dumps({
    'bg': sorted(preview_package['backgrounds'].keys() | {'title', 'black', 'white', 'title_ink'}),
    'sil': sorted(preview_package['silhouettes']),
    **{kind: sorted(preview_package['audio'][key])
       for kind, key in [('bgm', 'songs'), ('se', 'sfx'), ('amb', 'amb')]}
})
`));
  } finally {
    py.FS.unlink(path);
  }
}

async function compile({scripts, endings, target}, {py, ca65, ld65}) {
  const {FS} = py;
  py.runPython(`
for path in ('draft', '${output}'):
    shutil.rmtree(path, ignore_errors=True)
Path('draft/scenario').mkdir(parents=True)
`);
  // The project resolver provides filenames from one scenario directory.
  for (const [name, data] of scripts) {
    if (!name.endsWith(".txt") || /[/\\\x00]/.test(name)) throw new Error("Invalid scenario filename.");
    FS.writeFile(`draft/scenario/${name}`, data);
  }
  if (!endings) throw new Error("Add endings.txt to the project before building a ROM.");
  FS.writeFile("draft/endings.txt", endings);
  py.globals.set("preview_target", target ?? "");
  const args = JSON.parse(py.runPython(`
labels = compile_data(preview_package, 'draft/scenario', None, '${output}')
if preview_target and preview_target not in labels:
    raise ValueError(f'Unknown scenario label *{preview_target}')
json.dumps(commands('${output}', labels.get(preview_target)))
`));
  const files = new Map([
    ["src", directory(FS, "src")],
    ["asminc", directory(FS, "asminc")],
    ["build", directory(FS, "build")],
  ]);
  await runTool(ca65, "ca65", args[0], files);
  await runTool(ld65, "ld65", args[1], files);
  const built = files.get("build").contents.get("preview").contents;
  const symbols = Object.fromEntries(new TextDecoder().decode(built.get("labels.txt").data).trim().split("\n")
    .map(line => /^al ([a-f\d]+) \.(\w+)$/i.exec(line.trim())).filter(Boolean)
    .map(([, address, name]) => [name, Number.parseInt(address, 16)]));
  if (target && symbols.preview_hit === undefined) throw new Error("Missing route marker in preview ROM.");
  FS.writeFile(`${output}/yonaki.sfc`, built.get("yonaki.sfc").data);
  py.runPython(`
rom_path = Path('${output}/yonaki.sfc')
rom_bytes = bytearray(rom_path.read_bytes())
finish(rom_bytes)
rom_path.write_bytes(rom_bytes)
del rom_bytes
`);
  const diagnostics = FS.readFile(`${output}/report.txt`, {encoding: "utf8"});
  const warnings = diagnostics.split("\n").filter(line => line.startsWith("warning: "));
  return {rom: FS.readFile(`${output}/yonaki.sfc`), symbols, warnings};
}

async function handle(data) {
  const {id, type, file} = data;
  try {
    const env = await (runtime ??= initialize().catch(error => {
      runtime = undefined;
      throw error;
    }));
    if (type === "package") {
      assets = undefined;
      assets = await loadPackage(env.py, file);
      self.postMessage({id, assets});
    } else if (type === "build") {
      if (!assets) throw new Error("Import a Yonaki preview package first.");
      const result = await compile(data, env);
      self.postMessage({id, ...result}, [result.rom.buffer]);
    }
  } catch (error) {
    // Pyodide appends the Python exception on the last nonempty line. Keep
    // all compiler diagnostics after a ValueError, but omit internal frames.
    const message = String(error.message ?? error).trim();
    const lines = message.split("\n");
    const lastFrame = lines.findLastIndex(line => /^  File /.test(line));
    const detail = lastFrame < 0 ? message : lines.slice(lastFrame + 1)
      .filter(line => !/^\s/.test(line)).join("\n").replace(/^(ValueError|BuildError): /, "");
    self.postMessage({id, error: detail || message});
  }
}

let pending = Promise.resolve();
self.onmessage = ({data}) => { pending = pending.then(() => handle(data)); };
