#!/usr/bin/env bash
set -euo pipefail
OUT_DIR=${OUT_DIR:-$(mktemp -d)}
mkdir -p "$OUT_DIR"
revision=9382af790561475514d5990e9f9c47eecccf2fb0
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
upstream=$scratch/RootScript
git init -q "$upstream"
git -C "$upstream" fetch --quiet --no-tags --depth=1 https://github.com/glowiedev/RootScript.git "$revision"
git -C "$upstream" checkout --quiet --detach FETCH_HEAD
test "$(git -C "$upstream" rev-parse HEAD)" = "$revision"
export CARGO_TARGET_DIR="$scratch/target"
cargo +1.98.1 build --locked --manifest-path "$upstream/Cargo.toml" -p rootscript-cli
export PYTHONPATH="$PWD"
python interop/rootscript/check.py "$upstream" "$CARGO_TARGET_DIR/debug/rootscript" "$OUT_DIR"
printf 'RootScript report and standalone client in %s\n' "$OUT_DIR"
