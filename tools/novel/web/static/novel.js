import init, {Editor} from "./pkg/novel_web.js";
import {BranchView, button, element} from "./graph.js";

import {YonakiPreview} from "./yonaki/rom-preview.js";

const $ = id => document.getElementById(id);
const normalized = text => text.replaceAll("\r\n", "\n").replaceAll("\r", "\n");
const editors = new Map();
let model, report, layout, commands, active, option, frame;
let previewStale = false;
let dirtyFiles = false;
let composing = false;
let timer, statusTimer;
let loading = false;

const links = new BranchView(at => jump(at), edge => selectOption(edge));

const romPreview = new YonakiPreview({
  canvas: $("rom-screen"), form: $("rom-settings"), file: $("open-preview-package"),
  label: $("rom-label"), start: $("rom-start"), pause: $("rom-pause"), stop: $("rom-stop"),
  packageName: $("rom-package"), route: $("rom-route"), audio: $("rom-audio"),
  status: $("rom-status"), warnings: $("rom-warnings"), warningText: $("rom-warning-text"),
}, () => {
  reconcile();
  if (report.diagnostics.some(diagnostic => diagnostic.code === "multiple_scenarios")) {
    throw new Error("Open one scenario directory at a time.");
  }
  return {
    scripts: report.files.map(path => [path.split("/").at(-1), model.file(path)]),
    endings: model.rom_endings(report.files[0] ?? ""),
  };
}, assets);

$("add-preview-package").onclick = () => $("open-preview-package").click();
$("rom-import").onclick = () => $("open-preview-package").click();

function notice(message, isError = false) {
  clearTimeout(statusTimer);
  $("status").textContent = String(message).replace(/^Error: /, "");
  $("status").classList.toggle("error", isError);
  $("status").hidden = false;
  if (!isError) statusTimer = setTimeout(() => $("status").hidden = true, 4000);
}

function guarded(action) {
  return async (...args) => {
    try { await action(...args); }
    catch (error) { notice(error, true); }
  };
}

function dirty() {
  return dirtyFiles || [...editors.values()].some(({input, saved}) => input.value !== saved);
}

function showDirty() {
  $("dirty").textContent = dirty() ? "Unexported changes" : "";
}

function discard() {
  return !dirty() || confirm("Replace this project and discard changes that have not been exported?");
}

window.addEventListener("beforeunload", event => {
  if (dirty()) event.preventDefault();
});

function reset(next, changed, nextReport) {
  clearTimeout(timer);
  romPreview.reset();
  model?.free();
  model = next;
  report = nextReport;
  editors.clear();
  $("editors").replaceChildren();
  active = undefined;
  option = undefined;
  frame = undefined;
  previewStale = false;
  $("screen").replaceChildren();
  $("playback").replaceChildren();
  $("playback").hidden = true;
  $("preview-source").hidden = true;
  $("cues").replaceChildren();
  $("search").value = "";
  $("search-status").textContent = "";
  dirtyFiles = changed;
  $("home").hidden = true;
  $("workspace").hidden = false;
  setView("source");
  renderReport();
  selectFile(report.files[0], false);
  showDirty();
}

function reconcile() {
  clearTimeout(timer);
  let changed = false;
  for (const [path, state] of editors) {
    if (state.input.value === state.synced) continue;
    model.update(path, state.input.value);
    state.synced = state.input.value;
    changed = true;
  }
  if (changed) {
    romPreview.invalidate();
    if (frame) {
      previewStale = true;
      $("playback").replaceChildren(element("p", "Source changed. Start the preview again."));
    }
    report = JSON.parse(model.analyze());
    renderReport();
  }
  showDirty();
}

function schedule() {
  romPreview.invalidate();
  showDirty();
  clearTimeout(timer);
  if (!composing) timer = setTimeout(guarded(reconcile), 180);
}

function editor(path) {
  if (!editors.has(path)) {
    const value = normalized(model.text(path));
    const input = element("textarea", value, {class: "script", spellcheck: "false",
      lang: "ja", wrap: "soft", "aria-label": "Scenario source"});
    input.value = value;
    input.hidden = true;
    input.addEventListener("input", schedule);
    input.addEventListener("compositionstart", () => {
      composing = true;
      clearTimeout(timer);
    });
    input.addEventListener("compositionend", () => {
      composing = false;
      schedule();
    });
    for (const event of ["click", "keyup", "select", "focus"]) input.addEventListener(event, () => {
      if (path === active && !composing) cursor();
    });
    $("editors").append(input);
    editors.set(path, {input, saved: value, synced: value});
  }
  return editors.get(path).input;
}

function selectFile(path, focus = true) {
  if (!path) return;
  const next = editor(path);
  if (active && active !== path) editors.get(active).input.hidden = true;
  next.hidden = false;
  active = path;
  $("active-path").textContent = path;
  if (focus) next.focus();
  renderNav();
  links.forFile(active);
  cursor();
}

function lineRange(input, number) {
  const lines = input.value.split("\n");
  const start = lines.slice(0, number - 1).reduce((n, text) => n + text.length + 1, 0);
  const text = lines[number - 1] ?? "";
  return {start, end: start + text.length, text};
}

function lineNumber(input) {
  return input.value.slice(0, input.selectionStart).split("\n").length;
}

function jump(at) {
  setView("source");
  selectFile(at.file);
  const input = editor(at.file);
  const {start, end} = lineRange(input, at.line);
  input.setSelectionRange(start, end);
  input.scrollTop = Math.max(0, (at.line - 4) * Number.parseFloat(getComputedStyle(input).lineHeight));
  cursor();
}

function renderNav() {
  $("files").replaceChildren(...report.files.map(file => {
    const b = button(file.split("/").at(-1), () => { setView("source"); selectFile(file); }, {title: file});
    if (file === active) b.setAttribute("aria-current", "page");
    const li = element("li");
    li.append(b);
    return li;
  }));
  const scenes = report.labels.filter(label => label.at.file === active);
  $("scenes").replaceChildren(...scenes.map(({name, at}) => {
    const li = element("li");
    li.append(button(`*${name}`, () => jump(at)));
    return li;
  }));
}

function renderReport() {
  renderNav();
  links.set(report, active);
  romPreview.labels(report.labels);
  const selected = $("entry").value;
  $("entry").replaceChildren(...report.labels.map(({name}) => element("option", `*${name}`, {value: name})));
  if (report.labels.some(label => label.name === selected)) $("entry").value = selected;
  else if (report.entries.length) $("entry").value = report.entries[0];
  const errors = report.diagnostics.filter(d => d.severity === "error").length;
  $("diagnostic-count").textContent = report.diagnostics.length ? `(${report.diagnostics.length})` : "";
  const rows = report.diagnostics.map(({at, severity, message}) => {
    const li = element("li");
    li.append(element("strong", severity === "error" ? "Error · " : "Warning · ",
      {class: severity === "error" ? "error-text" : "warning"}));
    if (report.files.includes(at.file)) li.append(button(`${at.file}:${at.line} · ${message}`, () => jump(at)));
    else li.append(document.createTextNode(`${at.file}:${at.line} · ${message}`));
    return li;
  });
  if (!rows.length) rows.push(element("li", "No diagnostics."));
  $("diagnostic-list").replaceChildren(...rows);
  $("diagnostic-count").title = `${errors} errors, ${report.diagnostics.length - errors} warnings`;
  assets();
}

function setView(next) {
  for (const name of ["source", "graph", "diagnostics"]) $(name).hidden = name !== next;
  for (const b of document.querySelectorAll("[data-view]")) b.setAttribute("aria-pressed", b.dataset.view === next);
  if (next !== "graph") $("option-edit").hidden = true;
}

function replace(input, start, end, text) {
  input.focus();
  input.setSelectionRange(start, end);
  if (!document.execCommand("insertText", false, text)) {
    input.setRangeText(text, start, end, "end");
  }
  schedule();
  cursor();
}

function cursor() {
  if (!active) return;
  const input = editor(active);
  const number = lineNumber(input);
  const {text} = lineRange(input, number);
  $("cursor-line").textContent = `Line ${number}`;
  const token = text.trimStart().match(/^@([a-z]+)\b|^\*/)?.[1] ?? (text.trimStart().startsWith("*") ? "label" : "");
  const command = ({ifnot: "if", ifg: "if", setg: "set", clr: "set", clrg: "set"})[token] ?? token;
  $("edit-command").disabled = !commands.some(item => item.name === command);
  const key = `${active}:${number}:${text}`;
  if (!$("edit-command").disabled && $("command-text").dataset.line !== key) {
    $("command").value = command;
    $("command-text").value = text.trim();
    $("command-text").dataset.line = key;
    assets();
  }
}

function assets() {
  const command = commands?.find(command => command.name === $("command").value);
  $("asset-field").hidden = !command?.asset_kind;
  if (!command?.asset_kind || !report) return;
  const names = new Set(report.assets.filter(asset => asset.kind === command.asset_kind).map(asset => asset.name));
  for (const name of romPreview.assets?.[command.asset_kind] ?? []) names.add(name);
  $("asset").replaceChildren(element("option", "Choose imported asset", {value: ""}),
    ...[...names].sort().map(name => element("option", name, {value: name})));
  $("asset").value = $("command-text").value.trim().split(/\s+/)[1] ?? "";
}

function search(direction) {
  reconcile();
  const term = $("search").value;
  if (!term) return;
  const files = $("search-all").checked ? report.files : [active];
  const found = [];
  for (const path of files) {
    const text = editors.get(path)?.input.value ?? normalized(model.text(path));
    for (let index = text.indexOf(term); index >= 0; index = text.indexOf(term, index + term.length)) {
      found.push({path, index, line: text.slice(0, index).split("\n").length});
    }
  }
  if (!found.length) { $("search-status").textContent = "No matches"; return; }
  const input = editor(active);
  const compare = item => files.indexOf(item.path) - files.indexOf(active) || item.index - input.selectionStart;
  let index = direction > 0 ? found.findIndex(item => compare(item) > 0) : found.findLastIndex(item => compare(item) < 0);
  if (index < 0) index = direction > 0 ? 0 : found.length - 1;
  const match = found[index];
  jump({file: match.path, line: match.line});
  editor(active).setSelectionRange(match.index, match.index + term.length);
  $("search-status").textContent = `${index + 1} of ${found.length} matches`;
}

function selectOption(edge) {
  option = {...edge, expect: lineRange(editor(edge.at.file), edge.at.line).text};
  $("option-text").value = edge.text;
  const counts = new Map();
  for (const label of report.labels) counts.set(label.name, (counts.get(label.name) ?? 0) + 1);
  const labels = report.labels.filter(label => counts.get(label.name) === 1);
  $("option-target").replaceChildren(...labels.map(({name}) => element("option", `*${name}`, {value: name})));
  $("option-target").value = edge.target;
  $("option-edit").hidden = false;
  $("option-text").focus();
}

function draw(frameData, action) {
  frame = frameData;
  const svg = new DOMParser().parseFromString(model.preview_svg(), "image/svg+xml");
  $("screen").replaceChildren(document.importNode(svg.documentElement, true));
  $("preview-source").hidden = !frame.at;
  const playback = $("playback");
  playback.hidden = false;
  playback.replaceChildren();
  if (frame.terminal) playback.append(element("strong", frame.terminal));
  else if (frame.question) {
    const form = element("form");
    const label = element("label", frame.question, {class: "field"});
    const input = element("input", undefined, {required: "", lang: "ja", "aria-label": "Typed answer"});
    label.append(input);
    form.append(label, element("button", "Submit answer"));
    form.addEventListener("submit", guarded(event => {
      event.preventDefault();
      action({action: "answer", text: input.value});
    }));
    playback.append(form);
  } else if (frame.options.length) {
    for (const entry of frame.options) playback.append(button(entry.text, guarded(() => action({action: "select", index: entry.index}))));
  } else playback.append(button("Continue", guarded(() => action({action: "next"})), {class: "primary"}));
  const cueLines = [
    frame.chapter,
    `Background · ${frame.background}${frame.transition ? " · " + frame.transition : ""}`,
    frame.figures.length && frame.figures.map(f => `${f.name} · ${f.color}`).join(", "),
    ...Object.entries(frame.tracks).map(([channel, value]) => `${channel.toUpperCase()} · ${value}`),
    ...frame.cues,
  ].filter(Boolean);
  $("cues").replaceChildren(...cueLines.map(text => element("p", text)));
}

function step(action) {
  if (previewStale) return;
  draw(JSON.parse(model.preview_step(JSON.stringify(action))), step);
}

function download(bytes, name, type) {
  const url = URL.createObjectURL(new Blob([bytes], {type}));
  const link = element("a", undefined, {href: url, download: name});
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

async function openFiles(input, mode) {
  if (loading || !input.files.length) return;
  loading = true;
  const files = [...input.files];
  input.value = "";
  const current = model;
  const activeScript = active;
  const next = new Editor();
  let transferred = false;
  let added = 0;
  try {
    notice("Reading local files…");
    const folder = ["folder", "assets"].includes(mode);
    const zips = files.filter(file => /\.zip$/i.test(file.name));
    if (!folder && zips.length) {
      if (files.length !== 1 || mode !== "files") throw new Error("Open one ZIP at a time.");
      if (files[0].size > 272_629_760) throw new Error("ZIP exceeds the project size limit.");
      next.load_zip(new Uint8Array(await files[0].arrayBuffer()));
    } else {
      for (const file of files) {
        const relative = file.webkitRelativePath;
        let path = relative ? relative.slice(relative.indexOf("/") + 1) : file.name;
        if (mode === "assets" && /^(bg|sil)\//.test(relative)) path = relative;
        const accepted = mode === "assets" ? next.accepts_artwork(path) : next.accepts(path);
        if (!accepted) continue;
        if (mode === "attach") path = Editor.attachment_path(path, activeScript);
        if (file.size > 32 * 1024 * 1024) throw new Error(`${path} exceeds the file size limit.`);
        next.add_file(path, new Uint8Array(await file.arrayBuffer()));
        added++;
      }
    }
    const attached = ["attach", "assets"].includes(mode);
    if (attached) {
      if (!added) throw new Error("No supported files were found.");
      if (model !== current) throw new Error("The project changed while reading files. Add them again.");
      reconcile();
      model.merge(next);
      romPreview.invalidate();
      dirtyFiles = true;
      previewStale = Boolean(frame);
      if (previewStale) $("playback").replaceChildren(element("p", "Project changed. Start the preview again."));
      report = JSON.parse(model.analyze());
      renderReport();
      showDirty();
      notice("Files added.");
    } else {
      const nextReport = JSON.parse(next.analyze());
      if (!nextReport.files.length) throw new Error("No scenario .txt files were found.");
      for (const path of nextReport.files) next.text(path);
      // Reading files can take time. Recheck when the new project is ready to replace the current one.
      if (!discard()) return;
      reset(next, false, nextReport);
      transferred = true;
      notice(`Opened ${nextReport.files.length} scenario file(s).`);
    }
  } finally {
    if (!transferred) next.free();
    loading = false;
  }
}

await guarded(async () => {
  await init();
  const sample = new Editor();
  const [format, settings, options] = JSON.parse(sample.config());
  sample.free();
  layout = settings;
  commands = options;
  $("format").textContent = format;
  $("command").replaceChildren(...commands.map(command => element("option", command.name, {value: command.name, title: command.syntax})));
  $("command-text").value = commands[0].template.replaceAll("\n", "\\n");
  for (const [index, name] of layout.default_names.entries()) {
    const label = element("label", `Name ${index + 1}`, {class: "field"});
    const field = element("input", undefined, {lang: "ja", id: `name-${index}`, maxlength: layout.name_max, required: ""});
    field.value = name;
    label.append(field);
    $("names").append(label);
  }
  for (const b of document.querySelectorAll("[data-new]")) {
    b.disabled = false;
    b.addEventListener("click", guarded(() => {
      if (!discard()) return;
      const next = new Editor();
      next.new_project();
      reset(next, true, JSON.parse(next.analyze()));
    }));
  }
  for (const b of document.querySelectorAll("[data-open]")) {
    b.disabled = false;
    b.addEventListener("click", () => {
      if (!loading) $("open-" + b.dataset.open).click();
      b.closest("details")?.removeAttribute("open");
    });
  }
  for (const mode of ["files", "folder", "attach", "assets"]) {
    $("open-" + mode).addEventListener("change", guarded(event => openFiles(event.target, mode)));
  }
  for (const b of document.querySelectorAll("[data-view]")) {
    b.addEventListener("click", guarded(() => {
      reconcile();
      setView(b.dataset.view);
      if (active && b.dataset.view === "graph") {
        const line = lineNumber(editor(active));
        const scene = report.graph.scenes.findLast(scene => scene.at.file === active && scene.at.line <= line);
        if (scene) links.focus(scene.id);
      }
    }));
  }
  $("search").addEventListener("input", () => $("search-status").textContent = "");
  $("search").addEventListener("keydown", guarded(event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      search(event.shiftKey ? -1 : 1);
    }
  }));
  $("find-next").onclick = guarded(() => search(1));
  $("find-previous").onclick = guarded(() => search(-1));
  for (const op of ["undo", "redo"]) $(op).onclick = () => {
    editor(active).focus();
    document.execCommand(op);
    schedule();
  };
  $("command").onchange = () => {
    const command = commands.find(command => command.name === $("command").value);
    $("command-text").value = command.template.replaceAll("\n", "\\n");
    $("command-text").title = command.syntax;
    assets();
  };
  $("asset").onchange = () => {
    const name = $("asset").value;
    if (name) $("command-text").value = $("command-text").value.replace(/^(@\w+) +\S+/, `$1 ${name}`);
  };
  $("insert-command").onclick = () => {
    const input = editor(active);
    const {end} = lineRange(input, lineNumber(input));
    const text = $("command-text").value.trim();
    const script = text.replaceAll("\\n", "\n");
    if (script) replace(input, end, end, "\n" + script + (end === input.value.length ? "\n" : ""));
  };
  $("edit-command").onclick = guarded(() => {
    const input = editor(active);
    const {start, end, text} = lineRange(input, lineNumber(input));
    const next = $("command-text").value.trim();
    if (next.includes("\\n")) throw new Error("Use Insert below for a multi-line command.");
    if (next) replace(input, start, end, text.match(/^\s*/)[0] + next);
  });
  $("cancel-option").onclick = () => { option = undefined; $("option-edit").hidden = true; };
  $("option-edit").onsubmit = guarded(event => {
    event.preventDefault();
    if (!option) return;
    reconcile();
    const {at} = option;
    const input = editor(at.file);
    const {start, end} = lineRange(input, at.line);
    model.edit(JSON.stringify({op: "edit_option", at, expect: option.expect, text: $("option-text").value, target: $("option-target").value}));
    const revised = normalized(model.text(at.file)).split("\n")[at.line - 1];
    setView("source");
    selectFile(at.file);
    replace(input, start, end, revised);
    option = undefined;
    reconcile();
  });
  $("preview-settings").onsubmit = guarded(event => {
    event.preventDefault();
    reconcile();
    const names = layout.default_names.map((_, index) => $("name-" + index).value);
    const globals = $("globals").value.split(/\s+/).filter(Boolean);
    const entry = $("entry").value || null;
    const first = JSON.parse(model.preview_start(JSON.stringify({entry, names, globals})));
    previewStale = false;
    draw(first, step);
  });
  $("preview-source").onclick = () => { if (frame?.at && !previewStale) jump(frame.at); };
  $("export-zip").onclick = guarded(() => {
    reconcile();
    download(model.export_zip(), "scenario-project.zip", "application/zip");
    for (const state of editors.values()) state.saved = state.input.value;
    dirtyFiles = false;
    showDirty();
    notice("Exported a project ZIP.");
  });
  $("export-file").onclick = guarded(() => {
    reconcile();
    download(model.file(active), active.split("/").at(-1), "text/plain;charset=utf-8");
    editors.get(active).saved = editor(active).value;
    showDirty();
    notice("Downloaded a copy of the active script.");
  });
})();
