#!/bin/sh
# Build engine.rs, by default as the native library for the test harness.
# Usage: build-engine.sh [output [extra rustc arguments, such as --target]]
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$src/libphosphor.so}
[ $# -gt 0 ] && shift
rustc --edition=2021 --crate-type=cdylib -C opt-level=s -C panic=abort -C strip=symbols \
    "$src/engine.rs" -o "$out" "$@"
