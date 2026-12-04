import re
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.html"


class SiteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.hrefs = []
        self.runtime_dependencies = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(values["id"])
        if tag == "a" and values.get("href"):
            self.hrefs.append(values["href"])
        if tag in {"script", "img", "iframe", "audio", "video", "source"} and values.get("src"):
            self.runtime_dependencies.append(values["src"])
        if tag == "link" and "stylesheet" in values.get("rel", ""):
            self.runtime_dependencies.append(values.get("href", ""))


class PublicSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX.read_text(encoding="utf-8")
        cls.parser = SiteParser()
        cls.parser.feed(cls.html)

    def test_ids_are_unique_and_internal_anchors_resolve(self):
        counts = Counter(self.parser.ids)
        self.assertEqual([key for key, value in counts.items() if value != 1], [])
        missing = [href for href in self.parser.hrefs if href.startswith("#") and href[1:] not in counts]
        self.assertEqual(missing, [])

    def test_no_external_runtime_dependency(self):
        self.assertEqual(self.parser.runtime_dependencies, [])
        self.assertNotIn("miaoda.feishu.cn", self.html)
        self.assertNotIn("doubao.link/app/", self.html)

    def test_demo_is_explicitly_fictional_and_local_only(self):
        self.assertIn("页面数据均为虚构示例", self.html)
        self.assertIn("个人数据只保存在你的本地目录", self.html)
        self.assertIn("公开演示 v1.2.0", self.html)
        self.assertGreaterEqual(self.html.count("虚构演示"), 4)

    def test_public_sources_do_not_contain_private_identifiers(self):
        # 禁用标识在运行时拼接，避免守卫文件自身字面量出现这些标识（公开仓库不留私人标识字面量）。
        forbidden = [
            "gavin" + "zhou",
            "astri" + "bot",
            "星尘" + "智能",
            "C:" + "\\Users\\",
            "D:" + "\\私人" + "资料\\",
            "open_" + "id",
            "user_" + "id",
        ]
        source_files = [
            path for path in ROOT.rglob("*")
            if path.is_file() and "tests" not in path.parts and path.suffix in {".html", ".md", ".py", ".ps1"}
        ]
        self.assertGreater(len(source_files), 8)
        for path in source_files:
            text = path.read_text(encoding="utf-8").lower()
            for marker in forbidden:
                self.assertNotIn(marker.lower(), text, f"{path.name} 含不应公开的标识")

    def test_skill_tree_is_complete(self):
        expected = [
            "SKILL.md",
            "README.md",
            "references/daily-loop.md",
            "references/carrier-workflows.md",
            "references/data-and-templates.md",
            "references/reading-and-evaluation.md",
            "references/daily-run-prompt.md",
            "scripts/powanjuan.py",
            "scripts/windows-reminder.ps1",
            "scripts/fetch_article.py",
            "scripts/bili_cc.py",
            "scripts/edge-debug-helper.ps1",
        ]
        for relative in expected:
            path = ROOT / "po-wan-juan" / relative
            self.assertTrue(path.is_file(), relative)
            self.assertGreater(path.stat().st_size, 100, relative)
        self.assertFalse((ROOT / "po-wan-juan" / "references" / "reading-card-template.md").exists())

    def test_version_tags_are_consistent_v1(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertIn("v1.2.0", skill)
        powanjuan = (ROOT / "po-wan-juan" / "scripts" / "powanjuan.py").read_text(encoding="utf-8-sig")
        self.assertIn('VERSION = "1.2.0"', powanjuan)
        # chat_archive 本轮未改行为，组件版本可保持 1.1.0
        archive = (ROOT / "po-wan-juan" / "scripts" / "chat_archive.py").read_text(encoding="utf-8-sig")
        self.assertIn('VERSION = "1.1.0"', archive)
        # B站 CDP 组件（bili_cc.py）本版未改动，保留自身组件版本 1.0.0
        bili = (ROOT / "po-wan-juan" / "scripts" / "bili_cc.py").read_text(encoding="utf-8-sig")
        self.assertIn('VERSION = "1.0.0"', bili)
        readme = (ROOT / "README.md").read_text(encoding="utf-8-sig")
        self.assertIn("v1.2.0", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8-sig")
        self.assertIn("v1.2.0", changelog)
        for page in ("index.html", "破万卷.html"):
            html = (ROOT / page).read_text(encoding="utf-8-sig")
            self.assertIn("v1.2.0", html)
            self.assertNotIn("v0.2.3", html)

    def test_no_cookie_values_anywhere_in_repository(self):
        # 模式在运行时拼接，守卫文件自身不留完整字面量。
        cookie_names = ["SESS" + "DATA", "bili" + "_jct", "Dede" + "UserID"]
        patterns = [
            re.compile(name + r"\s*[=:]\s*['\"]?[A-Za-z0-9%*,.\-]{12,}", re.IGNORECASE)
            for name in cookie_names
        ]
        patterns.append(re.compile(r"[Ss]et-[Cc]ookie:\s*\S{12,}"))
        files = [
            path for path in ROOT.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts and ".git" not in path.parts
            and path.suffix in {".html", ".md", ".py", ".ps1", ".json", ".jsonl", ".txt"}
        ]
        self.assertGreater(len(files), 8)
        for path in files:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            for pattern in patterns:
                self.assertIsNone(pattern.search(text), f"{path.name} 疑似含 cookie 值")

    def test_skill_files_do_not_leak_project_internal_terms(self):
        skill_files = [
            path for path in (ROOT / "po-wan-juan").rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        ]
        self.assertGreaterEqual(len(skill_files), 8)
        for path in skill_files:
            text = path.read_text(encoding="utf-8-sig").lower()
            self.assertIsNone(
                re.search(r"(?<![a-z0-9])m[0-5](?![a-z0-9])", text),
                f"{path.name} 含内部里程碑代号",
            )
            for marker in ["前身", "继承", "inherited-", "主人", "本版未实现", "《愿景》"]:
                self.assertNotIn(marker, text, f"{path.name} 含不应公开的内部表述：{marker}")

    def test_skill_declares_extraction_flow_and_user_chosen_root(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        for phrase in [
            "references/carrier-workflows.md",
            "references/daily-loop.md",
            "dedupe-items",
            "轻量抽取",
            "破万卷：这是今天的聊天记录",
    "请附上今天的微信聊天导出 zip",
    "没有新内容可以直接略过",
            "使用者选定",
        ]:
            self.assertIn(phrase, skill)

    def test_skill_declares_extracts_saved_not_pushed(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        for phrase in [
            "对话里只展示日摘正文",
            "抽取结果只落盘",
            "不逐条推送",
        ]:
            self.assertIn(phrase, skill)

    def test_skill_has_no_card_or_map_concept(self):
        skill_files = [
            path for path in (ROOT / "po-wan-juan").rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        ]
        self.assertGreaterEqual(len(skill_files), 8)
        for path in skill_files:
            text = path.read_text(encoding="utf-8-sig")
            self.assertNotIn("卡片", text, f"{path.name} 仍含卡片概念")
            self.assertNotIn("reading-card", text.lower(), f"{path.name} 仍含卡片模板引用")
            self.assertNotIn("cards/", text, f"{path.name} 仍含 cards 目录")
            self.assertNotIn("cards\\", text, f"{path.name} 仍含 cards 目录")
            self.assertNotIn("知识地图", text, f"{path.name} 仍含知识地图概念")
            self.assertNotIn("与你何干", text, f"{path.name} 仍含日摘旧字段")
            self.assertNotIn("地图未就绪", text, f"{path.name} 仍含地图占位字段")

    def test_skill_declares_fixed_pipeline_and_speed(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        for phrase in ["先去重", "并行", "轻量抽取", "合并", "30–60", "5–10"]:
            self.assertIn(phrase, skill)
        loop = (ROOT / "po-wan-juan" / "references" / "daily-loop.md").read_text(encoding="utf-8-sig")
        for phrase in ["串行", "长篇", "空转", "先去重"]:
            self.assertIn(phrase, loop)

    def test_skill_declares_optin_start_and_zip_feed(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        for phrase in [
            "启动每天破万卷",
            "停止每天破万卷",
            "选择加入",
            "zip",
            "跨天",
            "start-daily",
            "stop-daily",
            "memory/",
            "archive/",
            "1000",
            "不假装读过",
        ]:
            self.assertIn(phrase, skill)

    def test_daily_loop_reference_declares_parallel_and_budget(self):
        text = (ROOT / "po-wan-juan" / "references" / "daily-loop.md").read_text(encoding="utf-8-sig")
        for phrase in ["5–10", "30–60", "去重", "字幕", "识图", "子 Agent"]:
            self.assertIn(phrase, text)

    def test_examples_are_fictional_and_present(self):
        examples = ROOT / "examples"
        self.assertTrue((examples / "README.md").is_file())
        self.assertTrue((examples / "每日投喂-虚构示例.zip").is_file())
        self.assertTrue((examples / "日摘-虚构示例.md").is_file())
        readme = (examples / "README.md").read_text(encoding="utf-8-sig")
        self.assertIn("虚构", readme)

    def test_github_and_onboarding_paths_are_visible(self):
        self.assertGreaterEqual(self.html.count("https://github.com/zhoujinq/po-wan-juan"), 4)
        self.assertIn('data-copy-target="onboarding-prompt"', self.html)
        self.assertIn('id="onboarding-prompt"', self.html)
        self.assertIn("不要在我确认前修改长期偏好或创建系统任务", self.html)

    def test_accessibility_and_reduced_motion_are_present(self):
        self.assertIn(":focus-visible", self.html)
        self.assertIn("prefers-reduced-motion", self.html)
        self.assertIn('role="tablist"', self.html)
        self.assertIn('aria-live="polite"', self.html)

    def test_private_data_directories_are_not_in_repository(self):
        for name in ["inbox", "profile", "daily", "notes", "weekly", "memory", "state", "runtime"]:
            self.assertFalse((ROOT / name).exists(), name)


if __name__ == "__main__":
    unittest.main()
