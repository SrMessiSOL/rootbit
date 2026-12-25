#!/usr/bin/env bash
# Use only in a disposable Linux environment without credentials.
set -euo pipefail
W=$(mktemp -d)
export PLATFORM_TOOLS="$W/platform-tools"
export RUST_LOG=off
mkdir -p "$PLATFORM_TOOLS"
checkout() {
  git init -q "$W/$3"
  git -C "$W/$3" fetch -q --depth=1 "https://github.com/$1.git" "$2"
  git -C "$W/$3" checkout -q --detach "$2"
}
checkout aeyakovenko/lean-svm 5b2e20c21a541cbc9bd908e2ec41543d656b4dc7 lean-source
checkout anthropics/rattle 3237c1496bb7566637d2bacf51c67d8c984d4e56 anthropic
checkout Lean-Client/lean-rattle d9db05979dbe443e50ad96aaa45c0f5a1b36365a lean-rattle
curl --retry 3 -fsSL https://github.com/anza-xyz/platform-tools/releases/download/v1.57/platform-tools-linux-x86_64.tar.bz2 -o "$W/tools.tar.bz2"
echo "b0f7af104adf726fff2a6a09ea2eb2f2d2965c92295f4d7388c08d140e0c2b00  $W/tools.tar.bz2" | sha256sum -c -
tar xjf "$W/tools.tar.bz2" -C "$PLATFORM_TOOLS"
curl --retry 3 -fsSL https://github.com/Decryptu/rattle-prebuilt/releases/download/build-3237c1496/rattle-bootstrapped.tar.zst -o "$W/rattle.zst"
echo "90d6f508b55c08c34d7ed2f948891975eb593b5cfc6d047a7a9200d4191fb03c  $W/rattle.zst" | sha256sum -c -
tar --zstd -xOf "$W/rattle.zst" rattle/rattle/build/rattle > "$W/compiler"
chmod 755 "$W/compiler"
docker pull debian:bookworm-slim
python compare/build_external.py "$W" "$W/paired"
python compare/signed_replay.py --external "$W/paired"
cargo +1.98.1 build --locked --manifest-path compare/mollusk/Cargo.toml
python compare/mollusk_replay.py --external "$W/paired"
