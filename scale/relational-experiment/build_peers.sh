#!/usr/bin/env bash
# Usage: build_peers.sh PLATFORM_TOOLS LEAN_TOOL LEAN_SVM_CHECKOUT
# Use the pinned compiler versions recorded in evidence/toolchains.txt.
set -euo pipefail
platform="$(realpath "$1")"; lean_tool="$(realpath "$2")"; lean_svm="$(realpath "$3")"
cd "$(dirname "$0")"
mkdir -p evidence
export PATH="$platform/llvm/bin:$platform/rust/bin:$lean_tool/bin:$PATH"
for name in refund move; do
  cfg=$name; [[ "$name" == move ]] && cfg=move_balance
  for mode in checked proved; do
    args=(); [[ "$mode" == proved ]] && args=(--cfg proved)
    "$platform/rust/bin/rustc" --edition=2021 --target sbpfv3-solana-solana --crate-type cdylib --cfg "$cfg" "${args[@]}" -C opt-level=3 -C panic=abort -C lto=fat -C codegen-units=1 -C linker="$platform/llvm/bin/ld.lld" sources/peer.rs -o "evidence/$name-rust-$mode.unstripped.so"
    "$platform/llvm/bin/llvm-objcopy" --strip-sections "evidence/$name-rust-$mode.unstripped.so" "evidence/$name-rust-$mode.so"
  done
done
export LEAN_PATH="$lean_svm/.lake/build/lib/lean:$PWD/sources"
"$lean_tool/bin/lean" -o sources/Peer.olean sources/Peer.lean
"$lean_tool/bin/lean" --run sources/EmitPeer.lean
for name in refund move; do
  for mode in checked proved; do
    mv "evidence/$name-lean-$mode.so" "evidence/$name-lean-$mode.unstripped.so"
    "$platform/llvm/bin/llvm-objcopy" --strip-sections "evidence/$name-lean-$mode.unstripped.so" "evidence/$name-lean-$mode.so"
  done
done
