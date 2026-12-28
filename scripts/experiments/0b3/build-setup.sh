#!/bin/bash
# Builds the folder uploaded to a fighter, in .tools/experiment-0b3/setup. Never includes hidden/ or reference.patch.
set -euo pipefail
cd "$(dirname "$0")"; out="$(cd ../../.. && pwd)/.tools/experiment-0b3/setup"
rm -rf "$out"; mkdir -p "$out"; cp setup/* BUG.md "$out/"
tar --sort=name --mtime='2026-12-28 00:00Z' --owner=0 --group=0 --numeric-owner --mode='u=rwX,go=rX' \
  --exclude=__pycache__ --exclude=.pytest_cache -cf "$out/fixture.tar" -C fixture .
echo "0c355dd3a807c210b36ac99ab86753defd7e26ffe8bb7e9f738e6f01d081d5e8  $out/fixture.tar" | sha256sum -c -
