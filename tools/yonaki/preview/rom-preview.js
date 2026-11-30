import {SnesCore, SnesPlayer} from "../emulator.js";

const replayRate = 4;

export class RomCompiler {
  constructor() {
    this.sequence = 0;
    this.pending = new Map();
  }

  request(type, payload) {
    if (!this.worker) {
      this.worker = new Worker(new URL("./compile-worker.js", import.meta.url), {type: "module"});
      this.worker.onmessage = ({data}) => {
        const pending = this.pending.get(data.id);
        this.pending.delete(data.id);
        if (data.error) pending?.reject(new Error(data.error));
        else pending?.resolve(data);
      };
      this.worker.onerror = event => {
        const message = event.message || "The Yonaki compiler worker could not load.";
        for (const {reject} of this.pending.values()) reject(new Error(message));
        this.pending.clear();
        this.worker.terminate();
        this.worker = undefined;
      };
    }
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      this.pending.set(id, {resolve, reject});
      this.worker.postMessage({id, type, ...payload});
    });
  }
}

export class YonakiPreview {
  constructor(ui, sources, onAssets) {
    this.ui = ui;
    this.sources = sources;
    this.onAssets = onAssets;
    this.compiler = new RomCompiler();
    this.generation = 0;
    this.player = new SnesPlayer(ui.canvas, {
      input: mask => this.replay ? this.replay.route.runs[this.replay.run].mask : mask,
      onField: (machine, mask) => this.field(machine, mask),
      onError: error => this.stop(error.message, true),
      onAudioError: message => this.ui.audio.textContent = message,
    });
    ui.form.onsubmit = event => {
      event.preventDefault();
      void this.start();
    };
    ui.file.onchange = () => {
      const file = ui.file.files[0];
      ui.file.value = "";
      if (file) void this.import(file);
    };
    ui.label.onchange = () => {
      if (this.run) this.stop("Build again for the selected label.");
      this.controls();
    };
    ui.pause.onclick = () => this.pause();
    ui.stop.onclick = () => this.stop("Stopped.");
    this.controls();
  }

  async import(file) {
    this.route = undefined;
    this.stop("Reading the local preview package…");
    const token = this.packageToken = Symbol();
    this.assets = undefined;
    this.ui.packageName.textContent = "";
    this.onAssets();
    this.controls();
    try {
      const {assets} = await this.compiler.request("package", {file});
      if (this.packageToken !== token) return;
      this.assets = assets;
      this.ui.packageName.textContent = file.name;
      this.status("Preview package ready.");
      this.onAssets();
    } catch (error) {
      if (this.packageToken === token) this.status(error.message, true);
    } finally {
      this.controls();
    }
  }

  labels(labels) {
    const title = new Option("Power on", "");
    const selected = this.ui.label.value;
    this.ui.label.replaceChildren(title, ...labels.map(({name}) => new Option(`*${name}`, name)));
    if (labels.some(({name}) => name === selected)) this.ui.label.value = selected;
    this.controls();
  }

  controls() {
    const {label, start, pause, stop, route} = this.ui;
    start.disabled = !this.assets || this.run === "building" || (Boolean(label.value) && !this.route?.length);
    pause.disabled = !this.player.machine;
    pause.textContent = this.player.machine && !this.player.running ? "Resume" : "Pause";
    stop.disabled = !this.run;
    const length = this.route?.length ?? 0;
    route.textContent = label.value
      ? (length ? `Replay ${length} recorded fields from power-on.` : "Play from power-on first to record a route.")
      : "Play from power-on to record the controller route.";
  }

  status(message, error = false) {
    this.ui.status.textContent = message;
    this.ui.status.classList.toggle("error-text", error);
  }

  stop(message, error = false) {
    this.generation++;
    this.player.stop();
    this.replay = undefined;
    this.run = undefined;
    this.ui.warnings.hidden = true;
    if (message) this.status(message, error);
    this.controls();
  }

  invalidate() {
    if (this.run) this.stop("Project changed. Build and run again.");
  }

  reset() {
    this.route = undefined;
    this.stop(this.assets ? "Build and run this project with the imported package." : "Import a local Yonaki preview package.");
  }

  async start() {
    if (this.ui.start.disabled) return;
    // Request audio under the Build and run gesture before the worker starts.
    void this.player.unlockAudio();
    this.stop();
    const target = this.ui.label.value || null;
    const route = target ? this.route : null;
    const token = this.generation;
    const started = performance.now();
    try {
      const sources = this.sources();
      this.run = "building";
      this.status("Building Yonaki ROM…");
      this.controls();
      const {rom, symbols, warnings} = await this.compiler.request("build", {...sources, target});
      if (this.generation !== token) return;
      const machine = await SnesCore.load(rom);
      if (this.generation !== token) return;
      if (target) {
        this.replay = {target, route, run: 0, remaining: route.runs[0].count, marker: symbols.preview_hit};
      } else {
        this.route = {length: 0, runs: []};
      }
      this.run = "playing";
      this.player.start(machine, target ? replayRate : 1);
      this.ui.warnings.hidden = !warnings.length;
      this.ui.warningText.textContent = warnings.join("\n");
      this.status(target ? `Replaying recorded route to *${target}…`
        : `Running current edits. Built in ${Math.round(performance.now() - started)} ms.`);
      this.controls();
    } catch (error) {
      if (this.generation === token) this.stop(error.message, true);
    }
  }

  pause() {
    if (this.player.running) {
      this.player.pause();
      this.status("Paused.");
    } else {
      void this.player.unlockAudio();
      this.player.resume(this.replay ? replayRate : 1);
      this.status(this.replay ? `Replaying recorded route to *${this.replay.target}…` : "Running current edits.");
    }
    this.controls();
  }

  field(machine, mask) {
    const replay = this.replay;
    if (replay) {
      if (machine.peek(replay.marker)) {
        this.replay = undefined;
        this.run = "label";
        this.player.pause();
        this.status(`Reached *${replay.target} on the recorded route. Resume to continue.`);
        this.controls();
      } else if (--replay.remaining === 0) {
        const next = replay.route.runs[++replay.run];
        if (next) replay.remaining = next.count;
        else this.stop(`The recorded route did not reach *${replay.target}. Record a route through this label in the current build.`, true);
      }
    } else if (this.run === "playing") {
      const last = this.route.runs.at(-1);
      if (last?.mask === mask) last.count++;
      else this.route.runs.push({mask, count: 1});
      this.route.length++;
    }
  }
}
