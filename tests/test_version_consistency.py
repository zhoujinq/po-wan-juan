import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionConsistencyTests(unittest.TestCase):
    def setUp(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8")
        self.version = re.search(r"^# 破万卷（v(\d+\.\d+\.\d+)）\s*$", skill, re.MULTILINE).group(1)

    def test_site_and_docs_match_skill_version(self):
        v = self.version
        idx = (ROOT / "index.html").read_text(encoding="utf-8")
        mirror = (ROOT / "破万卷.html").read_text(encoding="utf-8")
        self.assertEqual(idx, mirror)
        self.assertIn(f'<meta name="version" content="{v}">', idx)
        self.assertIn(f"<title>破万卷 v{v} ", idx)
        self.assertIn(f"公开演示 v{v}", idx)
        self.assertIn("scroll-margin-top:", idx)
        buttons = re.findall(r"<button\b[^>]*>", idx)
        self.assertGreaterEqual(len(buttons), 9)
        for tag in buttons:
            self.assertIn('type="button"', tag)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"GitHub Pages 公开入口（v{v}）", readme)
        self.assertIn(f"po-wan-juan-skill-v{v}.zip", readme)
        adapter = (ROOT / "po-wan-juan" / "adapters" / "grok-bot.md").read_text(encoding="utf-8")
        self.assertIn(f"po-wan-juan-skill-v{v}.zip", adapter)

    def test_default_and_explicit_package_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = str(ROOT / "tools" / "build_skill_zip.py")
            for extra, expected in (([], self.version), (["--version", "9.8.7"], "9.8.7")):
                subprocess.run([sys.executable, script, "--out", tmp, *extra], check=True, capture_output=True)
                archive = Path(tmp) / f"po-wan-juan-skill-v{expected}.zip"
                self.assertTrue(archive.is_file())
                with zipfile.ZipFile(archive) as zf:
                    self.assertIn("po-wan-juan/SKILL.md", zf.namelist())
                digest = hashlib.sha256(archive.read_bytes()).hexdigest()
                self.assertTrue(Path(str(archive) + ".sha256").read_text(encoding="utf-8").startswith(digest))

    def test_default_package_follows_skill_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tools").mkdir()
            (root / "po-wan-juan").mkdir()
            (root / "po-wan-juan" / "SKILL.md").write_text("# 破万卷（v3.2.1）\n", encoding="utf-8")
            script = root / "tools" / "build_skill_zip.py"
            script.write_bytes((ROOT / "tools" / "build_skill_zip.py").read_bytes())
            subprocess.run([sys.executable, str(script)], check=True, capture_output=True)
            self.assertTrue((root / "dist" / "po-wan-juan-skill-v3.2.1.zip").is_file())


if __name__ == "__main__":
    unittest.main()
