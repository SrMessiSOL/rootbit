#!/usr/bin/env bash
# Run only on an ephemeral GitHub runner. Never configure a deployment here.
set -euo pipefail
: "$RUNNER_TEMP"
test "$GITHUB_ACTIONS" = true
root="$PWD"
app="$RUNNER_TEMP/escrow"
cp -R sdk/kit "$app"
cp sdk/index.ts "$app/sdk.ts"
cp apps/escrow/*.ts apps/escrow/*.mjs "$app/"
mkdir "$app/dist"
cp apps/escrow/{index.html,style.css} docs/{manrope.woff2,ibm-plex-sans.woff2,mark.svg,favicon.svg} "$app/dist/"
d=examples/custody/escrow
python -B rootbit.py bundle --profile experimental -o "$app/generated" \
  0="$d/0_open.root" 1="$d/1_pay.root" 2="$d/2_refund.root" 3="$d/3_close.root"
cd "$app"
npm ci --ignore-scripts --no-audit --no-fund
# Install browser build tools outside the application's locked Kit package.
npm install --prefix "$RUNNER_TEMP" --no-save --ignore-scripts --no-audit --no-fund \
  esbuild@0.25.12 playwright-core@1.56.1
node_modules/.bin/tsc --strict --noEmit --target ES2023 --module NodeNext \
  --allowImportingTsExtensions --lib ES2023,DOM,DOM.Iterable --types node ui.ts
bundle() {
  "$RUNNER_TEMP/node_modules/.bin/esbuild" ui.ts --bundle --minify --platform=browser \
    --format=esm --target=es2022 --outfile="$1"
}
bundle dist/app.js
node standalone.mjs
cp -R dist www
cp -R dist www/mock
# The unconfigured build above is the only app distributed. This copy has
# the disposable LiteSVM program ID. All RPC is intercepted in Playwright.
printf 'export const PROGRAM_ID: string = "%s"\n' \
  "$(python -B -c 'from solders.pubkey import Pubkey; print(Pubkey.from_bytes(bytes([91])*32))')" >config.ts
bundle www/mock/app.js
python -B -m http.server 8080 --bind 127.0.0.1 --directory www >"$RUNNER_TEMP/app-server.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 http://127.0.0.1:8080/ -o /dev/null
export LITESVM_BLOCKHASH="$(python -B -c 'from solders.litesvm import LiteSVM; print(LiteSVM().latest_blockhash())')"
SHOW_PREVIEW=1 node browser.mjs
python -B "$root/tools/custody/browser_replay.py" --wire browser-wire.json \
  --elf generated/program.so --out browser-replay.json
sha256sum generated/program.so Rootbit-Escrow.html
