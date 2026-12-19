#!/bin/sh
# Build firmware/engine.rs: by default the native library the editor and tests load.
# Usage: build-engine.sh [output [extra rustc arguments, such as --target]]
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$src/libphosphor.so}
[ $# -gt 0 ] && shift
rustc --edition=2021 --crate-type=cdylib -C opt-level=s -C panic=abort -C strip=symbols \
    "$src/../firmware/engine.rs" -o "$out" "$@"
