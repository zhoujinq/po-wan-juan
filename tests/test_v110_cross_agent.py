"""v1.1.0 测试：冻结写法标准（金标准必过、反例必挂）、finish-daily 收尾、跨平台弹窗、
跨 Agent 接入层一致性、版本与隐私守卫。

全部用虚构数据与临时目录；弹窗一律 mock（不真弹窗、不起 PowerShell）。
"""

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import v16_support  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SCRIPT = SKILL / "scripts" / "powanjuan.py"
SPEC = importlib.util.spec_from_file_location("powanjuan_v110", SCRIPT)
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

GOLD = sorted((SKILL / "references" / "gold").glob("gold-*.md"))
INPUTS = sorted((SKILL / "references" / "gold").glob("input-*.txt"))
COUNTER = {p.stem: p for p in (SKILL / "references" / "counter").glob("counter-*.md")}


def call(function, **kwargs):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = function(SimpleNamespace(**kwargs))
    return code, json.loads(output.getvalue())


def validate(path, strict=True):
    return call(powanjuan.command_validate_daily, file=str(path), limit=400, strict=strict)


def rules(result):
    return {v["rule"] for v in result["violations"]}


class GoldStandardTests(unittest.TestCase):
    def test_three_gold_examples_with_inputs(self):
        self.assertEqual(len(GOLD), 3)
        self.assertEqual(len(INPUTS), 3)

    def test_gold_pass_strict(self):
        for path in GOLD:
            code, result = validate(path)
            self.assertEqual(code, 0, f"{path.name}: {rules(result)}")
            self.assertTrue(result["strict"])
            self.assertTrue(result["v16_layers"], path.name)
            self.assertGreaterEqual(result["count_non_whitespace"], 120, path.name)
            self.assertLessEqual(result["count_non_whitespace"], 400, path.name)

    def test_gold_follow_three_layer_skeleton(self):
        dv = powanjuan.daily_v16()
        for path in GOLD:
            body, fmt = powanjuan.split_daily_body(path.read_text(encoding="utf-8"))
            self.assertEqual(fmt, "new")
            layers = dv.parse_layers(body)
            self.assertEqual([x for x in layers["order"] if x in dv.LAYERS], list(dv.LAYERS))
            self.assertNotIn("小动作", body)
            self.assertNotIn("今天最值得带走", body)
            self.assertLessEqual(len(re.findall(r"行动[：:]", layers[dv.LAYER_SUMMARY])), 1)
            items = dv.gain_items(layers[dv.LAYER_GAINS])
            self.assertTrue(8 <= len(items) <= 15)
            self.assertLessEqual(dv.compact_len(layers[dv.LAYER_GAINS]), 1000)

    def test_gold_gains_cite_companion_notes(self):
        """金标准的每个来源编号都能在同名虚构笔记里找到（两阶段：先笔记后撰写）。"""
        dv = powanjuan.daily_v16()
        for path in GOLD:
            index = path.stem.split("-")[1]
            notes_path = next((SKILL / "references" / "gold").glob(f"notes-{index}-*.json"))
            notes = json.loads(notes_path.read_text(encoding="utf-8"))
            ids = {dv.short_id(n["id"]) for n in notes}
            for note in notes:
                self.assertEqual(dv.validate_note(note), [], f"{notes_path.name}: {note['id']}")
            body, _ = powanjuan.split_daily_body(path.read_text(encoding="utf-8"))
            self.assertTrue(set(dv.refs_in(body)) <= ids, path.name)
            self.assertEqual(set(dv.refs_in(body)), ids, f"{path.name}: 每条笔记都要在收获或档案出现")

    def test_gold_lead_quotes_users_own_note(self):
        """金标准开头那句判断来自虚构输入里用户自己写给自己的随笔。"""
        for gold, raw in zip(GOLD, INPUTS):
            body, _ = powanjuan.split_daily_body(gold.read_text(encoding="utf-8"))
            notes = [line.strip() for line in raw.read_text(encoding="utf-8").splitlines()
                     if line.strip() and not line.startswith(("http", "20", "【", "附件"))]
            self.assertTrue(any(re.split(r"[。！？]", note)[0] in body for note in notes), gold.name)

    def test_gold_inputs_are_parseable_fictional_exports(self):
        for raw in INPUTS:
            text = raw.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("【虚构示例】"))
            self.assertIn("FAKE-GOLD", text)
            messages = powanjuan.parse_messages(text, raw.name)
            self.assertGreaterEqual(len(messages), 6, raw.name)

    def test_counter_examples_fail_strict(self):
        self.assertGreaterEqual(len(COUNTER), 6)
        expected = {
            "counter-1-digest": {"digest_phrase", "v16_structure"},
            "counter-2-placeholder": {"placeholder", "banned_small_action"},
            "counter-3-title-stuffed": {"title_marks", "count_phrase", "suggest_read", "skippable"},
            "counter-4-generic-lecture": {"v16_structure"},
            "counter-5-v152-coach-errors": {"v16_structure", "banned_small_action", "banned_fixed_lead",
                                            "loss_frame", "forced_uplift", "contrived_action", "emotion_guess"},
            "counter-6-v16-shell-same-errors": {"loss_frame", "forced_uplift", "contrived_action", "emotion_guess"},
            "counter-7-v16-parallel-restatement": {"summary_lead_not_judgment", "summary_parallel_restatement"},
        }
        for stem, must in expected.items():
            code, result = validate(COUNTER[stem])
            self.assertEqual(code, 2, stem)
            self.assertTrue(must <= rules(result), f"{stem}: {rules(result)}")

    def test_strict_catches_what_legacy_rules_missed(self):
        code, _ = validate(COUNTER["counter-6-v16-shell-same-errors"], strict=False)
        self.assertEqual(code, 0)
        code, _ = validate(COUNTER["counter-6-v16-shell-same-errors"], strict=True)
        self.assertEqual(code, 2)

    def test_violations_never_echo_body_text(self):
        code, result = validate(COUNTER["counter-3-title-stuffed"])
        dumped = json.dumps(result["violations"], ensure_ascii=False)
        self.assertNotIn("虚构：", dumped)

    def test_fictional_example_daily_passes_strict(self):
        code, result = validate(ROOT / "examples" / "日摘-虚构示例.md")
        self.assertEqual(code, 0, rules(result))


class StrictRuleUnitTests(unittest.TestCase):
    GOOD = v16_support.three_layer_body(["001", "002"])

    def build(self, body, rest="**今日材料**\n- 虚构"):
        return (f"# 破万卷日报 2026-11-10\n\n## 今日摘要\n\n{body}\n\n---\n\n"
                f"## 以下为非正文信息\n\n{rest}\n")

    def check(self, body, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "d.md"
            path.write_text(self.build(body, **kw), encoding="utf-8")
            return validate(path)

    def test_good_passes(self):
        code, result = self.check(self.GOOD)
        self.assertEqual(code, 0, rules(result))

    def test_each_rule_triggers(self):
        summary = v16_support.SUMMARY
        cases = {
            "url_in_body": self.GOOD.replace(summary, summary + "见 https://example.com/x"),
            "path_in_body": self.GOOD.replace(summary, summary + "存在 C:\\demo\\x.md"),
            "digest_phrase": self.GOOD.replace(summary, "今日要闻：" + summary),
            "too_many_actions": self.GOOD.replace(summary, summary + "行动：一。行动：二。"),
            "summary_has_source": self.GOOD.replace(summary, summary + "〔001〕"),
            "summary_too_long": self.GOOD.replace(summary, summary * 5),
            "banned_small_action": self.GOOD.replace(summary, summary + "小动作：写一句。"),
            "banned_fixed_lead": self.GOOD.replace(summary, "今天最值得带走的是：" + summary),
            "gains_count": v16_support.three_layer_body(["001"], gains=7),
            "v16_structure": summary,
        }
        for rule, body in cases.items():
            code, result = self.check(body)
            self.assertEqual(code, 2, rule)
            self.assertIn(rule, rules(result))

    def test_missing_materials(self):
        code, result = self.check(self.GOOD, rest="**统计**\n- 虚构")
        self.assertIn("missing_materials", rules(result))

    def test_legacy_format_rejected_in_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "d.md"
            path.write_text(v16_support.SUMMARY + "\n\n---\n\n今日材料", encoding="utf-8")
            code, result = validate(path)
        self.assertEqual(code, 2)
        self.assertIn("legacy_format", rules(result))

    def test_writing_brief_points_to_standard_and_gold(self):
        brief = powanjuan.writing_brief(None, "daily")
        self.assertTrue(Path(brief["standard_file"]).is_file())
        self.assertEqual(len(brief["gold_examples"]), 3)
        self.assertIn("finish-daily", brief["finish_command"])
        self.assertTrue(any("小动作" in f for f in brief["forbidden"]))


class FinishDailyTests(unittest.TestCase):
    """run-daily → 写正文 → finish-daily：不过不弹窗；过了写摘要并只弹一次。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-v110-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        # 虚构输入只含随笔，不触网
        md = ("**虚构用户** · 2026-11-10 12:03\n\n先做小，再做大。别想着一版就惊艳所有人。\n\n"
              "**虚构用户** · 2026-11-10 14:30\n\n今天评审会上把导出报表那块砍了。\n")
        self.zip = Path(self.temp.name) / "feed.zip"
        with zipfile.ZipFile(self.zip, "w") as handle:
            handle.writestr("虚构聊天.md", md)
        code, self.run_result = call(powanjuan.command_run_daily, root=str(self.root), zip=str(self.zip),
                                     date="2026-11-10", budget=600, item_timeout=30)
        self.assertEqual(code, 0)
        self.daily = Path(self.run_result["daily"])

    def finish(self, **extra):
        kwargs = dict(root=str(self.root), date="2026-11-10", limit=400, agent_seconds=900.0,
                      archive_dir=None, no_popup=False)
        kwargs.update(extra)
        return call(powanjuan.command_finish_daily, **kwargs)

    def write_body(self, body=None):
        v16_support.make_deliverable(powanjuan, self.root, self.daily, "2026-11-10")

    def test_placeholder_draft_blocks_popup(self):
        with mock.patch.object(powanjuan, "show_result_popup") as popup:
            code, result = self.finish()
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "validate")
        self.assertIn("placeholder", rules(result))
        popup.assert_not_called()
        self.assertFalse((self.root / "state" / "summary-2026-11-10.json").exists())

    def test_final_body_passes_and_pops_once(self):
        self.write_body()
        fake = {"method": "windows", "shown": True, "message": "x", "title": powanjuan.POPUP_TITLE}
        with mock.patch.object(powanjuan, "show_result_popup", return_value=fake) as popup:
            code, result = self.finish()
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        popup.assert_called_once()
        summary = json.loads(Path(result["summary_path"]).read_text(encoding="utf-8"))
        self.assertEqual(summary["body_status"], "final")
        self.assertEqual(summary["agent_seconds"], 900.0)
        self.assertEqual(summary["messages_new"], 2)

    def test_no_popup_flag(self):
        self.write_body()
        with mock.patch.object(powanjuan, "show_result_popup") as popup:
            code, result = self.finish(no_popup=True)
        self.assertEqual(code, 0)
        popup.assert_not_called()
        self.assertIn("时间范围", result["popup"]["message"])

    def test_missing_daily(self):
        self.daily.unlink()
        code, result = self.finish()
        self.assertEqual(code, 2)


class MigrateArchiveDirTests(unittest.TestCase):
    def test_migrate_fills_null_archive_dir_but_keeps_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            call(powanjuan.command_init, root=str(root), timezone="Asia/Shanghai")
            target = str(Path(tmp) / "store")
            code, result = call(powanjuan.command_migrate_config, root=str(root), archive_dir=target)
            self.assertEqual(code, 0)
            config = json.loads((root / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config["archive_dir"], target)
            config["archive_dir"] = ""
            (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
            call(powanjuan.command_migrate_config, root=str(root), archive_dir=target)
            config = json.loads((root / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config["archive_dir"], "")


class PopupTests(unittest.TestCase):
    SUMMARY = {"elapsed_pipeline_seconds": 12.5, "agent_seconds": 905, "range_start": "2026-11-10 08:41",
               "range_end": "2026-11-10 21:47", "messages_new": 7, "messages_dup": 1, "articles": 2,
               "image_text": 0, "videos": 1, "notes": 4, "images": 0, "body_status": "final",
               "daily_path": "<数据目录>/daily/2026-11-10.md"}

    def test_message_matches_windows_wording(self):
        text = powanjuan.result_message(self.SUMMARY)
        self.assertEqual(text.splitlines()[0], "端到端耗时：15 分 5 秒")
        self.assertIn("时间范围：2026-11-10 08:41 至 2026-11-10 21:47", text)
        self.assertEqual(text.splitlines()[1], "分析资料 7 条：文章 2 篇｜图文 0 条｜视频 1 个｜你给自己的随笔 4 条｜贴图 0 张")
        self.assertIn("去重跳过 1 条", text)
        self.assertNotIn("正文待 Agent 撰写", text)
        ps1 = (SKILL / "scripts" / "show-result.ps1").read_text(encoding="utf-8-sig")
        for fragment in ("端到端耗时：", "时间范围：", "分析资料 ", "你给自己的随笔", "去重跳过", "日报："):
            self.assertIn(fragment, ps1)

    def test_method_selection(self):
        with mock.patch.object(powanjuan.sys, "platform", "win32"):
            self.assertEqual(powanjuan.popup_method({}), "windows")
        with mock.patch.object(powanjuan.sys, "platform", "darwin"), \
                mock.patch.object(powanjuan.shutil, "which", return_value="/usr/bin/osascript"):
            self.assertEqual(powanjuan.popup_method({}), "macos")
        with mock.patch.object(powanjuan.sys, "platform", "linux"), \
                mock.patch.object(powanjuan.shutil, "which", return_value="/usr/bin/notify-send"):
            self.assertEqual(powanjuan.popup_method({"DISPLAY": ":0"}), "linux")
            self.assertEqual(powanjuan.popup_method({}), "stdout")
        self.assertEqual(powanjuan.popup_method({"POWANJUAN_POPUP": "none"}), "none")

    def test_windows_popup_is_non_blocking(self):
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "windows"}), \
                mock.patch.object(powanjuan.subprocess, "Popen", **{"return_value.poll.return_value": None}) as popen, \
                mock.patch.object(powanjuan.subprocess, "run") as run, \
                mock.patch.object(powanjuan, "popup_window_visible", return_value=True):
            info = powanjuan.show_result_popup(self.SUMMARY, "summary.json")
        self.assertTrue(info["shown"])
        run.assert_not_called()
        cmd = popen.call_args[0][0]
        self.assertIn("-SummaryPath", cmd)
        self.assertTrue(any(str(c).endswith("show-result.ps1") for c in cmd))

    def test_macos_and_linux_and_stdout(self):
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "macos"}), \
                mock.patch.object(powanjuan.subprocess, "Popen") as popen:
            info = powanjuan.show_result_popup(self.SUMMARY, "s.json")
        self.assertEqual(popen.call_args[0][0][0], "osascript")
        self.assertTrue(info["shown"])
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "linux"}), \
                mock.patch.object(powanjuan.subprocess, "run") as run:
            info = powanjuan.show_result_popup(self.SUMMARY, "s.json")
        self.assertEqual(run.call_args[0][0][0], "notify-send")
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "stdout"}):
            info = powanjuan.show_result_popup(self.SUMMARY, "s.json")
        self.assertEqual(info["method"], "stdout")
        self.assertFalse(info["shown"])
        self.assertIn("去重跳过", info["message"])

    def test_popup_failure_falls_back_to_stdout(self):
        with mock.patch.dict("os.environ", {"POWANJUAN_POPUP": "macos"}), \
                mock.patch.object(powanjuan.subprocess, "Popen", side_effect=OSError("no gui")):
            info = powanjuan.show_result_popup(self.SUMMARY, "s.json")
        self.assertEqual(info["method"], "stdout")
        self.assertIn("message", info)

    def test_cli_exposes_finish_and_strict(self):
        parser = powanjuan.build_parser()
        args = parser.parse_args(["finish-daily", "--root", "x", "--date", "2026-11-10"])
        self.assertIs(args.func, powanjuan.command_finish_daily)
        args = parser.parse_args(["validate-daily", "--file", "x", "--strict"])
        self.assertTrue(args.strict)


class AdapterTests(unittest.TestCase):
    ADAPTERS = ("grok-bot.md", "doubao-work.md", "workbuddy.md", "generic-agent.md")

    def test_adapters_point_to_same_source(self):
        for name in self.ADAPTERS:
            path = SKILL / "adapters" / name
            self.assertTrue(path.is_file(), name)
            text = path.read_text(encoding="utf-8")
            self.assertIn("破万卷：这是今天的聊天记录", text, name)
            self.assertTrue("finish-daily" in text or "generic-agent.md" in text, name)
        for name in ("doubao-work.md", "generic-agent.md"):
            text = (SKILL / "adapters" / name).read_text(encoding="utf-8")
            for must in ("SKILL.md", "coach-writing-standard.md", "gold", "run-daily", "finish-daily", "notes-run", "judge-run", "今日收获"):
                self.assertIn(must, text, f"{name} 缺 {must}")
                self.assertNotIn("小动作", text, name)

    def test_skill_md_declares_unified_loop(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for must in ("跨 Agent 统一交付", "finish-daily", "--strict", "references/gold/", "adapters/", "最多 3 轮"):
            self.assertIn(must, text)

    def test_readme_quickstart_for_three_agents(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for must in ("Grok Bot", "豆包工作", "Workbuddy", "finish-daily"):
            self.assertIn(must, text)


class PrivacyAndHygieneTests(unittest.TestCase):
    def test_stray_private_notes_removed(self):
        for name in ("11-30水一篇", "需求草稿.txt"):
            self.assertFalse((ROOT / name).exists(), name)

    def test_gold_and_counter_are_fictional(self):
        for path in list(GOLD) + list(COUNTER.values()):
            text = path.read_text(encoding="utf-8")
            self.assertIn("虚构", text.splitlines()[0], path.name)
            for url in re.findall(r"https?://\S+", text):
                self.assertIn("FAKE", url, f"{path.name} 含非虚构链接")

    def test_no_secret_like_strings_in_skill(self):
        patterns = [re.compile(p) for p in (
            r"gh[pousr]_[A-Za-z0-9]{30,}", r"github_pat_[A-Za-z0-9_]{30,}", r"sk-[A-Za-z0-9]{20,}",
            r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"xox[baprs]-[A-Za-z0-9-]{10,}",
        )]
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
                continue
            if path.suffix not in {".md", ".py", ".ps1", ".cmd", ".txt", ".json", ".html", ".jsonl"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for pattern in patterns:
                self.assertIsNone(pattern.search(text), f"{path.name} 疑似含密钥")

    def test_no_real_phone_or_wxid(self):
        pattern = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)|wxid_[a-z0-9]{6,}", re.IGNORECASE)
        for path in SKILL.rglob("*"):
            if path.is_file() and path.suffix in {".md", ".txt", ".json"}:
                self.assertIsNone(pattern.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
