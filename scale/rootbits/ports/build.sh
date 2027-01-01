#!/usr/bin/env bash
# Run from the repository root on an ephemeral GitHub Actions x86-64 runner.
set -euo pipefail
export LC_ALL=C.UTF-8
umask 022
mkdir -p "${1:?port output directory}"
out=$(realpath "$1")
work=$(mktemp -d)
tools="$work/platform"
build="$work/rust"
mkdir -p "$tools"
archive=b0f7af104adf726fff2a6a09ea2eb2f2d2965c92295f4d7388c08d140e0c2b00
curl --fail --silent --show-error --location --retry 3 \
  https://github.com/anza-xyz/platform-tools/releases/download/v1.57/platform-tools-linux-x86_64.tar.bz2 \
  -o "$work/platform.tar.bz2"
echo "$archive  $work/platform.tar.bz2" | sha256sum --check
tar xjf "$work/platform.tar.bz2" -C "$tools"

# Keep the peer release profile, Anchor version and registry checksums intact.
# Add direct edges to SDK crates already locked transitively by bench-anchor.
cp -R bench/rust "$build"
cp scale/rootbits/ports/{constants,common}.rs "$build/"
cp scale/rootbits/ports/native.rs "$build/rust/src/lib.rs"
cp scale/rootbits/ports/anchor.rs "$build/anchor/src/lib.rs"
python3 - "$build" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
deps = {
    'solana-account-info': '3.1.1',
    'solana-cpi': '3.1.0',
    'solana-instruction': '3.5.1',
    'solana-program-entrypoint': '3.1.1',
    'solana-program-error': '3.0.1',
    'solana-pubkey': '4.3.0',
    'solana-rent': '3.1.0',
    'solana-sysvar': '3.1.1',
}
with (root / 'rust/Cargo.toml').open('a') as manifest:
    for name, version in deps.items():
        manifest.write(f'\n{name} = "={version}"\n')
lock = root / 'Cargo.lock'
text = lock.read_text()
base = 'name = "bench-rust"\nversion = "0.5.0"\ndependencies = [\n'
old = base + ' "solana-define-syscall 5.4.0",\n]'
if text.count(old) != 1:
    raise SystemExit("unexpected bench-rust dependency list")
edges = ['solana-define-syscall 5.4.0']
for name, version in deps.items():
    if f'name = "{name}"\nversion = "{version}"' not in text:
        raise SystemExit(f"missing SDK lock entry for {name} {version}")
    edges.append(f'{name} {version}' if text.count(f'name = "{name}"') > 1 else name)
lock.write_text(text.replace(old, base + ''.join(f' "{e}",\n' for e in sorted(edges)) + ']'))
PY

export CARGO_HOME="$work/cargo" CARGO_TARGET_DIR="$work/target"
cargo +stable fetch --locked --manifest-path "$build/Cargo.toml"
export RUSTUP_HOME="$work/rustup"
toolchain=1.95.0-sbpf-solana-v1.57
rustup toolchain link "$toolchain" "$tools/rust"
cp "$build/Cargo.lock" "$out/Cargo.lock"
{
  echo "platform-tools v1.57 $archive"
  "$tools/rust/bin/rustc" --version
  "$tools/rust/bin/cargo" --version
  echo "Anchor 1.2.2"
  sha256sum bench/rust/Cargo.lock scale/rootbits/ports/*.rs
  (cd "$out" && sha256sum Cargo.lock)
} | tee "$out/versions.txt"
for name in rust anchor; do
  dest=$name
  if [[ $name == rust ]]; then dest=native; fi
  cargo "+$toolchain" build --offline --locked --release --target sbpfv3-solana-solana \
    --manifest-path "$build/$name/Cargo.toml"
  "$tools/llvm/bin/llvm-objcopy" --strip-sections \
    "$CARGO_TARGET_DIR/sbpfv3-solana-solana/release/bench_$name.so" "$out/$dest.so"
done
(cd "$out" && sha256sum native.so anchor.so) | tee -a "$out/versions.txt"
