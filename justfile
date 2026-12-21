# Common commands for Phosphor Phreak. Run `just --list` to see recipes.
# Override variables on the command line, for example `just version=0.4.1 firmware`.

python := "uv run --locked python"
version := "0.4.0"
# ESP-IDF command; override with `just idf=/path/to/idf.sh ...` or set IDF.
idf := env_var_or_default("IDF", env_var("HOME") / "code/esp/scripts/v5.5.7/idf.sh")
keys := env_var("HOME") / ".config" / "phosphor-phreak"
signed_build := justfile_directory() / "firmware/build/signed"
# Git remote for CTreffOS/phosphor-phreak, used by `just tag`.
upstream := "upstream"

# List available recipes.
default:
    @just --list

# Rebuild the native engine for the tests.
engine:
    sh firmware/build-engine.sh

# Rebuild the Manager Timeline preview engine as WebAssembly.
wasm:
    sh manager/build-wasm.sh

# Rebuild the native engine and run the full Python test suite.
test: engine
    cargo test --locked --manifest-path firmware/Cargo.toml
    {{python}} -m unittest discover -s tests

# Build the unsigned show firmware for ESP32-C3.
firmware:
    @if [ ! -f firmware/build/CMakeCache.txt ]; then {{idf}} -C firmware set-target esp32c3; fi
    {{idf}} -C firmware -DPROJECT_VER={{version}} build

# Build, sign with the offline key, verify and print SHA-256 of the signed image.
firmware-signed:
    {{idf}} -C firmware -B {{signed_build}} -DSDKCONFIG={{signed_build}}/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.signed" -DIDF_TARGET=esp32c3 -DPROJECT_VER={{version}} build
    {{python}} -m espsecure sign-data --version 2 --keyfile {{keys}}/firmware-signing.pem -o {{signed_build}}/signed.bin {{signed_build}}/phosphor_phreak.bin
    {{python}} -m espsecure verify-signature --version 2 --keyfile {{keys}}/firmware_public.pem {{signed_build}}/signed.bin
    sha256sum {{signed_build}}/signed.bin

# USB setup from --bundle and --public-key (also --port, --number, --replace, --manager, ...).
flash *args:
    {{python}} -m firmware.provision {{args}}

# Flash stands one after another keeping the saved test network (--loop).
flash-loop *args:
    {{python}} -m firmware.provision --loop {{args}}

# Flash one stand and prompt once for a new test network (--wifi).
flash-wifi *args:
    {{python}} -m firmware.provision --wifi {{args}}

# Flash stands one after another and set the same new test network on each (--loop --wifi).
flash-loop-wifi *args:
    {{python}} -m firmware.provision --loop --wifi {{args}}

# Install the signed build on an existing provisioned stand over USB (needs its port).
upgrade port:
    {{python}} -m firmware.upgrade --build {{signed_build}} --public-key {{keys}}/firmware_public.pem --port {{port}}

# Confirm, then tag upstream main and push it, starting the firmware release (`just tag v0.5.0`).
tag name:
    #!/usr/bin/env bash
    set -euo pipefail
    tag='{{name}}'
    remote='{{upstream}}'
    if ! [[ $tag =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]; then
        echo "Use a release tag like v0.5.0 (vMAJOR.MINOR.PATCH)." >&2; exit 1
    fi
    url=$(git remote get-url "$remote")
    if ! [[ ${url,,} =~ [:/]ctreffos/phosphor-phreak(\.git)?$ ]]; then
        echo "Remote $remote is $url, not CTreffOS/phosphor-phreak." >&2; exit 1
    fi
    git fetch --quiet "$remote" main
    if git rev-parse --quiet --verify "refs/tags/$tag" >/dev/null \
        || [ -n "$(git ls-remote --tags "$remote" "refs/tags/$tag")" ]; then
        echo "Tag $tag already exists. Choose a new version." >&2; exit 1
    fi
    commit=$(git rev-parse "$remote/main")
    echo "Latest commits on $remote/main ($url):"
    git log --oneline --decorate -3 "$commit"
    echo
    echo "Pushing $tag starts the firmware release for ${commit:0:12}."
    echo "It can't be undone, and the version can't be reused."
    read -r -p "Tag and push $tag? Type the tag to confirm: " answer
    if [ "$answer" != "$tag" ]; then
        echo "Nothing tagged." >&2; exit 1
    fi
    git tag -a "$tag" -m "Firmware ${tag#v}" "$commit"
    if ! git push "$remote" "refs/tags/$tag"; then
        git tag -d "$tag" >/dev/null
        echo "Push failed; removed the local tag $tag." >&2; exit 1
    fi
    echo "Pushed $tag. Follow the Firmware release run under Actions in CTreffOS/phosphor-phreak."
