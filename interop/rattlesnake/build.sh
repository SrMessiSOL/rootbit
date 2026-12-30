#!/usr/bin/env bash
# Called only on disposable GitHub-hosted Linux runners.
set -euo pipefail
: "${RUNNER_TEMP:?expected GitHub Actions}"
test "$RUNNER_ENVIRONMENT" = github-hosted
bash interop/rattlesnake/fetch.sh "$RUNNER_TEMP/rattlesnake"
cd "$RUNNER_TEMP"

case "$1" in
  agave-run)
    rustup toolchain install 1.99.1 --profile minimal
    (cd rattlesnake/agave && CARGO_PROFILE_RELEASE_DEBUG=0 cargo +1.99.1 build --release --locked)
    install -m755 rattlesnake/agave/target/release/agave-run agave-run
    ;;
  runner)
    # Standard library proofs can exceed physical RAM. Leave at least 12 GiB for the build.
    free=$(df -k --output=avail /mnt | tail -1)
    size=$((free / 1048576 - 12))
    if (( size > 16 )); then size=16; fi
    if (( size > 0 )); then
      extra=$(sudo mktemp /mnt/interop-swap.XXXXXXXX)
      sudo fallocate -l "${size}G" "$extra"
      sudo mkswap "$extra"
      sudo swapon "$extra"
    fi
    # Same source and bootstrap pair as setup-rattle at 2b48ef1.
    rev=3237c1496bb7566637d2bacf51c67d8c984d4e56
    git init -q rattle
    git -C rattle fetch -q --no-tags --depth 1 https://github.com/anthropics/rattle.git "$rev"
    git -C rattle checkout -q --detach FETCH_HEAD
    test "$(git -C rattle rev-parse HEAD)" = "$rev"
    url=https://github.com/CS21B043/rattle-bench/releases/download/rattle-3237c1496
    curl -fsSL --retry 3 "$url/rattle-3237c1496-x86_64-linux.tar.zst" -o bootstrap.tar.zst
    echo '05c736b843a8db2713e532f3c047bb35ba4d3f7d05e24341dc5c36dc4b74af8d  bootstrap.tar.zst' | sha256sum -c -
    mkdir -p rattle/rattle/build
    tar --zstd -xf bootstrap.tar.zst -C rattle/rattle/build --strip-components=1
    echo 'f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0  rattle/rattle/build/rattle' | sha256sum -c -
    export PATH="$RUNNER_TEMP/rattle/rattle/build:$PATH"
    (cd rattlesnake && bazel build --jobs=2 //runner:runner)
    install -m755 rattlesnake/bazel-bin/runner/runner runner
    ;;
  *) exit 2 ;;
esac
sha256sum "$1" | tee "$1.sha256"
