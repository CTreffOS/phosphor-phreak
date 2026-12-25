#!/bin/sh
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$src/libphosphor.so}
[ $# -gt 0 ] && shift
target=${CARGO_TARGET_DIR:-$src/target}
artifact=$(rustc --print file-names --crate-name phosphor --crate-type cdylib "$@" - </dev/null)
triple=
expect_target=false
for arg in "$@"; do
    shift
    if "$expect_target"; then
        triple=$arg
        expect_target=false
        continue
    fi
    case "$arg" in
        --target) expect_target=true ;;
        --target=*) triple=${arg#--target=} ;;
        *) set -- "$@" "$arg" ;;
    esac
done
cargo rustc -p phosphor-ffi --manifest-path "$src/Cargo.toml" --locked --release --target-dir "$target" \
    --lib --crate-type cdylib ${triple:+--target="$triple"} -- -C strip=symbols "$@"
install -m 644 "$target/${triple:+$triple/}release/$artifact" "$out"
