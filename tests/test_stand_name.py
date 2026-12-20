import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manager.stand_name import COLORS, LIGHTS, network_name


class StandName(unittest.TestCase):
    def test_firmware_word_tables_build_without_manager_dependencies(self):
        source = Path(__file__).resolve().parents[1] / "manager" / "stand_name.py"
        with tempfile.TemporaryDirectory() as folder:
            header = Path(folder) / "stand_words.h"
            subprocess.run([sys.executable, "-IS", source, header], check=True)
            lines = header.read_text().splitlines()
        for line, words in zip(lines, (COLORS, LIGHTS), strict=True):
            self.assertIn(", ".join(f'"{word}"' for word in words), line)

    def test_expanded_names_fit_hotspot_and_hostname_buffers(self):
        self.assertEqual(len(set(COLORS)) * len(set(LIGHTS)), 4096)
        longest = f"{max(COLORS, key=len)} {max(LIGHTS, key=len)}"
        with patch("manager.stand_name.friendly_name", return_value=longest):
            self.assertLessEqual(len(network_name("ffffffffffff").encode("ascii")), 31)
