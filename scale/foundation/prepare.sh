#!/usr/bin/env bash
# Source on a disposable Ubuntu runner with an isolated build directory.
set -euo pipefail
export CARGO_NET_RETRY=5 CARGO_BUILD_JOBS=3 CARGO_TERM_COLOR=never
export CARGO_HOME="$RUNNER_TEMP/foundation-cargo" CARGO_TARGET_DIR="$RUNNER_TEMP/foundation-target"
export RUSTUP_TOOLCHAIN=stable
if [[ "$1" == asm ]]; then
  # Same assembler revision as program-examples/.github/actions/setup.
  cargo install --locked --git https://github.com/blueshift-gg/sbpf.git --rev 494512700f886c3b3e6aa89f7b5b12cd95f30cd3 sbpf
  export PATH="$CARGO_HOME/bin:$PATH"
else
  export PLATFORM_TOOLS="$RUNNER_TEMP/foundation-tools"
  mkdir "$PLATFORM_TOOLS"
  curl --fail --silent --show-error --location --retry 3 \
    https://github.com/anza-xyz/platform-tools/releases/download/v1.58/platform-tools-linux-x86_64.tar.bz2 \
    -o "$RUNNER_TEMP/platform.tar.bz2"
  echo "7b82eb420b5aebd1e5590db0ae25c523eca06724d4238ae02139690535636c37  $RUNNER_TEMP/platform.tar.bz2" | sha256sum --check
  tar xjf "$RUNNER_TEMP/platform.tar.bz2" -C "$PLATFORM_TOOLS"
  export RUSTC="$PLATFORM_TOOLS/rust/bin/rustc"
  export PATH="$PLATFORM_TOOLS/rust/bin:$PLATFORM_TOOLS/llvm/bin:$PATH"
  export SBF_TARGET=sbpf-solana-solana
  if [[ ! -d "$PLATFORM_TOOLS/rust/lib/rustlib/$SBF_TARGET" ]]; then
    export SBF_TARGET=sbpfv0-solana-solana
  fi
  test -d "$PLATFORM_TOOLS/rust/lib/rustlib/$SBF_TARGET"
  "$RUSTC" --version
  cargo --version
fi
