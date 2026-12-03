#!/usr/bin/env bash
set -eu -o pipefail
cd -- "$(dirname -- "$0")"
inventory=${1:-flotte.txt}
hosts=()
while IFS= read -r line || [[ -n $line ]]; do
  read -r host extra <<< "${line%%#*}"
  [[ -n $host ]] || continue
  if [[ -n $extra || ! $host =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]]; then
    echo "Ungültiges Ziel: $line" >&2
    exit 1
  fi
  hosts+=("$host")
done < "$inventory"
if ((${#hosts[@]} == 0)); then
  echo "Keine Ziele in $inventory" >&2
  exit 1
fi
esphome compile aufsteller.yaml
for host in "${hosts[@]}"; do
  echo "OTA: $host"
  esphome upload aufsteller.yaml --device "$host"
done
