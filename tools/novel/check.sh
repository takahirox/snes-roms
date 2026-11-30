#!/bin/sh
set -eu
cd "$(dirname "$0")"
cargo fmt --all --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo build --locked -p sfc-novel
python3 ../yonaki/novel-format/generate_metadata.py --check
../studio/check.sh
./web/build.sh

novel_target=${CARGO_TARGET_DIR:-target}
if [ "$#" -gt 1 ]; then
    printf '%s\n' 'Usage: tools/novel/check.sh [NEW_PAGES_OUTPUT_DIRECTORY]' >&2
    exit 2
fi
if [ "$#" -eq 1 ]; then
    python3 site.py "$1"
    node tests/browser.mjs "$1" "$novel_target/debug/sfc-novel"
else
    novel_temp=$(mktemp -d)
    trap 'rm -rf "$novel_temp"' EXIT
    python3 site.py "$novel_temp/site"
    node tests/browser.mjs "$novel_temp/site" "$novel_target/debug/sfc-novel"
fi
