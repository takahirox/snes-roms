# SFC Novel Editor

The Novel Editor is a local-first authoring tool for sound novel scripts. The browser and native CLI share a Rust scenario model, source edits, diagnostics, branch graph, and preview. The [Yonaki adapter](../yonaki/novel-format) implements the first supported format using the [scenario grammar](../../docs/yonaki/DESIGN.md#7-script-format-datayonakiscenariotxt) and [engine layout](../../docs/yonaki/ENGINE.md#screen). The core has no dependency on Yonaki. The CLI and web application select the adapter at their entry points.

## Open and edit

1. Start with **Open files or ZIP**, **Open folder**, or **New project**. Open a folder such as `data/yonaki` to load its `scenario/*.txt` and `endings.txt` together. You can also open loose UTF-8 scripts. The adapter treats a scenario directory as a single program in filename order, so keep chapters together to resolve cross-file labels.
2. Use the file and scene lists, project search, and undo/redo to edit in the native text area. Japanese IME composition stays active while analysis updates after composition completes. The command controls insert existing commands or replace a command on the current line. Choose the matching syntax and an imported asset when applicable.
3. Open **Branches** to see scene blocks and their outgoing paths, including conditional jumps, inline choices, typed answers and defaults, fallthrough, endings, and loops. Filter by chapter or file. Use **Source** on an edge to see its line, or **Edit option** to change its text and target while retaining conditions and spacing. **Diagnostics** links to script locations.
4. Pick an entry label, names, and any initial global flags, then start the preview. Use **Continue**, a choice button, or the typed answer field. Restart playback after editing. The ending and title frames stop playback.
5. **Download script** writes a copy of the active file. **Export ZIP** writes the project paths and included assets to a new archive. Opening another project warns about unexported edits. Importing a file with an existing project path fails instead of replacing it.

To preview artwork, use **Add files → Asset folder** with a directory containing `bg/` and `sil/` images. For Yonaki this can be `assets/yonaki/src`. The adapter matches file stems to command arguments and accepts PNG, JPEG, or WebP for browser preview. The Yonaki compiler expects PNGs in its usual asset paths. To populate sound pickers and validate sound cue names, load a local `novel-assets.json` with `bgm`, `se`, and `amb` arrays. Generate that catalog from the installed game tools.

```sh
python3 tools/yonaki/novel-format/generate_metadata.py --audio > /tmp/novel-assets.json
```

The editor keeps source comments, whitespace, line endings on unchanged lines, and unsupported commands. The browser can export drafts that still have diagnostics. Use the game compiler for the final production checks. The editor validates labels and targets, flags and command syntax, available assets, glyph support, typed answers, and the pixel and row limits of text and choices. It marks unreachable blocks only after accounting for all recognized entry points and possible flag branches. A reachable unknown command prevents unreachable warnings on paths it might affect. Missing visual assets are warnings so scripts can travel without art. Audio names are checked when a catalog is loaded.

### Preview behavior

The browser and CLI use the same preview. Yonaki's 256×224 screen, 216-pixel story lines, 188-pixel choice lines, seven-line pages, blank gaps, and name substitution use the game layout rules. Text wraps before name substitution based on the selected name lengths. The viewport displays imported backgrounds and approximates silhouette masks, tint, darkening, and rain. It reports transitions and sound/effect cues for inspection and exposes an extra frame for an inline echo. It uses system fonts and instant drawing. Palette animation, frame timing, hardware audio, title and bookmark menus, and emulator behavior lie outside this preview.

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

Install Rust with the `wasm32-unknown-unknown` target, wasm-pack, Binaryen, Node.js, and the locked Studio browser test dependencies.

```sh
rustup target add wasm32-unknown-unknown
(cd tools/studio/web/tests && npm ci --ignore-scripts && npx --no-install playwright install --only-shell chromium)
tools/novel/check.sh
python3 tools/bootstrap.py
python3 tools/novel/tests/check_games.py tools/novel/target/debug/sfc-novel
```

`check.sh` runs formatting and Clippy, Rust and Studio tests, and a headless Chromium suite that exercises native/WASM parity, Japanese composition and undo/redo, branch editing, preview, folder/ZIP/file import, and CLI/browser handoff. It assembles and checks the public allowlist, then smoke-tests both editors under a local `/snes-roms/` base path. `check_games.py` exports all 11 real Yonaki scripts and `endings.txt` and checks byte equality. It also compares representative preview wrapping and name substitution with the compiler. It invokes the current compiler in strict mode on the export and builds both games in a temporary tree, comparing the resulting ROMs with `dist/`.

To keep the combined static output, pass a new absolute directory to `check.sh`. The same artifact serves Studio at the root and the Novel Editor at `novel/`. To build the novel editor by itself, run `tools/novel/web/build.sh` and serve `tools/novel/_site/` over HTTP. The Pages workflow builds the combined site on pull requests and deploys from `main`. The published files include the two applications and the Studio demo. Yonaki scripts, artwork, ROMs, and test fixtures are excluded. After deployment, the workflow verifies both URLs, MIME types, checksums, and browser operation and records the result in its Actions summary.

The local checks passed for the implementation of issue #17, including strict compilation from the exported source and byte-for-byte ROM comparison. Live verification runs on the Pages deployment after merge.
