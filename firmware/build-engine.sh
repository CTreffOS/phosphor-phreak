#!/bin/sh
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$src/libphosphor.so}
[ $# -gt 0 ] && shift
target=${CARGO_TARGET_DIR:-$src/target}
case "${1:-}" in
    --target) dir="$2/release" ;;
    --target=*) dir="${1#--target=}/release" ;;
    *) dir=release ;;
esac
artifact=$(rustc --print file-names --crate-name phosphor --crate-type cdylib "$@" - </dev/null)
cargo rustc --manifest-path "$src/Cargo.toml" --locked --release --target-dir "$target" \
    --lib --crate-type cdylib "$@" -- -C strip=symbols
install -m 644 "$target/$dir/$artifact" "$out"
