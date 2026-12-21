#!/bin/bash
# Run in the pinned ESP-IDF image. Produce only unsigned build outputs.
set -eo pipefail
out="$PWD/$1"
version=$2
RUST_TOOLCHAIN=1.100.1
installer=$(mktemp -d)/rustup-init
curl --proto '=https' --tlsv1.2 -fsSLo "$installer" \
  https://static.rust-lang.org/rustup/archive/1.28.2/x86_64-unknown-linux-gnu/rustup-init
echo "20a06e644b0d9bd2fbdbfd52d42540bdde820ea7df86e92e533c073da0cdd43c  $installer" | sha256sum -c -
chmod +x "$installer"
"$installer" -y --profile minimal --no-modify-path \
  --default-toolchain "$RUST_TOOLCHAIN" --target riscv32imc-unknown-none-elf
export PATH="$HOME/.cargo/bin:$PATH"
. /opt/esp/idf/export.sh
idf.py -C firmware -B "$out" -DSDKCONFIG="$out/sdkconfig" \
  '-DSDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.signed' \
  -DIDF_TARGET=esp32c3 -DPROJECT_VER="$version" build
