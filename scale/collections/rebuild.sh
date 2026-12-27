#!/usr/bin/env bash
# Reuse the digest-verified Anza toolchain installed by matrix/rebuild-peers.sh.
set -euo pipefail
out=$(realpath "${1:?existing peer output directory}")
work="$out/build"
tools="$work/tools"
toolchain=1.95.0-sbpf-solana-v1.57
test -x "$tools/llvm/bin/llvm-objcopy"
test -d "$work/rustup/toolchains/$toolchain"
mkdir "$work/staking"
cp -R scale/collections/rust/. "$work/staking/"
export CARGO_HOME="$work/cargo" CARGO_TARGET_DIR="$work/staking-target"
manifest="$work/staking/Cargo.toml"
cargo +stable fetch --locked --manifest-path "$manifest"
export RUSTUP_HOME="$work/rustup"
cargo "+$toolchain" build --locked --offline --release \
  --target sbpfv3-solana-solana --manifest-path "$manifest"
"$tools/llvm/bin/llvm-objcopy" --strip-sections \
  "$CARGO_TARGET_DIR/sbpfv3-solana-solana/release/stake_rs.so" "$out/staking.so"
sha256sum "$manifest" "$work/staking/src/lib.rs" "$work/staking/Cargo.lock" "$out/staking.so"
