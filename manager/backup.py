"""Write a backup of the Manager to stdout: a tar of the database and the fleet key.

Safe while the Manager runs: SQLite's online backup copies a consistent
snapshot, including changes still in the write-ahead log.
"""

import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path

from .app import database_path, fleet_key_path


def main():
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "manager.sqlite3"
        source = sqlite3.connect(
            Path(database_path()).absolute().as_uri() + "?mode=ro", uri=True
        )
        target = sqlite3.connect(copy)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            tar.add(copy, "manager.sqlite3")
            tar.add(fleet_key_path(), "fleet_key")


if __name__ == "__main__":
    main()
