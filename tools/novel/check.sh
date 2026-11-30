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
novel_build=$(cd ../.. && pwd)/build
mkdir -p "$novel_build"
novel_temp=$(mktemp -d "$novel_build/novel-check.XXXXXX")
trap 'rm -rf "$novel_temp"' EXIT
novel_site=${1:-"$novel_temp/site"}
python3 site.py "$novel_site"
python3 -I tests/rom-fixture.py "$novel_temp/rom-fixture"
node tests/browser.mjs "$novel_site" "$novel_target/debug/sfc-novel" "$novel_temp/rom-fixture"
