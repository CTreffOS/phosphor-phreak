from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
DESIGN = yaml.safe_load((ROOT / "DESIGN.md").read_text().split("---", 2)[1])
SRC = ROOT / "manager/frontend/src"
MANAGER = (SRC / "manager.css").read_text()


class ManagerDesignTest(unittest.TestCase):
    def test_palette(self):
        css = MANAGER
        for token, color in DESIGN["colors"].items():
            with self.subTest(token=token):
                name = "leaf" if token == "primary" else token.removeprefix("dark-")
                declaration = rf"--{name}:\s*{color};"
                self.assertRegex(MANAGER, declaration)
                css = re.sub(declaration, "", css)
        literal = re.compile(r"#[a-f0-9]{3,8}\b|\b(?:rgba?|hsla?|oklch|lab|lch|oklab|hwb|color)\(\s*[\d.]", re.I)
        for path in SRC.rglob("*"):
            if path.suffix not in {".css", ".ts", ".tsx"}:
                continue
            with self.subTest(file=path.name):
                source = css if path == SRC / "manager.css" else path.read_text()
                self.assertEqual(literal.findall(source), [], "Use a color token in manager.css")

    def test_typefaces(self):
        for role, selector in (("heading", ".section"), ("body", "body")):
            with self.subTest(selector=selector):
                family = re.escape(DESIGN["typography"][role]["fontFamily"])
                pattern = rf'{re.escape(selector)}\s*{{[^}}]*font:[^;]*\s"?{family}"?,'
                self.assertRegex(MANAGER, pattern)
