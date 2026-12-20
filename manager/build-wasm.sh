#!/bin/sh
# Build the browser preview's engine for local development; the Dockerfile does the same.
# Needs the wasm32-unknown-unknown target: rustup target add wasm32-unknown-unknown
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
sh "$here/../firmware/build-engine.sh" "$here/static/engine.wasm" --target wasm32-unknown-unknown
