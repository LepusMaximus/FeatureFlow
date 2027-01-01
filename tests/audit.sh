#!/bin/bash
# SPDX-License-Identifier: LGPL-2.1-or-later
# Starts every tool in every kind of document, several FreeCADs side by side, each with a
# throwaway profile. Goes on after a crash.
# Usage: tests/audit.sh <output folder> <file, or none, empty, part> ...
here=$(cd "$(dirname "$0")" && pwd)
out=$1; shift
one() {
  doc=$1; dir="$2/$(basename "$doc" .FCStd | tr ' ()' ___)"
  mkdir -p "$dir"; rm -f "$dir/result.txt" "$dir/at.txt"
  n=0
  for t in $(seq 1 80); do
    AUDIT_FROM=$n AUDIT_DOC=$doc SCRIPT=audit.py LIMIT=${LIMIT:-1500} VISIBLE=1 \
      "$3/run.sh" "$dir" >/dev/null 2>&1
    cp "$dir/freecad.log" "$dir/freecad$t.log"
    last=$(tail -1 "$dir/result.txt")
    case "$last" in DONE*) break;; esac
    at=$(cut -d' ' -f1 "$dir/at.txt" 2>/dev/null)
    [ -z "$at" ] && { echo "$doc: never started"; break; }
    case "$last" in *" full") ;; *) echo "$(cat "$dir/at.txt") | CRASH" >>"$dir/result.txt";; esac
    n=$((at + 1))
  done
  echo "$doc: $(grep -c ERROR "$dir/result.txt") errors, $(grep -c CRASH "$dir/result.txt") crashes," \
    "$(grep -c 'NO EFFECT' "$dir/result.txt") without effect, $(tail -1 "$dir/result.txt")"
}
export -f one
for doc in "$@"; do printf '%s\0' "$doc"; done |
  xargs -0 -P "${PARALLEL:-3}" -I{} bash -c 'one "$1" "$2" "$3"' _ {} "$out" "$here"
