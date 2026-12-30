#!/usr/bin/env bash
set -euo pipefail
# Same upstream files in the builder and in the consumer of cases.bin.
revision=1e53a939a419572d0c8eb5ca5b59030195f664b6
git init --quiet "$1"
git -C "$1" fetch --quiet --depth 1 --no-tags https://github.com/BastianMIllan/rattlesnake.git "$revision"
git -C "$1" checkout --quiet --detach FETCH_HEAD
test "$(git -C "$1" rev-parse HEAD)" = "$revision"
echo "Rattlesnake $revision"
