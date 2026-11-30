import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile, writeFile} from "node:fs/promises";
import {join} from "node:path";
import {createRequire} from "node:module";

const require = createRequire(new URL("../../studio/web/tests/package.json", import.meta.url));
const {chromium} = require("playwright");

const hash = bytes => createHash("sha256").update(bytes).digest("hex");

function referenceAudio(bytes, fields) {
  const samples = bytes.length / 2;
  const energy = (start, end) => {
    let total = 0;
    for (let sample = start; sample < end; sample++) total += (bytes.readInt16LE(2 * sample) / 32768) ** 2;
    return total;
  };
  return Array.from({length: fields}, (_, index) => {
    const start = Math.floor(index * samples / fields / 2) * 2;
    const end = Math.floor((index + 1) * samples / fields / 2) * 2;
    return energy(start, end) / (end - start);
  });
}

function rms(energies) {
  return Math.sqrt(energies.reduce((sum, value) => sum + value, 0) / energies.length);
}

function compareAudioEnvelope(wasm, reference) {
  const correlations = [-2, -1, 0, 1, 2].map(lag => {
    let xx = 0, yy = 0, xy = 0;
    for (let i = 2; i < wasm.length - 2; i++) {
      xx += wasm[i];
      yy += reference[i + lag];
      xy += Math.sqrt(wasm[i] * reference[i + lag]);
    }
    return {lag, score: xy / Math.sqrt(xx * yy)};
  });
  return correlations.reduce((best, item) => item.score > best.score ? item : best);
}

function compareFrame(wasm, reference) {
  assert.equal(wasm.length, reference.length);
  let different = 0, total = 0, max = 0;
  for (let index = 0; index < reference.length; index++) {
    const delta = Math.abs((wasm[index] >> 3) - (reference[index] >> 3));
    different += Number(delta !== 0);
    total += delta;
    max = Math.max(max, delta);
  }
  return {different, mean: total / reference.length, max};
}

export async function romBrowser(base, fixture) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(20_000);
    const failures = [], offOrigin = [];
    page.on("pageerror", error => failures.push(error.message));
    page.on("request", request => {
      if (!request.url().startsWith(base.href)) offOrigin.push(new URL(request.url()).origin);
    });
    await page.goto(new URL("novel/", base).href);
    const pkg = join(fixture, "fixture.yonaki-preview.zip");
    const original = join(fixture, "original");
    const edited = join(fixture, "edited");
    const report = {};
    const traces = {};
    for (const folder of [original, edited]) {
      const kind = folder === original ? "original" : "edited";
      const trace = JSON.parse(await readFile(join(folder, "trace.json")));
      const input = {
        script: await readFile(join(folder, "project/scenario/01.txt"), "utf8"),
        endings: await readFile(join(folder, "project/endings.txt"), "utf8"),
        package: (await readFile(pkg)).toString("base64"),
        trace,
      };
      const built = await page.evaluate(async ({script, endings, package: packed, trace}) => {
        const {RomCompiler} = await import("./yonaki/rom-preview.js");
        const {SnesCore} = await import("./emulator.js");
        const compiler = window.testCompiler ??= new RomCompiler();
        const encode = text => new TextEncoder().encode(text);
        const request = {scripts: [["01.txt", encode(script)]], endings: encode(endings)};
        if (!window.testPackage) {
          const start = performance.now();
          await compiler.request("package", {file: new File([Uint8Array.fromBase64(packed)], "fixture.zip")});
          window.testPackage = performance.now() - start;
        }
        const started = performance.now();
        const {rom, symbols} = await compiler.request("build", request);
        const machine = await SnesCore.load(rom);
        const buildMs = performance.now() - started;
        const word = (machine, name, addresses = symbols) => {
          const address = addresses[name];
          if (address === undefined) throw new Error(`Missing emulator check address ${name}`);
          return machine.peek(address) | machine.peek(address + 1) << 8;
        };
        const raw = (machine, name, length, addresses) =>
          Array.from({length}, (_, index) => machine.peek(addresses[name] + index));
        const energies = [], moments = {}, timeline = {};
        let cue, samples = 0;
        for (const [index, mask] of trace.masks.entries()) {
          machine.step(mask);
          const pcm = machine.audio();
          samples += pcm.length;
          energies.push(pcm.reduce((sum, value) => sum + value * value, 0) / pcm.length);
          const state = word(machine, "ui_state");
          if (state === 1 && word(machine, "bright") === 15) timeline.title ??= index + 1;
          if (word(machine, "music_cur") === trace.musicNumber) timeline.music ??= index + 1;
          if (state === 4) timeline.choice ??= index + 1;
          if (cue === undefined && word(machine, "snd_last") === trace.cueNumber) cue = index + 1;
          for (const [name, moment] of Object.entries(trace.moments)) {
            if (moment.frame !== index + 1) continue;
            const {width, height, rgba} = machine.video();
            const rgb = new Uint8Array(width * height * 3);
            for (let i = 0; i < width * height; i++) rgb.set(rgba.subarray(i * 4, i * 4 + 3), i * 3);
            const state = Object.fromEntries(Object.keys(moment.state).map(name => [name, word(machine, name)]));
            moments[name] = {width, height, rgb: rgb.toBase64(), state, names: raw(machine, "names", 20, symbols)};
          }
        }

        const breakpoint = await compiler.request("build", {...request, target: "review"});
        const replay = await SnesCore.load(breakpoint.rom);
        let hit;
        for (const [index, mask] of trace.masks.entries()) {
          replay.step(mask);
          if (!replay.peek(breakpoint.symbols.preview_hit)) continue;
          const incoming = Object.fromEntries(["pic_cur", "sil_key", "sil_id", "music_cur", "gflags", "lflags", "names"]
            .map(name => [name, word(replay, name, breakpoint.symbols)]));
          hit = {field: index + 1, incoming, names: raw(replay, "names", 20, breakpoint.symbols)};
          break;
        }
        const digest = async bytes => new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)).toHex();
        return {digest: await digest(rom), markerDigest: await digest(breakpoint.rom), buildMs,
          packageMs: window.testPackage, symbols, moments, timeline, cue, samples, energies, hit};
      }, input);
      traces[kind] = {trace, built};

      const expectedRom = await readFile(join(folder, "yonaki.sfc"));
      assert.equal(built.digest, hash(expectedRom), `${kind} browser vs native compiler`);
      assert.equal(built.markerDigest, hash(await readFile(join(folder, "marker.sfc"))), "preview marker ROM");
      const nativePcm = await readFile(join(folder, "audio.s16le"));
      const refEnergies = referenceAudio(nativePcm, trace.masks.length);
      const cueWindow = (energies, frame) => energies.slice(frame - 1, frame + 29);
      const audio = {
        wasmSamples: built.samples,
        referenceSamples: nativePcm.length / 2,
        wasmRms: rms(built.energies),
        referenceRms: rms(refEnergies),
        wasmCueRms: rms(cueWindow(built.energies, built.cue)),
        referenceCueRms: rms(cueWindow(refEnergies, trace.cue)),
        wasmCueField: built.cue,
        referenceCueField: trace.cue,
        envelope: compareAudioEnvelope(built.energies, refEnergies),
      };
      const frames = {};
      for (const [name, moment] of Object.entries(built.moments)) {
        assert.deepEqual([moment.width, moment.height], [256, 224]);
        const reference = await readFile(join(folder, `${name}.rgb`));
        frames[name] = compareFrame(Buffer.from(moment.rgb, "base64"), reference);
      }
      const fieldOffsets = Object.fromEntries(Object.entries(trace.timeline)
        .map(([name, field]) => [name, built.timeline[name] - field]));
      report[kind] = {buildMs: Math.round(built.buildMs), packageMs: Math.round(built.packageMs),
        frames, audio, fieldOffsets, hit: built.hit};
      console.log(`Yonaki ${kind} reference comparison ${JSON.stringify(report[kind])}`);

      for (const [name, expected] of Object.entries(trace.moments)) {
        assert.deepEqual(built.moments[name].state, expected.state, `${kind} ${name} state`);
        assert.deepEqual(built.moments[name].names, expected.names, `${kind} ${name} names`);
        assert.equal(frames[name].different, 0, `${kind} ${name} RGB555 frame`);
      }
      assert(Object.values(fieldOffsets).every(offset => Math.abs(offset) <= 2), "title, music and choice timing");
      assert(audio.envelope.score > 0.97, "native PCM envelope similarity");
      assert(Math.abs(audio.wasmCueField - audio.referenceCueField) <= 2, "SPC cue timing in guest fields");
      assert(Math.abs(audio.wasmSamples / audio.referenceSamples - 1) < 0.005, "native stereo sample count");
      for (const [actual, expected] of [[audio.wasmRms, audio.referenceRms], [audio.wasmCueRms, audio.referenceCueRms]]) {
        assert(actual > 0.001 && expected > 0.001 && Math.abs(actual / expected - 1) < 0.05, "native PCM level");
      }
      assert(built.hit && Math.abs(built.hit.field - trace.cue) <= 3, "label reached on the recorded route");
      assert.deepEqual(built.hit.names, trace.moments.choice.names, "replayed character names");
      for (const [name, value] of Object.entries(built.hit.incoming)) assert.equal(value, trace.moments.choice.state[name], name);
    }
    assert.notEqual(traces.original.built.moments.choice.rgb, traces.edited.built.moments.choice.rgb);
    assert.notEqual(traces.original.built.moments.paragraph.rgb, traces.edited.built.moments.paragraph.rgb);
    assert.notEqual(traces.original.trace.cueNumber, traces.edited.trace.cueNumber);

    report.editor = await editorLoop(page, pkg, original, edited, traces);
    assert.deepEqual(failures, []);
    assert.deepEqual(offOrigin, []);
    await writeFile(join(fixture, "browser-results.json"), JSON.stringify(report, null, 2) + "\n");
    console.log(`Yonaki editor ROM loop ${JSON.stringify(report.editor)}`);
  } finally {
    await browser.close();
  }
}

async function editorLoop(page, pkg, original, edited, traces) {
  // Observe real emulator fields and Web Audio buffers while driving production UI input.
  await page.evaluate(async () => {
    const {SnesCore} = await import("./emulator.js");
    const step = SnesCore.prototype.step;
    const audioStart = AudioBufferSourceNode.prototype.start;
    window.romTest = {fields: 0, masks: [], audible: 0};
    SnesCore.prototype.step = function (mask) {
      step.call(this, mask);
      window.romTest.machine = this;
      window.romTest.fields++;
      window.romTest.masks.push(mask);
    };
    AudioBufferSourceNode.prototype.start = function (...args) {
      if (this.buffer?.getChannelData(0).some(sample => Math.abs(sample) > .001)) window.romTest.audible++;
      return audioStart.apply(this, args);
    };
    window.testPad = {mapping: "standard", buttons: Array.from({length: 16}, () => ({pressed: false})), axes: [0, 0]};
    Object.defineProperty(navigator, "getGamepads", {value: () => [window.testPad]});
  });
  await page.locator("#open-folder").setInputFiles(join(original, "project"));
  const source = page.getByRole("textbox", {name: "Scenario source"});
  await source.waitFor();
  await page.locator("#open-preview-package").setInputFiles(pkg);
  const status = page.locator("#rom-status");
  await status.getByText("Preview package ready.", {exact: true}).waitFor();
  const start = page.getByRole("button", {name: "Build & run", exact: true});
  const screen = page.getByLabel("SNES screen and controller input");
  const {symbols} = traces.original.built;
  const untilWord = (name, value) => page.waitForFunction(({address, value}) => {
    const m = window.romTest.machine;
    return m && [value].flat().includes(m.peek(address) | m.peek(address + 1) << 8);
  }, {address: symbols[name], value});
  const fields = () => page.evaluate(() => window.romTest.fields);
  const waitFields = async count => page.waitForFunction(count => window.romTest.fields >= count, await fields() + count);
  const tap = async key => {
    await page.keyboard.down(key);
    await waitFields(3);
    await page.keyboard.up(key);
    await waitFields(3);
  };
  await start.click();
  await status.getByText(/Running current edits/).waitFor();
  await untilWord("ui_state", 1);
  await untilWord("bright", 15);
  await waitFields(4);
  await tap("x");
  await untilWord("ui_state", 6);
  await waitFields(12);
  await tap("x");
  await untilWord("ui_state", 13);
  await waitFields(12);
  await tap("x");
  // Let the paragraph finish, then confirm to advance to both visible choices.
  await untilWord("ui_state", [3, 4]);
  if ((await page.evaluate(address => window.romTest.machine.peek(address), symbols.ui_state)) === 3) await tap("x");
  await untilWord("ui_state", 4);
  await page.evaluate(() => window.testPad.buttons[13].pressed = true);
  await waitFields(3);
  await page.evaluate(() => window.testPad.buttons[13].pressed = false);
  await untilWord("opt_sel", 1);
  await tap("x");
  await untilWord("snd_last", traces.original.trace.cueNumber);
  await page.getByRole("button", {name: "Pause", exact: true}).click();
  const paused = await fields();
  await page.waitForTimeout(150);
  assert.equal(await fields(), paused);
  assert(await page.evaluate(() => window.romTest.audible > 0));
  assert(await page.evaluate(() => window.romTest.masks.some(mask => mask & 0x400)));
  const editedScript = await readFile(join(edited, "project/scenario/01.txt"), "utf8");
  assert.notEqual(await source.inputValue(), editedScript);
  await source.fill(editedScript);
  await status.getByText("Project changed. Build and run again.", {exact: true}).waitFor();
  await page.getByLabel("Launch from").selectOption("review");
  await start.click();
  await status.getByText("Reached *review on the recorded route. Resume to continue.", {exact: true}).waitFor();
  await page.getByRole("button", {name: "Resume", exact: true}).click();
  await untilWord("snd_last", traces.edited.trace.cueNumber);
  await untilWord("cur_text", 1);
  // No drawn image or audio continues after Stop, and a bad command clears the old ROM.
  await page.getByRole("button", {name: "Stop", exact: true}).click();
  assert.equal(await screen.evaluate(canvas => canvas.getContext("2d").getImageData(128, 112, 1, 1).data.slice(0, 3).some(x => x)), false);
  await source.fill(editedScript.replace("@se clock3", "@se invalid_cue"));
  await start.click();
  await status.getByText(/invalid_cue/).waitFor();
  assert(await page.locator("#rom-pause").isDisabled());
  return {recordedFields: paused, audible: true, keyboard: true, gamepad: true, label: "review", buildError: true};
}
