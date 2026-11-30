#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

novel_target_libdir=$(rustc --print target-libdir --target wasm32-unknown-unknown)
if [ ! -d "$novel_target_libdir" ] && command -v rustup >/dev/null 2>&1; then
    novel_rustc=$(rustup which rustc)
    PATH="$(dirname "$novel_rustc"):$PATH"
    export PATH
fi

mkdir -p _site/pkg
wasm-pack build web --target web --release --out-dir ../_site/pkg --no-pack -- --locked
cp web/static/* _site/
python3 preview_runtime.py _site
touch _site/.nojekyll
