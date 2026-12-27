#!/usr/bin/env bash
# The whole test suite in three parallel parts (about 1 minute). Says which tests fail that did not fail before.
# usage: bash ops/gemini/test.sh          all tests
#        bash ops/gemini/test.sh quick    tests/test_v8.py only (15 s)
cd "$(dirname "$0")/../.." || exit 1
P=$HOME/.venvs/unity-harness/bin/python; G=$PWD/ops/gemini
[ -x "$P" ] || { uv venv -q --python 3.12 "$HOME/.venvs/unity-harness" && uv pip install -q --python "$P" -r $G/requirements-test.txt; } || exit 1
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD
opts=(-q --tb=short -o addopts= -p no:cacheprovider)
[ "$1" = quick ] && exec "$P" -m pytest tests/test_v8.py -n 5 "${opts[@]}"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
ls tests/test_*.py | awk -v o="$T" '{print > (o "/part" NR%3)}'
for i in 0 1 2; do ( xargs "$P" -m pytest -n 4 "${opts[@]}" < "$T/part$i" > "$T/out$i" 2>&1 ) & done; wait
for i in 0 1 2; do tail -1 "$T/out$i"; done
new=$(comm -13 <(sort $G/known_failures.txt) <(grep -h ^FAILED "$T"/out? | sed 's/ - .*//' | sort))
if grep -hE "^ERROR|error during collection|^INTERNALERROR" "$T"/out?; then echo "RESULT: errors"; exit 1; fi
[ -z "$new" ] && { echo "RESULT: no new failure"; exit 0; }
echo "RESULT: NEW FAILURES"; echo "$new"; exit 1
