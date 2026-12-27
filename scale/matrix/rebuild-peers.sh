#!/usr/bin/env bash
# Disposable Ubuntu x86-64 runner. No keys, RPC or retained credentials.
set -euo pipefail
export LC_ALL=C.UTF-8
umask 022
mkdir "${1:?new peer output directory}"
out=$(realpath "$1")
mkdir -p "$out"/bin/{c,rust,pinocchio,assembly} "$out/crust/bin/rootbit"
work="$out/build"
mkdir -p "$work"/{tools,crust-source}
tools="$work/tools"
llvm="$tools/llvm"
crust=af4cd41c8e0a80fd7117f6406f98e1b9d31c183f
python_image=python:3.12-bookworm@sha256:b22e52bebdec5808415a214c52d9d46018095cdd48f998fb547ff481e5c8bbba
archive=b0f7af104adf726fff2a6a09ea2eb2f2d2965c92295f4d7388c08d140e0c2b00

# Reuse the original checked port generators and assembly expansion.
python -B compare/ports/generate.py "$out/src"
python -B compare/ports/high.py "$out/src"
python -B compare/ports/assembly.py "$out"

# Export only the upstream compiler and its two finance fixtures.
git init -q --bare "$work/upstream"
git -C "$work/upstream" remote add origin https://github.com/Solizardking/Crust.git
git -C "$work/upstream" fetch --depth=1 --filter=blob:none origin "$crust"
test "$(git -C "$work/upstream" rev-parse FETCH_HEAD)" = "$crust"
test "$(git -C "$work/upstream" rev-parse "$crust^{tree}")" = 4cefa6eb47b8f1d9bbb1486df5d2b293d6af5c41
git -C "$work/upstream" archive "$crust" compiler native/examples/finance{,_amm}.crust |
  tar xf - -C "$work/crust-source"
docker run --rm --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --pids-limit=64 --memory=1g --user 65534:65534 \
  --mount "type=bind,src=$work/crust-source,dst=/src,readonly" -w /src "$python_image" python -BS -c '
from pathlib import Path
from compiler.sbpf_finance_full import compile_finance_full
import sys
sys.stdout.buffer.write(compile_finance_full(Path("native/examples/finance_amm.crust").read_text()))
' > "$out/crust/bin/rootbit/full.so"

# Pin the combined Rust, LLVM, headers, linker and builtins toolchain.
curl --fail --silent --show-error --location --retry 3 \
  https://github.com/anza-xyz/platform-tools/releases/download/v1.57/platform-tools-linux-x86_64.tar.bz2 \
  -o "$work/platform.tar.bz2"
echo "$archive  $work/platform.tar.bz2" | sha256sum --check
tar xjf "$work/platform.tar.bz2" -C "$tools"
{
  echo "platform-tools v1.57 $archive"
  "$tools/rust/bin/rustc" --version
  "$tools/rust/bin/cargo" --version
  "$llvm/bin/clang" --version
  echo "Crust $crust $python_image"
  sha256sum bench/rust/Cargo.lock
} | tee "$out/versions.txt"

# Only stdint.h from the platform toolchain is needed by the full C port.
dest="$out/bin/c/full.so"
"$llvm/bin/clang" -target sbpfv3 -mcpu=v3 -DSOL_SBFV2 -O3 -ffunction-sections -fdata-sections \
  -fno-builtin -Wno-parentheses-equality -I "$llvm/sbpfv3/include" -c "$out/src/full.c" -o "$dest.o"
"$llvm/bin/ld.lld" --no-undefined -z notext -shared -Bsymbolic --entry entrypoint -T suite/sbpf.ld \
  --gc-sections --strip-all -L "$llvm/lib/sbpfv3" -o "$dest.full" "$dest.o" -lc \
  "$tools"/rust/lib/rustlib/sbpfv3-solana-solana/lib/libcompiler_builtins-*.rlib
"$llvm/bin/llvm-objcopy" --strip-sections "$dest.full" "$dest"

# Each crate builds separately to preserve the original Cargo feature sets.
cp -R bench/rust "$work/rsbuild"
export CARGO_HOME="$work/cargo" CARGO_TARGET_DIR="$work/target"
cargo +stable fetch --locked --manifest-path "$work/rsbuild/Cargo.toml"
export RUSTUP_HOME="$work/rustup"
toolchain=1.95.0-sbpf-solana-v1.57
rustup toolchain link "$toolchain" "$tools/rust"
for name in rust pinocchio; do
  pkg="$work/rsbuild/$name"
  cp "$out/src/$name.rs" "$pkg/src/lib.rs"
  cp "$out/src/math.rs" "$pkg/src/math.rs"
  cargo "+$toolchain" build --offline --locked --release --target sbpfv3-solana-solana \
    --manifest-path "$pkg/Cargo.toml"
  "$llvm/bin/llvm-objcopy" --strip-sections \
    "$CARGO_TARGET_DIR/sbpfv3-solana-solana/release/bench_$name.so" "$out/bin/$name/full.so"
done

sha256sum "$out"/bin/{c,rust,pinocchio,assembly}/full.so "$out/crust/bin/rootbit/full.so"
