#!/bin/sh
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
rustc --edition=2021 --crate-type=cdylib -C opt-level=s -C panic=abort -C strip=symbols \
    "$src/../firmware/engine.rs" -o "${1:-$src/libphosphor.so}"
