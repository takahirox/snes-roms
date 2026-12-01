# Third-party materials

## In the ROMs

- **Font (the ADV game)**: Shinonome Gothic 12-dot (`assets/shinonome/shnmk12.bdf`, `shnm6x12r.bdf`), public domain (The Electronic Font Open Laboratory; `assets/shinonome/LICENSE`, EUC-JP). Taken from the Debian source archive `xfonts-shinonome_0.9.11.orig.tar.gz` (sha256 `b5527bbd77a4d8df66c938015c3c85f75da488cfd4d3d9366f6563b090b32895`); only LICENSE, README and the BDF files were extracted.
- **Font (夜鳴き鐘)**: M+ BITMAP FONTS 12-dot Gothic (`assets/mplus/mplus_j12r.bdf` 12 × 13, `mplus_f12r.bdf` 6 × 13), Copyright 2002-2005 COZ; free license ("Unlimited permission is granted to use, copy, and distribute it, with or without modification, either commercially and noncommercially"; `assets/mplus/LICENSE_E`, `LICENSE_J`). Taken from the Debian source archive `xfonts-mplus_2.2.4.orig.tar.xz` (sha256 `4c973ef85e3e17cb3894a6193b85256ca75aab94d01919175d308a76fa420b94`); only the licenses, README_E and the two BDF files were copied.
- Both games convert the glyphs they use at build time.
- **夜鳴き鐘 lettering**: `assets/yonaki/logo/yonakigane_mask.png` (the title) is a rendering of Yuji Syuku (The Yuji Project Authors), and `owari_mask.png` (終) of Noto Serif CJK JP Regular, both under the SIL Open Font License 1.1; see `assets/yonaki/logo/README`. The fonts themselves are not included.

Everything else in the ROMs — stories, characters, text, engine code, music, sound effects and waveforms — was written for these games. Backgrounds, portraits and silhouettes were newly generated with image-generation tools; prompts and sources are recorded in `assets/adv/ART.json`, `assets/adv/PREPARED.json`, `assets/yonaki/ART.json`, `assets/yonaki/prompts.json` and `assets/yonaki/stage.json`. No material from an existing game is used.

## Build and verification tools (fetched by `tools/bootstrap.py`, not in this repository or the ROMs)

- cc65 V2.19 (zlib license): assembler and linker.
- Pillow 13.0.0 and numpy 2.5.4: 夜鳴き鐘's picture tools and tests.
- Snes9x 1.63 libretro core: local tests only. Snes9x has its own license with non-commercial terms; see `tools/vendor/snes9x-1.63/LICENSE` after bootstrap.
- bsnes 115 (libretro/bsnes `63ee22f7af8f`, GPLv3) with libco (ISC): built unmodified and used only to replay the tests read-only.

## In the public Novel Editor runtime

- snes-rust, MIT, pinned revision `38ef45d487aac56ccdf4c581360d3cda2aca5931`. The site stages the WASM core, its license, and the notices from its locked Rust crates. [Pinned source](https://github.com/takahirox/snes-rust/tree/38ef45d487aac56ccdf4c581360d3cda2aca5931)
- Pyodide 0.29.3, MPL 2.0, and CPython 3.13.2, Python Software Foundation License. They run the existing Python text and ROM data compiler. [Pyodide source](https://github.com/pyodide/pyodide/tree/0.29.3), [CPython source](https://github.com/python/cpython/tree/v3.13.2)
- cc65 V2.19, zlib, compiled for WASI with wasi-sdk 34.0. The staged notices include wasi-libc and LLVM compiler-rt. [cc65 source](https://github.com/cc65/cc65/tree/V2.19), [wasi-sdk release](https://github.com/WebAssembly/wasi-sdk/releases/tag/wasi-sdk-34)
- browser_wasi_shim 0.4.2, MIT or Apache 2.0. It provides the worker's in-memory filesystem for ca65 and ld65. [Shim source](https://github.com/bjorn3/browser_wasi_shim)
