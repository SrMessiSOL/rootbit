#!/usr/bin/env bash
set -euo pipefail
: "${OUT_DIR:?set OUT_DIR to an artifact directory}"
mkdir -p "$OUT_DIR"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
corpus=d02fb48c52324bcb1117da4df01ad3aaf433ea6c
original=8092811ec5bd1f22700fc9d43f4455c65f3aeee0
release=bb2e5df926331fbe92cfceb0b6a5cce1630a37fd

checkout() {
  git init -q "$scratch/$1"
  git -C "$scratch/$1" fetch --quiet --no-tags --depth=1 "https://github.com/$2.git" "$3"
  git -C "$scratch/$1" -c core.autocrlf=false checkout -q --detach FETCH_HEAD
  test "$(git -C "$scratch/$1" rev-parse HEAD)" = "$3"
}

checkout corpus useMycelium/mycelium-benchmarks "$corpus"
checkout release SrMessiSOL/rootbit-tools "$release"
curl -fsSL --retry 3 "https://raw.githubusercontent.com/SrMessiSOL/rootbit/$original/docs/compiler.zip" -o "$scratch/compiler.zip"
echo "51c6d66ffa21fd761f13efe1af85a4a09c294510d9705498b17cd966c64dc93e  $scratch/compiler.zip" | sha256sum -c -

for lane in original release candidate; do
  case "$lane" in
    original) compiler=$scratch/compiler.zip; sha=$original ;;
    release) compiler=$scratch/release; sha=$release ;;
    candidate) compiler=$PWD; sha=$(git rev-parse HEAD) ;;
  esac
  python3 -I interop/mycelium/rebuild.py "$scratch/corpus" "$corpus" "$compiler" "$sha" "$lane" "$OUT_DIR"
done

if [[ ${MYCELIUM_REPLAY:-0} == 1 ]]; then
  curl -fsSL --retry 3 https://github.com/useMycelium/mycelium-benchmarks/releases/download/v0.1.0/anza-10000.csv.gz -o "$scratch/vectors.csv.gz"
  echo "8fbb8be8606c4f1d312781e2cd25d187d08edf9e1847e713821aedac543ef369  $scratch/vectors.csv.gz" | sha256sum -c -
  python3 -I interop/mycelium/replay.py "$scratch/vectors.csv.gz" "$OUT_DIR"
fi
