// Host adapter for the pinned snes-rust WASM ABI. It owns no save storage.
const fieldMs = 1000 * 714732 / 2 / 21477272;
const keys = {
  ArrowUp: 0x800, ArrowDown: 0x400, ArrowLeft: 0x200, ArrowRight: 0x100,
  KeyZ: 0x8000, KeyX: 0x80, KeyA: 0x4000, KeyS: 0x40, KeyQ: 0x20, KeyW: 0x10,
  Enter: 0x1000, ShiftLeft: 0x2000, ShiftRight: 0x2000,
};
const padMap = [0x8000, 0x80, 0x4000, 0x40, 0x20, 0x10, 0, 0, 0x2000, 0x1000, 0, 0,
  0x800, 0x400, 0x200, 0x100];
let modulePromise;

export class SnesCore {
  static async load(rom, sram) {
    const module = await (modulePromise ??= this.compile().catch(error => {
      modulePromise = undefined;
      throw error;
    }));
    const instance = await WebAssembly.instantiate(module);
    const machine = new SnesCore(instance.exports);
    machine.input(rom);
    machine.check(machine.core.prepare_rom());
    if (sram) {
      if (sram.length !== machine.core.prepared_sram_len()) throw new Error("Invalid SRAM size.");
      machine.input(sram);
    }
    machine.check(machine.core.commit_rom(Number(Boolean(sram))));
    return machine;
  }

  static async compile() {
    const response = await fetch(new URL("./snes-rust.wasm", import.meta.url));
    if (!response.ok) throw new Error(`Could not load snes-rust (HTTP ${response.status}).`);
    return WebAssembly.compileStreaming(response);
  }

  constructor(core) {
    this.core = core;
  }

  input(data) {
    const ptr = this.core.input_buffer(data.length);
    if (!ptr) throw new Error("ROM or SRAM buffer exceeds the emulator limit.");
    new Uint8Array(this.core.memory.buffer, ptr, data.length).set(data);
  }

  check(ok) {
    if (!ok) {
      const {memory, error_buffer, error_len} = this.core;
      const message = new TextDecoder().decode(new Uint8Array(memory.buffer, error_buffer(), error_len()));
      throw new Error(message || "SNES emulation failed.");
    }
  }

  step(mask = 0) {
    this.check(this.core.run_frame(mask));
  }

  peek(address) {
    return this.core.peek(address);
  }

  // These views expire on the next core call. Copy them if retaining a capture.
  video() {
    const core = this.core;
    return {
      width: core.framebuffer_width(), height: core.framebuffer_height(),
      rgba: new Uint8ClampedArray(core.memory.buffer, core.framebuffer(), core.framebuffer_len()),
    };
  }

  audio() {
    const core = this.core;
    return new Float32Array(core.memory.buffer, core.audio_buffer(), core.audio_len());
  }
}

export class SnesPlayer {
  constructor(canvas, {onField, input, onError, onAudioError}) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d", {alpha: false});
    this.onField = onField;
    this.input = input;
    this.onError = onError;
    this.onAudioError = onAudioError;
    this.held = new Set();
    this.sources = new Set();
    this.events = new AbortController();
    const {signal} = this.events;
    canvas.addEventListener("keydown", event => {
      if (!keys[event.code] || event.ctrlKey || event.metaKey || event.altKey) return;
      event.preventDefault();
      this.held.add(event.code);
    }, {signal});
    canvas.addEventListener("keyup", event => this.held.delete(event.code), {signal});
    canvas.addEventListener("blur", () => this.held.clear(), {signal});
    window.addEventListener("blur", () => this.suspend(), {signal});
    document.addEventListener("visibilitychange", () => this.suspend(), {signal});
  }

  async unlockAudio() {
    try {
      this.audioContext ??= new AudioContext();
      await this.audioContext.resume();
      if (this.audioContext.state !== "running") throw new Error("Playback is blocked by your browser.");
      this.onAudioError?.("");
    } catch (error) {
      this.onAudioError?.(`Sound unavailable. ${error.message}`);
    }
  }

  start(machine, rate = 1) {
    this.stop();
    this.machine = machine;
    this.resume(rate);
  }

  resume(rate = 1) {
    if (!this.machine || this.running) return;
    this.rate = rate;
    this.running = true;
    this.canvas.focus({preventScroll: true});
    this.raf = requestAnimationFrame(time => this.tick(time));
  }

  pause() {
    this.running = false;
    cancelAnimationFrame(this.raf);
    this.suspend();
  }

  suspend() {
    this.held.clear();
    this.last = undefined;
    this.debt = 0;
    this.flushAudio();
  }

  stop() {
    this.pause();
    this.machine = undefined;
    this.context?.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  dispose() {
    this.stop();
    this.events.abort();
    void this.audioContext?.close();
  }

  buttons() {
    if (document.activeElement !== this.canvas || !document.hasFocus()) return 0;
    let mask = 0;
    for (const key of this.held) mask |= keys[key];
    for (const pad of navigator.getGamepads?.() ?? []) {
      if (pad?.mapping !== "standard") continue;
      for (let index = 0; index < padMap.length; index++) {
        if (pad.buttons[index]?.pressed) mask |= padMap[index];
      }
      const [x, y] = pad.axes;
      if (x < -0.5) mask |= keys.ArrowLeft;
      if (x > 0.5) mask |= keys.ArrowRight;
      if (y < -0.5) mask |= keys.ArrowUp;
      if (y > 0.5) mask |= keys.ArrowDown;
    }
    return mask;
  }

  tick(time) {
    if (!this.running) return;
    try {
      if (!document.hidden) {
        const fast = this.rate > 1;
        this.debt = Math.min(fast ? 8 : 3, this.debt + (time - (this.last ?? time)) / fieldMs * this.rate);
        this.last = time;
        const deadline = performance.now() + fieldMs * 0.75;
        let drew = false;
        while (this.running && this.debt >= 1 && (!fast || !drew || performance.now() < deadline)) {
          this.debt--;
          const mask = this.input ? this.input(this.buttons()) : this.buttons();
          this.machine.step(mask);
          if (!fast) this.queueAudio(this.machine.audio());
          this.onField?.(this.machine, mask);
          drew = true;
        }
        if (drew && this.machine) this.draw();
      }
      if (this.running) this.raf = requestAnimationFrame(next => this.tick(next));
    } catch (error) {
      this.stop();
      this.onError?.(error);
    }
  }

  draw() {
    const {width, height, rgba} = this.machine.video();
    if (!width || !height) return;
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
    }
    this.context.putImageData(new ImageData(rgba, width, height), 0, 0);
  }

  flushAudio() {
    for (const source of this.sources) source.stop();
    this.sources.clear();
    this.nextAudio = 0;
  }

  queueAudio(samples) {
    const audio = this.audioContext;
    if (!samples.length || audio?.state !== "running") return;
    const buffer = audio.createBuffer(2, samples.length / 2, 32000);
    const left = buffer.getChannelData(0), right = buffer.getChannelData(1);
    for (let i = 0; i < left.length; i++) {
      left[i] = samples[i * 2];
      right[i] = samples[i * 2 + 1];
    }
    const now = audio.currentTime;
    if (this.nextAudio < now || this.nextAudio > now + 0.14) {
      this.flushAudio();
      this.nextAudio = now + 0.045;
    }
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.connect(audio.destination);
    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
    source.start(this.nextAudio);
    this.nextAudio += buffer.duration;
  }
}
