"""v1.7.1 门控：执行卡版本必须跟上发版。

执行卡标题版本 == SKILL.md 版本 == windows-reminder.ps1 的 $ScriptVersion == show-result.ps1 头部版本
== powanjuan VERSION；执行卡不得再写「不猜我的情绪和动机」；打印出的执行卡不得残留 {{VERSION}}。
"""

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
CARD = SKILL / "references" / "daily-run-prompt.md"
REMINDER = SKILL / "scripts" / "windows-reminder.ps1"
SHOW_RESULT = SKILL / "scripts" / "show-result.ps1"


def skill_version() -> str:
    m = re.search(r"^# 破万卷（v(\d+\.\d+\.\d+)）", (SKILL / "SKILL.md").read_text(encoding="utf-8-sig"), re.M)
    assert m, "SKILL.md 标题里没有版本号"
    return m.group(1)


def script_version() -> str:
    m = re.search(r"\$ScriptVersion\s*=\s*'(\d+\.\d+\.\d+)'", REMINDER.read_text(encoding="utf-8-sig"))
    assert m, "windows-reminder.ps1 没有 $ScriptVersion"
    return m.group(1)


def header_version(path: Path) -> str:
    first = path.read_text(encoding="utf-8-sig").splitlines()[0]
    m = re.search(r"v(\d+\.\d+\.\d+)", first)
    assert m, f"{path.name} 第 1 行没有版本号：{first}"
    return m.group(1)


def rendered_card_title_version() -> str:
    text = CARD.read_text(encoding="utf-8-sig").replace("{{VERSION}}", script_version())
    m = re.search(r"^# 破万卷 · 今日执行卡（v(\d+\.\d+\.\d+)）", text, re.M)
    assert m, "执行卡标题不是「# 破万卷 · 今日执行卡（vX.Y.Z）」"
    return m.group(1)


class CardVersionGate(unittest.TestCase):
    def test_versions_are_consistent(self):
        sys.path.insert(0, str(SKILL / "scripts"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("pwj_v171", SKILL / "scripts" / "powanjuan.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        versions = {
            "执行卡标题": rendered_card_title_version(),
            "SKILL.md": skill_version(),
            "windows-reminder $ScriptVersion": script_version(),
            "windows-reminder 头部": header_version(REMINDER),
            "show-result 头部": header_version(SHOW_RESULT),
            "powanjuan VERSION": mod.VERSION,
        }
        self.assertEqual(len(set(versions.values())), 1, versions)

    def test_card_template_uses_rendered_version(self):
        self.assertIn("{{VERSION}}", CARD.read_text(encoding="utf-8-sig").splitlines()[0])

    def test_card_drops_old_no_judgment_phrase(self):
        self.assertNotIn("不猜我的情绪和动机", CARD.read_text(encoding="utf-8-sig"))

    def test_card_has_v17_judgment_rule(self):
        text = CARD.read_text(encoding="utf-8-sig")
        self.assertIn("今日摘要第一句要下一个判断", text)
        self.assertIn("有依据的判断要写", text)

    def test_printed_card_has_no_placeholder(self):
        engine = shutil.which("powershell") or shutil.which("pwsh")
        if not engine:
            self.skipTest("no PowerShell")
        done = subprocess.run([engine, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(REMINDER),
                               "-PrintPrompt", "-NoAutoZip"], capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("{{VERSION}}", done.stdout)
        self.assertIn(f"今日执行卡（v{script_version()}）", done.stdout)
        self.assertNotIn("不猜我的情绪和动机", done.stdout)


if __name__ == "__main__":
    unittest.main()
