# Yonaki ROM preview implementation

## Build pipeline

Yonaki's production compiler chooses glyph codes by frequency, keeps text for each supported name length, lays out the script and resume pointers in LoROM banks, and emits constants used directly by the 65816 engine. A script-only patch against a fixed ROM would have to reserve space for these tables and constrain which characters, commands, endings, and assets a draft could add. Rebuilding the cartridge preserves the existing script format and engine behavior.

The local package stores the title and ending graphics, basic and tinted photos, staged and standing masks, and the compiled SPC program and cue tables. The exporter uses the same asset converters as production. Photo conversion, masks, and sound bank generation happen once on the native toolchain. The browser compiler uses the prepared data for the expensive asset steps and still runs Yonaki's Python parser, production text encoder, font packing, script-bank allocation, picture and sound tables, and header and checksum routines. It runs the same V2.19 ca65 and ld65 source through WASI. Pyodide and the compiler run in a dedicated worker without a disk mount. Each request works with the current editor files and a data-only package in virtual memory.

The ordinary review build's SRAM debug entry sets the script pointer at new game, with clean flags and whatever the script sets at the destination. The browser instead runs the captured pad stream from power-on. A separate `PREVIEW_TARGET` assembler definition adds a one-shot marker and a paced wait before dispatching the target opcode. The host reads the marker through the emulator's read-only memory interface and pauses at the end of that field. That gives the game one ordinary frame boundary at the marker. Production builds and power-on previews omit the marker code entirely.

## Shared emulator interface

`tools/emulator/emulator.js` adapts the pinned snes-rust WebAssembly ABI. Place it next to `snes-rust.wasm` on a static origin that serves the WASM MIME type.

- `SnesCore.load(rom, sram?)` constructs an isolated machine from `Uint8Array` inputs. Each call starts a new core instance.
- `step(mask)` emulates one NTSC field with the SNES 16-bit controller mask. `video()` returns the RGBA buffer and geometry, `audio()` returns interleaved stereo float samples at 32 kHz, and `peek(address)` reads guest memory without side effects. Copy buffer views before advancing again.
- `SnesPlayer(canvas, options)` schedules fields, draws the frame, and queues audio. Call `unlockAudio()` during a user gesture, then use `start(machine, rate = 1)`, `pause()`, `resume(rate = 1)`, `stop()`, or `dispose()`. `input(mask)` can replace the current keyboard and standard-gamepad input. `onField(machine, mask)` observes a completed field. `onError` and `onAudioError` report failures. Callers own canvas styling, ROM compilation, and any save UI.

The emulator dependency is snes-rust at `38ef45d487aac56ccdf4c581360d3cda2aca5931`. The MIT license covers the emulator, while game materials retain their existing terms. The core accepts NTSC LoROM, HiROM and SPC7110 without RTC. Its documentation lists unsupported PAL, ExLoROM, ExHiROM, other enhancement chips, and unresolved PPU timing and geometry cases. The editor's verified use is the Yonaki NTSC LoROM build, with a 256 × 224 viewport using an 8:7 pixel aspect ratio. Replay emulates each recorded field in order at up to 4× wall-clock speed with audio muted. It stops at the first visit to the selected label, and Resume restores normal speed and audio. Browser audio performance depends on keeping up with the core's real-time field budget. [Pinned emulator documentation](https://github.com/takahirox/snes-rust/tree/38ef45d487aac56ccdf4c581360d3cda2aca5931)

## Reproducible checks

From the repository root, bootstrap the pinned native tools with `python3 tools/bootstrap.py --with-emulator` and install the Playwright dependency as described in the [editor README](README.md). The combined test builds and serves the public artifact under `/snes-roms/`. To keep a separate set of reference captures and the browser report, run the fixture and browser entry points again with a new directory under `build/`.

```sh
tools/novel/check.sh "$PWD/build/checked-pages"
python3 -I tools/novel/tests/rom-fixture.py build/rom-reference
node tools/novel/tests/browser.mjs build/checked-pages \
  tools/novel/target/debug/sfc-novel build/rom-reference
```

The controlled fixture has two routes into a review label. Headless Chromium follows the route with a photo, silhouette, music, local and global flags, then edits the option text, a paragraph, and the sound command. It rebuilds and replays through the same route, resumes from the label, and checks the new sound command. It also checks keyboard and gamepad input, a nonzero Web Audio buffer, pause, stop, stale-ROM invalidation, and a compiler error. Native captures come from the pinned Snes9x 1.63 libretro core running equivalent production compiler output. Captures and fixture packages stay under `build/`.

| Comparison | Observed | Test tolerance |
| --- | --- | --- |
| Unmodified and edited ROMs | Both browser builds byte-identical to native production builds. Marker builds byte-identical to the marked native CLI builds. | Exact bytes |
| Choice and paragraph frames | All four captures matched after reducing host RGB to the original 5-bit channels. Choice, script, scene, names, and flag state matched. | Zero changed RGB555 channels and exact guest state |
| Title, music, choice and sound command | Title and music started on the same field. Choice and sound command were observed one field later in snes-rust. | Within two fields |
| Native stereo PCM | Sample counts differed by about 0.10%. Whole-route and 30-field cue-window RMS differed by less than 1%. Field RMS envelope similarity was 0.995 and 0.993 at zero lag. | 0.5% sample count difference, 5% RMS difference, and envelope cosine similarity above 0.97 within two fields |

The sample counts are consistent with snes-rust delivering 32,000 Hz PCM and the pinned Snes9x libretro frontend using 32,040 Hz. The field traces locate the timing difference by choice presentation, after matching at title and music start. The captures verify stable frames and near-matching audio levels and timing for these paths. Waveform phase, exact sub-field timing, and broad hardware compatibility are outside the comparison.

On the local Apple Silicon host with loopback serving, a cold runtime and controlled-package import took about 0.72 s. A warm controlled edit took 0.11–0.17 s from build request to cartridge load. Three full 11-script Yonaki builds took 3.42–3.47 s through the first emulated field, after a 0.76 s cold runtime and package import. The 3 MiB full browser builds, local packaged build, ordinary build, and checked-in release all matched SHA-256 `70a77ccbd78e3c692c40983a352285a66712ffe01cb67007976cbe2418119538`.
