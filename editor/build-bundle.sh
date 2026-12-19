#!/bin/sh
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
output=${1:-PhosphorPhreak.flatpak}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
id=de.aufsteller.PhosphorPhreak
flatpak build-init "$tmp/app" "$id" org.gnome.Platform org.gnome.Platform 51
files=$tmp/app/files
install -Dm755 "$src/editor.py" "$files/bin/phosphor-phreak"
for module in plan show presets fleet studio workbench maintenance room_map releases simulation stand_name; do install -m644 "$src/$module.py" "$files/bin/"; done
install -m644 "$src/studio.css" "$src/studio-dark.css" "$files/bin/"
sh "$src/build-engine.sh" "$files/bin/libphosphor.so"
mkdir "$files/bin/fonts"
install -m644 "$src"/fonts/* "$files/bin/fonts/"
install -Dm644 "$src/$id.desktop" "$files/share/applications/$id.desktop"
install -Dm644 "$src/phosphor-phreak.svg" "$files/share/icons/hicolor/scalable/apps/$id.svg"
flatpak build-finish --socket=wayland --socket=fallback-x11 --share=ipc --share=network \
    --command=phosphor-phreak "$tmp/app"
flatpak build-export "$tmp/repo" "$tmp/app"
flatpak build-bundle --runtime-repo=https://flathub.org/repo/flathub.flatpakrepo \
    "$tmp/repo" "$output" "$id"
