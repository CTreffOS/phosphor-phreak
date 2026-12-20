from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
DESIGN = yaml.safe_load((ROOT / "DESIGN.md").read_text().split("---", 2)[1])
MANAGER = (ROOT / "manager/frontend/src/manager.css").read_text()


class ManagerDesignTest(unittest.TestCase):
    def test_palette(self):
        for token, color in DESIGN["colors"].items():
            with self.subTest(token=token):
                name = "leaf" if token == "primary" else token.removeprefix("dark-")
                self.assertRegex(MANAGER, rf"--{name}:\s*{color};")

    def test_typefaces(self):
        for role, selector in (("heading", ".section"), ("body", "body")):
            with self.subTest(selector=selector):
                family = re.escape(DESIGN["typography"][role]["fontFamily"])
                pattern = rf'{re.escape(selector)}\s*{{[^}}]*font:[^;]*\s"?{family}"?,'
                self.assertRegex(MANAGER, pattern)
