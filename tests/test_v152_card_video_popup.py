"""v1.5.2：执行卡不带 zip 路径（路径在上一条消息）、视频默认不解析 / --video 才解析、提醒弹窗单实例。

全部虚构数据与 mock，不触网；弹窗单实例测试只在 Windows 上跑，且只对测试自己启动的假弹窗进程操作。
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "po-wan-juan" / "scripts"
sys.path.insert(0, str(ROOT / "tests"))


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_v152", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


powanjuan = load("powanjuan")


class CardWithoutZipTests(unittest.TestCase):
    def test_template_has_no_zip_placeholder_and_points_to_previous_message(self):
        text = (ROOT / "po-wan-juan" / "references" / "daily-run-prompt.md").read_text(encoding="utf-8")
        self.assertNotIn("{{ZIP_PATH}}", text)
        self.assertIn("路径从上一条消息里取", text)
        self.assertIn("解析视频", text)
        self.assertIn("视频未解析", text)

    def test_render_never_injects_zip_even_with_auto_zip(self):
        import zipfile
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "WeChatBridge" / "Inbox" / "Ready" / "a" / "files"
            folder.mkdir(parents=True)
            z = folder / "聊天记录_20261210_220000.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("聊天记录.txt", "·我\n2026年12月10日 10:00\n想法\n")
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = temp
            try:
                text = powanjuan.render_daily_run_card(skill_dir=str(ROOT / "po-wan-juan"), data_root="/tmp/d",
                                                       day="2026-12-10", auto_zip=True)
                text2 = powanjuan.render_daily_run_card(skill_dir=str(ROOT / "po-wan-juan"), data_root="/tmp/d",
                                                        day="2026-12-10", zip_path=str(z))
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old
        for card in (text, text2):
            self.assertNotIn(".zip", card)
            self.assertNotIn("{{", card)

    def test_skill_documents_both_video_modes_with_commands(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("视频两种模式", skill)
        self.assertIn("--video", skill)
        self.assertIn("视频未解析（默认模式）", skill)


class ExplodingBC:
    def __getattr__(self, name):
        raise AssertionError(f"默认模式不应调用 bili_cc.{name}")


class FakeVT:
    def ytdlp_command(self, config=None):
        raise AssertionError("默认模式不应调用 yt-dlp")

    def find_ffmpeg(self, config=None, name="ffmpeg", environ=None):
        raise AssertionError("默认模式不应调用 ffmpeg")

    def asr_available(self, config=None):
        raise AssertionError("默认模式不应调用 ASR")


class VideoModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.saved = dict(powanjuan._VIDEO_TOOLS)
        self.addCleanup(lambda: (powanjuan._VIDEO_TOOLS.clear(), powanjuan._VIDEO_TOOLS.update(self.saved)))

    def test_default_mode_marks_video_links_without_touching_tools(self):
        powanjuan._VIDEO_TOOLS["mod"] = FakeVT()
        for url in ("https://www.bilibili.com/video/BV1fictiona1/", "https://www.youtube.com/watch?v=fictional"):
            out = powanjuan.extract_one_item(self.root, date(2026, 12, 10),
                                             {"id": "20261210-001", "type": "link", "url": url, "title": "虚构视频标题"},
                                             {"video": {"default_mode_title": False}}, 30, None, ExplodingBC())
            self.assertEqual(out["status"], "视频未解析（默认模式）")
            self.assertEqual(out["title"], "虚构视频标题")
            self.assertFalse(powanjuan.is_unread(out))

    def test_default_mode_video_file(self):
        powanjuan._VIDEO_TOOLS["mod"] = FakeVT()
        base = self.root / "inbox" / "2026-12-10" / "解压" / "附件"
        base.mkdir(parents=True)
        (base / "v.mp4").write_bytes(b"fake")
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 10),
                                         {"id": "20261210-002", "type": "image", "carrier": "视频文件", "path": "附件/v.mp4"},
                                         {}, 30, None, None)
        self.assertEqual(out["status"], "视频未解析（默认模式）")
        self.assertFalse(powanjuan.is_unread(out))

    def test_video_flag_enables_chain(self):
        class BC:
            def fetch_subtitle(self, *a, **k):
                return {"ok": True, "level": "cc", "lan": "zh-CN", "bvid": "BV1fictiona1", "text_file": None}
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 10),
                                         {"id": "20261210-003", "type": "link", "url": "https://www.bilibili.com/video/BV1fictiona1/"},
                                         {"_video_parse": True}, 30, None, BC())
        self.assertTrue(out["status"].startswith("全文已读（UP主CC字幕）"))

    def test_channels_link_still_manual(self):
        out = powanjuan.extract_one_item(self.root, date(2026, 12, 10),
                                         {"id": "20261210-004", "type": "link", "url": "https://weixin.qq.com/sph/fictional"},
                                         {}, 30, None, None)
        self.assertEqual(out["status"], "需人工（视频号）")

    def test_materials_lists_skipped_videos_as_not_unread(self):
        section = powanjuan.materials_section(date(2026, 12, 10), [
            {"id": "20261210-005", "status": "视频未解析（默认模式）"}])
        self.assertIn("未读：无。", section)
        self.assertIn("视频未解析（默认模式） 005", section)

    def test_video_recheck_only_with_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            f = Path(temp) / "x.json"
            f.write_text(json.dumps({"status": "视频未解析（默认模式）"}), encoding="utf-8")
            item = {"type": "link", "url": "https://www.bilibili.com/video/BV1fictiona1/"}
            self.assertTrue(powanjuan.video_recheck(f, item, True))
            self.assertFalse(powanjuan.video_recheck(f, item, False))

    def test_parser_has_video_flag(self):
        args = powanjuan.build_parser().parse_args(["run-daily", "--root", "x", "--video"])
        self.assertTrue(args.video)
        args = powanjuan.build_parser().parse_args(["run-daily", "--root", "x"])
        self.assertFalse(args.video)


POWERSHELL = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


@unittest.skipUnless(os.name == "nt" and POWERSHELL.is_file(), "需要 Windows PowerShell 5.1")
class ReminderSingleInstanceTests(unittest.TestCase):
    def run_ps(self, *args, timeout=90):
        return subprocess.run([str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               str(SCRIPTS / "windows-reminder.ps1"), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)

    def fake_popup(self, temp: Path, name: str, show: bool = True):
        script = temp / name
        script.write_text("param([switch]$ShowReminder)\nStart-Sleep -Seconds 120\n", encoding="utf-8")
        args = [str(POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        if show:
            args.append("-ShowReminder")
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc

    def test_new_popup_closes_older_reminder_only(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            root = temp / "data"
            (root / "runtime").mkdir(parents=True)
            older = self.fake_popup(temp, "daily-reminder.ps1")
            other = self.fake_popup(temp, "other-tool.ps1", show=False)
            time.sleep(1.5)
            (root / "runtime" / "reminder-popup.pid").write_text(str(older.pid), encoding="ascii")
            done = self.run_ps("-CloseOlderOnly", "-DataRoot", str(root))
            self.assertEqual(done.returncode, 0, done.stderr)
            data = json.loads(done.stdout.strip().splitlines()[-1])
            self.assertIn(older.pid, data["closed"])
            older.wait(timeout=10)
            self.assertIsNone(other.poll(), "别的进程不能被关")
            self.assertFalse((root / "runtime" / "reminder-popup.pid").exists())

    def test_fallback_scan_when_pid_file_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            root = temp / "data"
            (root / "runtime").mkdir(parents=True)
            older = self.fake_popup(temp, "windows-reminder.ps1")
            time.sleep(1.5)
            done = self.run_ps("-CloseOlderOnly", "-DataRoot", str(root))
            data = json.loads(done.stdout.strip().splitlines()[-1])
            self.assertIn(older.pid, data["closed"])

    def test_script_never_kills_process_tree(self):
        text = (SCRIPTS / "windows-reminder.ps1").read_text(encoding="utf-8-sig")
        self.assertNotIn("taskkill", text.lower())
        self.assertNotIn("-T\n", text)
        self.assertIn("Stop-Process -Id $oldPid -Force", text)
        self.assertIn("Local\\PoWanJuanReminderPopup", text)


if __name__ == "__main__":
    unittest.main()
