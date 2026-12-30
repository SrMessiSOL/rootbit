#!/usr/bin/env bash
set -euo pipefail
: "${OUT_DIR:?Path for the output corpus}"
: "${ENGINES:?Directory with runner and agave-run}"
: "${CORPUS:?Mycelium candidate artifact from the same checkout}"
mkdir -p "$OUT_DIR"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
bash interop/rattlesnake/fetch.sh "$scratch/rattlesnake"
export VM_REV
VM_REV=$(git -C "$scratch/rattlesnake" rev-parse HEAD)
export PYTHONPATH="$PWD:$scratch/rattlesnake/difftest"
python -B interop/rattlesnake/replay.py "$CORPUS" "$ENGINES" "$OUT_DIR"
