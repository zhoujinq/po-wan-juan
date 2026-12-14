"""v1.7.0 测试：摘要必须下判断（并列复述式摘要判不合格）、评审一票否决复述且看全部笔记与他的原话、
结果弹窗严格分行（第 1 行端到端耗时、第 2 行分析资料）、执行卡与交付不再要求在对话里贴摘要原文。

全部虚构数据与临时目录；本机私有回归（真实旧日报）只在设置 PWJ_PRIVATE_REGRESS 时运行，且只断言规则名。
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SPEC = importlib.util.spec_from_file_location("powanjuan_v170", SKILL / "scripts" / "powanjuan.py")
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)
dv = powanjuan.daily_v16()
COUNTER7 = SKILL / "references" / "counter" / "counter-7-v16-parallel-restatement.md"
GOLD = sorted((SKILL / "references" / "gold").glob("gold-*.md"))
SHOW_RESULT = SKILL / "scripts" / "show-result.ps1"
NEW_RULES = {"summary_lead_not_judgment", "summary_parallel_restatement"}


def validate(path, strict=True):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = powanjuan.command_validate_daily(SimpleNamespace(file=str(path), limit=400, strict=strict))
    return code, {v["rule"] for v in json.loads(out.getvalue())["violations"]}


def body_with_summary(summary: str) -> str:
    text = COUNTER7.read_text(encoding="utf-8-sig")
    head, rest = text.split("## 今日收获", 1)
    return "# 破万卷日报 2026-01-07\n\n## 今日摘要\n\n" + summary + "\n\n## 今日收获" + rest


class SummaryInsightRuleTests(unittest.TestCase):
    def test_parallel_restatement_counter_fails_strict(self):
        code, rules = validate(COUNTER7)
        self.assertEqual(code, 2)
        self.assertTrue(NEW_RULES <= rules, rules)

    def test_gold_examples_do_not_trip_new_rules(self):
        for path in GOLD:
            code, rules = validate(path)
            self.assertFalse(NEW_RULES & rules, f"{path.name}: {rules}")

    def test_judgment_lead_passes(self):
        good = ("你转给自己的那句「底线一松，路就走不远」，今天已经落进了你看机会的标准：要的不是光环，"
                "是能分到结果的位置。看技术方向也是同一个动作，这不是摇摆，是把方向和路径分开。")
        self.assertEqual(dv.summary_insight_violations(body_with_summary(good)), [])

    def test_catalog_lead_alone_fails(self):
        bad = "今天的材料主要讲了三件事。资源集中，产品负责人跳槽，榜单换了第一。"
        rules = {v["rule"] for v in dv.summary_insight_violations(body_with_summary(bad))}
        self.assertIn("summary_lead_not_judgment", rules)

    def test_split_paragraph_alone_fails(self):
        bad = "资源集中说明预算归总部。\n\n你自己的记录里，凌晨写了又睡晚了。"
        rules = {v["rule"] for v in dv.summary_insight_violations(body_with_summary(bad))}
        self.assertEqual(rules, {"summary_parallel_restatement"})

    def test_violations_do_not_echo_text(self):
        dumped = json.dumps(dv.summary_insight_violations(COUNTER7.read_text(encoding="utf-8-sig")), ensure_ascii=False)
        self.assertNotIn("又睡晚了", dumped)

    @unittest.skipUnless(os.environ.get("PWJ_PRIVATE_REGRESS"), "本机私有回归：设置 PWJ_PRIVATE_REGRESS=<旧日报路径> 才跑")
    def test_private_v16_daily_is_rejected(self):
        code, rules = validate(Path(os.environ["PWJ_PRIVATE_REGRESS"]))
        self.assertEqual(code, 2)
        self.assertIn("summary_parallel_restatement", rules)


class JudgeV17Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pwj-v170-")
        self.root = Path(self.tmp.name)
        self.day = date(2026, 1, 7)
        notes = self.root / "memory" / "notes" / self.day.isoformat()
        extracts = self.root / "memory" / "extracts" / self.day.isoformat()
        notes.mkdir(parents=True)
        extracts.mkdir(parents=True)
        for sid, title in (("001", "虚构随笔"), ("002", "虚构文章甲"), ("003", "虚构文章乙")):
            (notes / f"20260107-{sid}.json").write_text(json.dumps({
                "id": f"20260107-{sid}", "read": True, "title": title, "gist": f"{title}的要点",
                "points": ["虚构要点"], "category": "新信息", "keep": True, "use_for_you": "虚构",
                "not_keep_reason": ""}, ensure_ascii=False), encoding="utf-8")
        (extracts / "20260107-001.json").write_text(json.dumps({
            "id": "20260107-001", "carrier": "随笔", "status": "用户原文", "message_time": "2026年1月7日 00:13",
            "text": "虚构原话：先睡够再说"}, ensure_ascii=False), encoding="utf-8")
        (extracts / "20260107-002.json").write_text(json.dumps({
            "id": "20260107-002", "carrier": "公众号文章", "status": "全文已读", "title": "虚构文章甲",
            "text": "虚构正文甲"}, ensure_ascii=False), encoding="utf-8")
        self.body = body_with_summary("资源归谁分配，决定了谁能先做出结果；这和你写的「先睡够再说」是同一个排序问题。")

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self):
        path, sentences, _ = powanjuan.write_judge_prompt(self.root, self.day, self.body)
        return path.read_text(encoding="utf-8"), sentences

    def test_prompt_has_restatement_veto_and_examples(self):
        text, _ = self.prompt()
        self.assertIn("restatement（一票否决）", text)
        self.assertIn("正例", text)
        self.assertIn("反例", text)
        self.assertIn("有依据的综合归纳", text)

    def test_prompt_includes_all_notes_not_only_cited(self):
        text, _ = self.prompt()
        # 收获只引用了 001–004 里的部分条目，003 也必须在
        for sid in ("〔001〕", "〔002〕", "〔003〕"):
            self.assertIn(sid, text)

    def test_prompt_includes_own_words(self):
        text, _ = self.prompt()
        self.assertIn("他自己的原话", text)
        self.assertIn("虚构原话：先睡够再说", text)
        self.assertNotIn("虚构正文甲", text.split("他自己的原话", 1)[1].split("## 输出格式", 1)[0])

    def test_local_private_examples_override(self):
        (self.root / "profile").mkdir()
        (self.root / "profile" / "judge-examples.md").write_text("本机私有正反例标记", encoding="utf-8")
        text, _ = self.prompt()
        self.assertIn("本机私有正反例标记", text)
        self.assertNotIn(dv.DEFAULT_JUDGE_EXAMPLES[:20], text)

    def test_restatement_flag_fails_verdict(self):
        _, sentences = self.prompt()
        rows = [{"sid": s["sid"], "ok": True, "issues": [], "why": "ok"} for s in sentences]
        rows[0] = {"sid": sentences[0]["sid"], "ok": False, "issues": ["restatement"], "why": "复述"}
        verdict = {"verdict": "PASS", "scores": {k: 5 for k in dv.JUDGE_DIMENSIONS}, "sentences": rows}
        result = dv.evaluate_verdict(verdict, sentences)
        self.assertFalse(result["pass"])
        self.assertTrue(any("一票否决" in i for i in result["issues"]))

    def test_sources_digest_has_originals(self):
        path, count, own = powanjuan.write_sources_digest(self.root, self.day)
        text = path.read_text(encoding="utf-8")
        self.assertEqual((count, own), (2, 1))
        self.assertIn("虚构原话：先睡够再说", text)
        self.assertIn("虚构正文甲", text)


class ResultPopupV17Tests(unittest.TestCase):
    SUMMARY = {"version": "1.7.0", "date": "2026-01-07", "elapsed_pipeline_seconds": 24.6, "agent_seconds": 2372,
               "range_start": "2026-01-06 23:27", "range_end": "2026-01-07 21:52", "messages_new": 33,
               "messages_dup": 69, "articles": 7, "image_text": 4, "videos": 0, "notes": 20, "images": 1,
               "unread": 0, "manual": 5, "images_viewed": 50, "body_status": "final",
               "daily_path": "<数据目录>/daily/2026-01-07.md"}
    EXPECTED = ["端到端耗时：39 分 32 秒",
                "分析资料 33 条：文章 7 篇｜图文 4 条｜视频 0 个｜你给自己的随笔 20 条｜贴图 1 张",
                "时间范围：2026-01-06 23:27 至 2026-01-07 21:52",
                "去重跳过 69 条", "未读 0 条", "只能在微信或 App 里看的 5 条（链接在日报末尾）", "已看图 50 张"]

    def test_python_message_line_order(self):
        lines = powanjuan.result_message(self.SUMMARY).splitlines()
        self.assertEqual(lines[:7], self.EXPECTED)
        self.assertTrue(lines[7].startswith("日报："))
        self.assertEqual(lines[-1], "请选择：查看今日日报（默认）／打开所在文件夹并复制路径／今天先不看")
        self.assertNotIn("脚本", "\n".join(lines))

    def test_powershell_message_matches_python(self):
        engine = shutil.which("powershell") or shutil.which("pwsh")
        if not engine:
            self.skipTest("no PowerShell")
        with tempfile.TemporaryDirectory(prefix="pwj-v170-popup-") as tmp:
            path = Path(tmp) / "summary.json"
            summary = dict(self.SUMMARY, daily_path=str(Path(tmp) / "data" / "daily" / "2026-01-07.md"))
            path.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
            done = subprocess.run([engine, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SHOW_RESULT),
                                   "-SummaryPath", str(path), "-PrintMessage"],
                                  capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.strip().splitlines()
        self.assertEqual(lines[:7], self.EXPECTED)

    def test_window_text_uses_crlf(self):
        text = SHOW_RESULT.read_text(encoding="utf-8-sig")
        self.assertIn("ConvertTo-WindowText", text)
        self.assertEqual(text.count("$box.Text = ConvertTo-WindowText $Message"), 2)


class DeliveryV17Tests(unittest.TestCase):
    def test_run_card_no_longer_asks_to_paste_summary(self):
        card = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8-sig")
        self.assertNotIn("对话里回复", card)
        self.assertNotIn("原文，以及日报路径", card)

    def test_skill_delivery_is_brief(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertNotIn("对话里贴「今日摘要」和「今日收获」原文", skill)
        self.assertIn("不要在对话里贴「今日摘要」「今日收获」原文", skill)
        self.assertIn("sources-digest", skill)


if __name__ == "__main__":
    unittest.main()
