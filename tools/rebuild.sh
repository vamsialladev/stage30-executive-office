#!/bin/bash
# Rebuild every saved result from the seed and compare it with the files in this repository, byte for byte.
#
# The exports name the private repository's commit they came from (docs/DECISIONS.md, "About this public copy"). Each stage's
# recorded commit is reused, and everything else must come out the same. Uses a database of its own.
set -e
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export MERIDIAN_DB="${MERIDIAN_DB:-var/rebuild.db}"
recorded() { "$PY" -c "import json, sys; sys.stdout.write(json.load(open('exports/stage-$1/manifest.json', encoding='utf-8'))['code_revision'])"; }
"$PY" -m meridian reset
for n in 23 24 28 22 29 27 21 25 26 30; do
  MERIDIAN_CODE_REVISION="$(recorded "$n")" "$PY" -m meridian demo --stage "$n"
done
"$PY" -m meridian scenarios
"$PY" -m meridian export
"$PY" -m meridian.stages.s30_docs
"$PY" -m meridian reset
git diff --exit-code --stat -- reports exports fixtures docs
echo "REBUILD IDENTICAL"
