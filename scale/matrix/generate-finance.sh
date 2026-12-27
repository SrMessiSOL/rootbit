#!/usr/bin/env bash
# Generate the pinned inputs for the archive and independent build lanes.
set -euo pipefail
mkdir -p ../rattle/vectors
for file in generate.py oracle.py; do
  curl --fail --silent --show-error --retry 3 \
    "https://raw.githubusercontent.com/Lean-Client/lean-rattle/d9db05979dbe443e50ad96aaa45c0f5a1b36365a/vectors/$file" \
    -o "../rattle/vectors/$file"
done
sha256sum --check <<'HASHES'
c2fa6af27d947bc524e0a18ccce7afd583048028a0a0a4462b40ca1e7c32c78d  ../rattle/vectors/generate.py
524bca2514b6cd04b568a89129eb250cd6cb11e49e300b89b37034830302b261  ../rattle/vectors/oracle.py
HASHES
python -ISB compare/full.py ../rattle --v34 > ../full.csv
