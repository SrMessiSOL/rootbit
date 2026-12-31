#!/usr/bin/env bash
# Offline rehearsal only. No wallet extension, deploy key or RPC URL.
set -euo pipefail
test "$GITHUB_ACTIONS" = true
: "$RUNNER_TEMP"
root="$PWD"
app="$RUNNER_TEMP/airdrop"
cp -R sdk/kit "$app"
cp sdk/index.ts "$app/sdk.ts"
cp apps/airdrop/{*.ts,*.mjs,index.html,style.css} docs/{manrope.woff2,ibm-plex-sans.woff2,mark.svg,favicon.svg} "$app/"
cp examples/airdrop/{Rootbit.bundle.json,*.root} "$app/"
cd "$app"
mkdir evidence
unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1
if [[ -n "${ROOTBIT_PREVIEW_CLI:-}" ]]; then
  "$ROOTBIT_PREVIEW_CLI" doctor --json | python -I -c '
import json, os, sys
if json.load(sys.stdin)["preview_commit"] != os.environ["GITHUB_SHA"]:
    raise SystemExit("Expected an installed preview of the workflow commit")'
  "$ROOTBIT_PREVIEW_CLI" bundle -o generated
  python -B "$root/rootbit.py" bundle --check generated
else
  python -B "$root/rootbit.py" bundle -o generated
fi

npm ci --ignore-scripts --no-audit --no-fund
npm install --prefix "$RUNNER_TEMP" --no-save --ignore-scripts --no-audit --no-fund \
  esbuild@0.25.12 playwright-core@1.56.1
printf 'export const VM_HASH = "%s"\n' \
  "$(python -I -B -c 'from solders.litesvm import LiteSVM; print(LiteSVM().latest_blockhash())')" >fixture.ts
node_modules/.bin/tsc --strict --noEmit --target ES2023 --module NodeNext \
  --allowImportingTsExtensions --lib ES2023,DOM,DOM.Iterable --types node ui.ts
"$RUNNER_TEMP/node_modules/.bin/esbuild" ui.ts --bundle --minify --platform=browser \
  --format=esm --target=es2022 --outfile=app.js
node browser.mjs
python -I -B "$root/apps/airdrop/browser_replay.py" "$app"
sha256sum generated/program.so Rootbit-Airdrop.html | tee evidence/SHA256SUMS
