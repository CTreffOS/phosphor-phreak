# Common commands for Phosphor Phreak. Run `just --list` to see recipes.
# Override variables on the command line, for example `just version=0.4.1 firmware`.

# Use the activated Python environment, or fall back to the project's .venv.
venv := env_var_or_default("VIRTUAL_ENV", justfile_directory() / ".venv")
python := venv / "bin/python"
version := "0.4.0"
# ESP-IDF command; override with `just idf=/path/to/idf.sh ...` or set IDF.
idf := env_var_or_default("IDF", env_var("HOME") / "code/esp/scripts/v5.5.7/idf.sh")
keys := env_var("HOME") / ".config" / "phosphor-phreak"
signed_build := justfile_directory() / "firmware/build/signed"

# List available recipes.
default:
    @just --list

# Rebuild the native preview engine used by the editor and tests.
engine:
    sh editor/build-engine.sh

# Rebuild the Manager Timeline preview engine as WebAssembly.
wasm:
    sh manager/build-wasm.sh

# Rebuild the native engine and run the full Python test suite.
test: engine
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

# Provision and flash one stand over USB (pass --port, --number, --replace, --manager, ...).
flash *args:
    {{python}} firmware/provision.py {{args}}

# Flash stands one after another keeping the saved test network (--loop).
flash-loop *args:
    {{python}} firmware/provision.py --loop {{args}}

# Flash one stand and prompt once for a new test network (--wifi).
flash-wifi *args:
    {{python}} firmware/provision.py --wifi {{args}}

# Flash stands one after another and set the same new test network on each (--loop --wifi).
flash-loop-wifi *args:
    {{python}} firmware/provision.py --loop --wifi {{args}}

# Install the signed build on an existing provisioned stand over USB (needs its port).
upgrade port:
    {{python}} -m firmware.upgrade --build {{signed_build}} --public-key {{keys}}/firmware_public.pem --port {{port}}
