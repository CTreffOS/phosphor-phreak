"""Export the standard ESP32-C3 build for the Manager's USB setup panel."""

import hashlib
import json
import sys
from pathlib import Path

from .provision import Build, IDENTITY_OFFSET, NVS


def export(build_directory, output):
    build = Build(build_directory)
    # Each flash file's region, ending before the next thing the browser must
    # not overwrite (NVS, the identity record, the second app slot). usb-stand.js
    # assumes this layout: fail the build if a partition change needs it updated.
    limits = {0: 0x8000, 0x8000: NVS.start, 0xf000: IDENTITY_OFFSET, 0x20000: 0x200000}
    if build.chip != "esp32c3" or build.files.keys() != limits.keys():
        raise ValueError("Unexpected USB setup flash layout.")
    if "--flash-size" not in build.write_flash_args or (
        build.write_flash_args[build.write_flash_args.index("--flash-size") + 1] != "4MB"
    ):
        raise ValueError("USB setup requires a 4 MB ESP32-C3 build.")

    version = json.loads((build.directory / "project_description.json").read_text())["project_version"]
    output.mkdir(parents=True, exist_ok=True)
    files = []
    for address, source in sorted(build.files.items()):
        data = source.read_bytes()
        if not 0 < len(data) <= limits[address] - address:
            raise ValueError(f"{source.name} does not fit its flash region.")
        name = f"{address:x}.bin"
        (output / name).write_bytes(data)
        files.append({"address": address, "name": name, "sha256": hashlib.sha256(data).hexdigest()})
    (output / "manifest.json").write_text(json.dumps({"version": version, "files": files}) + "\n")


if __name__ == "__main__":
    export(*map(Path, sys.argv[1:]))
