# SFC Novel Editor

The Novel Editor is a local-first authoring tool for sound novel scripts. The browser and native CLI share a Rust scenario model, source edits, diagnostics, branch graph, and structural preview. The [Yonaki adapter](../yonaki/novel-format) implements the first supported format using the [scenario grammar](../../docs/yonaki/DESIGN.md#7-script-format-datayonakiscenariotxt) and [engine layout](../../docs/yonaki/ENGINE.md#screen). The core has no dependency on Yonaki. The CLI and web application select the adapter at their entry points.

## Open and edit

1. Start with **Open files or ZIP**, **Open folder**, or **New project**. Open a folder such as `data/yonaki` to load its `scenario/*.txt` and `endings.txt` together. You can also open loose UTF-8 scripts. The adapter treats a scenario directory as a single program in filename order, so keep chapters together to resolve cross-file labels.
2. Use the file and scene lists, project search, and undo/redo to edit in the native text area. Japanese IME composition stays active while analysis updates after composition completes. The command controls insert existing commands or replace a command on the current line. Choose the matching syntax and an imported asset when applicable.
3. Open **Branches** to see scene blocks and their outgoing paths, including conditional jumps, inline choices, typed answers and defaults, fallthrough, endings, and loops. Filter by chapter or file. Use **Source** on an edge to see its line, or **Edit option** to change its text and target while retaining conditions and spacing. **Diagnostics** links to script locations.
4. Use **SNES ROM preview** to play your current edits in the game, or open **Structural preview** to inspect branches without a cartridge build.
5. **Download script** writes a copy of the active file. **Export ZIP** writes the project paths and included assets to a new archive. Opening another project warns about unexported edits. Importing a file with an existing project path fails instead of replacing it.

For artwork in the structural preview, use **Add files → Asset folder** with a directory containing `bg/` and `sil/` images. For Yonaki this can be `assets/yonaki/src`. The adapter matches file stems to command arguments and accepts PNG, JPEG, or WebP for structural preview. The Yonaki compiler expects PNGs in its usual asset paths. To populate sound pickers and validate sound cue names, load a local `novel-assets.json` with `bgm`, `se`, and `amb` arrays. Generate that catalog from the installed game tools.

```sh
python3 tools/yonaki/novel-format/generate_metadata.py --audio > /tmp/novel-assets.json
```

The editor keeps source comments, whitespace, line endings on unchanged lines, and unsupported commands. The browser can export drafts that still have diagnostics. Use the game compiler for the final production checks. The editor validates labels and targets, flags and command syntax, available assets, glyph support, typed answers, and the pixel and row limits of text and choices. It marks unreachable blocks only after accounting for all recognized entry points and possible flag branches. A reachable unknown command prevents unreachable warnings on paths it might affect. Missing visual assets are warnings so scripts can travel without art. Audio names are checked when a catalog is loaded.

## SNES ROM preview

1. Generate a local Yonaki preview package from an authorized checkout. Use the same asset sources as the intended production build. Package generation uses the native tools once, and the browser rebuilds locally after import.

   ```sh
   python3 tools/bootstrap.py
   mkdir -p build
   python3 -I tools/yonaki/preview/prepare.py build/yonaki.yonaki-preview.zip
   ```

2. Open your scenario folder or ZIP with the scripts and matching `endings.txt`. Use **Import preview package** and select the generated ZIP. The package also supplies backgrounds, silhouettes, and audio names to the command picker. If you change the source artwork or sound bank, regenerate and import the package.
3. Select **Power on**, then **Build & run**. The canvas takes controller focus. Use X for SNES A, Z for B, A for Y, S for X, Q/W for L/R, Enter for Start, Shift for Select, and the arrow keys to move. A standard gamepad also works while the canvas has focus. **Pause** freezes emulation and stops queued sound. **Resume** returns focus to the canvas. **Stop** unloads the cartridge.
4. Edit the scenario, then select **Build & run** to rebuild. Editing immediately stops the old ROM. Compiler errors appear beside the viewport, and warnings are available below it.
5. To continue at a label, first play through it from power-on. The editor records the controller input from power-on. Change **Launch from** to the label and select **Build & run**. The game replays the last power-on route to the first entry at that label and pauses there. Replay runs at up to 4× with sound muted until you resume. Use **Resume** to continue. The replay inherits the route's scenery, active audio, names and flags. To try another incoming state, start at power-on and play the alternate path. Re-record if an edit changes the route or its timing enough that the replay misses the label.

ROMs, SRAM, and the last route live in memory. Each build starts with fresh SRAM. Continue and save within a session as usual. A new project or package import clears the recorded route. Project downloads contain the imported project files and edits.

Build a comparable ROM from the command line with the same local package. Optionally pass `--label LABEL --symbols build/preview-labels.txt` to emit the replay marker and its address for an automated driver.

```sh
python3 -I tools/yonaki/preview/rom.py build/yonaki.yonaki-preview.zip \
  data/yonaki/scenario build/yonaki-preview.sfc
```

See the runtime interface, test results, and emulator limitations in the [ROM preview notes](ROM-PREVIEW.md).

## Structural preview

Pick an entry label, names, and any initial global flags, then select **Start preview**. Use **Continue**, a choice button, or the typed answer field. Restart after an edit. The browser and CLI share this preview. Yonaki's 256×224 screen, 14-pixel glyphs, 224-pixel story lines 22 pixels apart, 196-pixel choice lines on a 24-pixel grid, eight-line pages, blank gaps, a new page after each choice, and name substitution use the game layout rules. Text wraps before name substitution based on the selected name lengths. The viewport displays imported backgrounds and approximates silhouette masks, tint, and darkening. It reports transitions and sound/effect cues for inspection and exposes an extra frame for an inline echo. It uses system fonts and instant drawing. Palette animation, frame timing, hardware audio, title and bookmark menus, and emulator behavior lie outside this preview.

## CLI and browser handoff

Build from the repository root. The browser loads projects from local files and downloads the results, so this workflow needs no backend, account, AI API, or MCP service.

```sh
cargo build --locked --manifest-path tools/novel/Cargo.toml -p sfc-novel
novel=tools/novel/target/debug/sfc-novel
project=tools/novel/tests/fixture
handoff=$(mktemp -d)

cat > "$handoff/edits.json" <<'JSON'
[
  {
    "op": "edit_option",
    "at": {"file": "scenario/01.txt", "line": 10},
    "expect": "> {seen} 近づく -> question",
    "text": "扉へ進む",
    "target": "question"
  }
]
JSON

"$novel" edit "$project" "$handoff/edits.json" --dry-run
"$novel" edit "$project" "$handoff/edits.json" --output "$handoff/codex.zip"
"$novel" graph "$handoff/codex.zip"
```

Open `codex.zip` in the browser, edit `02.txt`, and download the project ZIP. Substitute its path in the following commands.

```sh
human=/path/to/scenario-project.zip
"$novel" diff "$handoff/codex.zip" "$human"
"$novel" validate "$human"
"$novel" preview "$human" --trace "$project/trace.json"
"$novel" render "$human" "$handoff/human.svg" --trace "$project/trace.json"
"$novel" export "$human" "$handoff/chapter-two.txt" --file scenario/02.txt
```

- A project argument can be a folder, a ZIP, or a script. `export` without `--file` writes a deterministic ZIP. ZIP and file paths are relative to the opened project folder.
- `edit` accepts `edit_option` and `replace_line`. Each operation identifies a one-based line and its exact pre-edit contents in `expect`. Edits run in order. A stale line or existing destination is a conflict. The CLI validates the result before creating an output ZIP.
- `preview` prints frames as JSON. `render` writes the final frame as standalone SVG and embeds included images. Use an optional JSON trace with `entry`, `names`, `globals`, and `actions`. Actions use `{"action":"next"}`, `{"action":"select","index":0}`, or `{"action":"answer","text":"わたる"}`. Select indexes are zero-based over the currently visible options. Without a trace these commands use the first frame from the default entry.
- `validate` includes a content revision and diagnostics. `graph` returns JSON scene and edge records with source locations. `diff` returns JSON changes with unified patches for text. Exit codes are `0` for success, `2` for usage, parse, or validation errors, `3` for I/O errors, and `4` for conflicts. JSON failure details go to stderr, with validation diagnostics on stdout.
- ZIP imports reject duplicate paths. A project may include up to 4,096 files and 256 MiB of recognized content, with up to 32 MiB per file. Keep original assets under version control and use exports as handoff copies.

## Build and check

Install Python 3.12 or newer, Rust with the `wasm32-unknown-unknown` target, wasm-pack, Binaryen, Node.js, and the locked Studio browser test dependencies.

```sh
rustup target add wasm32-unknown-unknown
(cd tools/studio/web/tests && npm ci --ignore-scripts && npx --no-install playwright install --only-shell chromium)
python3 tools/bootstrap.py --with-emulator
tools/novel/check.sh
python3 tools/novel/tests/check_games.py tools/novel/target/debug/sfc-novel
```

`check.sh` runs formatting and Clippy, Rust and Studio tests, and a headless Chromium suite that exercises native/WASM parity, Japanese composition and undo/redo, branch editing, preview, folder/ZIP/file import, and CLI/browser handoff. It assembles and checks the public allowlist, then tests both editors under a local `/snes-roms/` base path. The ROM test checks browser and native ROM identity, frame and PCM output against Snes9x 1.63, keyboard and gamepad input, pause, route replay, rebuilds and build errors. `check_games.py` exports all 11 real Yonaki scripts and `endings.txt` and checks byte equality. It also compares representative preview wrapping and name substitution with the compiler. It invokes the current compiler in strict mode on the export and builds both games in a temporary tree, comparing the resulting ROMs with `dist/`.

To keep the combined static output, pass a new absolute directory to `check.sh`. The same artifact serves Studio at the root and the Novel Editor at `novel/`. To build the novel editor by itself, run `tools/novel/web/build.sh` and serve `tools/novel/_site/` over HTTP. The Pages workflow builds the combined site on pull requests and deploys from `main`. The public allowlist includes both applications, the Studio demo, the browser compiler, and pinned runtime dependencies. Yonaki scripts, artwork, audio, ROMs, local preview packages, and test fixtures stay outside the artifact. After deployment, the workflow verifies both URLs, MIME types, checksums, and browser operation and records the result in its Actions summary.

The local checks passed for the implementation of issue #17, including strict compilation from the exported source and byte-for-byte ROM comparison. Live verification runs on the Pages deployment after merge.
