"""v1.6.0 测试：三层日报结构、覆盖率门控、阶段一逐篇笔记、独立评审（LLM-as-Judge）、
反例回归（12-10 旧日报的四类错误，用虚构改写固化）与执行卡/SKILL 改写。

全部虚构数据与临时目录；豆包派活一律用假 runner，不起 PowerShell、不触网。
"""

import contextlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v16_support  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SPEC = importlib.util.spec_from_file_location("powanjuan_v160", SKILL / "scripts" / "powanjuan.py")
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)
dv = powanjuan.daily_v16()
COUNTER = SKILL / "references" / "counter"
DAY = "2026-11-30"

FICTIONAL_PROFILE = {
    "schema_version": 2, "role_context": "虚构读者", "focus_areas": ["虚构"], "priorities": ["虚构"],
    "tone": "虚构", "avoid": ["虚构"], "notes": "虚构",
    "main_lines": [{"priority": "P0", "name": "身心健康", "note": "虚构"}],
    "facts": [{"topic": "工作消耗", "truth": "虚构：消耗来自具体的人和事",
               "wrong_attributions": ["年终奖", "到手", "工资", "薪资", "几千块"], "triggers": ["消耗", "内耗"]}],
}


def call(function, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = function(SimpleNamespace(**kwargs))
    return code, json.loads(out.getvalue())


def rules(result):
    return {v["rule"] for v in result.get("violations", [])}


class Fixture(unittest.TestCase):
    """虚构数据目录：001 随笔、002/003/004 全文已读、005 需人工（验证墙）、006 视频未解析、007 已看画面。"""

    STATUSES = {"001": "用户原文", "002": "全文已读（网页）", "003": "全文已读（网页）", "004": "全文已读（网页）",
                "005": "需人工（验证墙）", "006": "视频未解析（默认模式）", "007": "已看画面"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pwj-v160-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "data"
        call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        folder = self.root / "memory" / "extracts" / DAY
        folder.mkdir(parents=True, exist_ok=True)
        for sid, status in self.STATUSES.items():
            entry = {"id": f"20261130-{sid}", "status": status, "carrier": "虚构", "title": f"虚构{sid}",
                     "text": "虚构正文。" * (50 if status.startswith("全文") else 1)}
            (folder / f"20261130-{sid}.json").write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        self.ok_ids = ["001", "002", "003", "004", "007"]
        self.daily = self.root / "daily" / f"{DAY}.md"
        self.daily.parent.mkdir(parents=True, exist_ok=True)
        self.write(v16_support.three_layer_body(self.ok_ids))

    def write(self, body):
        self.daily.write_text(f"# 破万卷日报 {DAY}\n\n## 今日摘要\n\n{body}\n\n---\n\n"
                              + powanjuan.materials_section(date.fromisoformat(DAY),
                                                            powanjuan.load_day_extracts(self.root, date.fromisoformat(DAY))),
                              encoding="utf-8")

    def validate(self):
        return call(powanjuan.command_validate_daily, file=str(self.daily), limit=400, strict=True)

    def notes(self, skip=()):
        return v16_support.write_notes(powanjuan, self.root, DAY, skip=skip)

    def finish(self):
        with mock.patch.object(powanjuan, "show_result_popup") as popup:
            code, result = call(powanjuan.command_finish_daily, root=str(self.root), date=DAY, limit=400,
                                agent_seconds=60.0, archive_dir=None, no_popup=True, give_up=False)
        popup.assert_not_called()
        return code, result


class StructureTests(unittest.TestCase):
    def check(self, body, profile=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "d.md"
            path.write_text(f"# 破万卷日报 {DAY}\n\n## 今日摘要\n\n{body}\n\n---\n\n**今日材料**\n- 虚构\n", encoding="utf-8")
            kwargs = dict(file=str(path), limit=400, strict=True)
            if profile is not None:
                pf = Path(tmp) / "p.json"
                pf.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
                kwargs["profile"] = str(pf)
            return call(powanjuan.command_validate_daily, **kwargs)

    def test_good_three_layers_pass_and_count_only_summary(self):
        code, result = self.check(v16_support.three_layer_body(["001", "002"], gains=15))
        self.assertEqual(code, 0, rules(result))
        self.assertTrue(result["v16_layers"])
        self.assertEqual(result["count_non_whitespace"], dv.compact_len(v16_support.SUMMARY))

    def test_gain_item_rules(self):
        body = v16_support.three_layer_body(["001"])
        broken = body.replace("对你有什么用：定范围时先问能不能验收。〔001〕", "定范围时先问能不能验收。", 1)
        code, result = self.check(broken)
        self.assertTrue({"gain_missing_use", "gain_missing_source"} <= rules(result))
        many = v16_support.three_layer_body(["001"], gains=16)
        self.assertIn("gains_count", rules(self.check(many)[1]))

    def test_gains_char_limit(self):
        body = v16_support.three_layer_body(["001"], gains=15).replace("验收标准要写在需求第一行", "验收标准要写在需求第一行" * 5)
        self.assertIn("gains_too_long", rules(self.check(body)[1]))

    def test_archive_needs_six_categories_and_not_kept(self):
        body = v16_support.three_layer_body(["001"])
        self.assertIn("archive_missing_category", rules(self.check(body.replace("### 时政热点", "### 杂项"))[1]))
        self.assertIn("archive_missing_not_kept", rules(self.check(body.replace("### 读过但不留", "### 其他"))[1]))

    def test_not_kept_needs_reason_and_source(self):
        body = v16_support.three_layer_body(["001", "002"], not_kept=("002",))
        self.assertEqual(self.check(body)[0], 0)
        short = body.replace("虚构的当时情绪记录，没有可保留的信息，不单独归档。", "不留。")
        self.assertIn("not_kept_no_reason", rules(self.check(short)[1]))
        nosrc = body.replace("- 〔002〕虚构的当时", "- 虚构的当时")
        self.assertIn("not_kept_no_source", rules(self.check(nosrc)[1]))

    def test_archive_line_needs_source(self):
        body = v16_support.three_layer_body(["001"]).replace("- 〔001〕虚构档案条目", "- 虚构档案条目")
        self.assertIn("archive_missing_source", rules(self.check(body)[1]))

    def test_banned_words_anywhere_including_archive(self):
        body = v16_support.three_layer_body(["001"]).replace("虚构档案条目：讲验收先行", "小动作：讲验收先行")
        self.assertIn("banned_small_action", rules(self.check(body)[1]))

    def test_action_is_optional_and_at_most_one(self):
        # v2.1.0 第一红线：不再允许用「行动：」派任务
        body = v16_support.three_layer_body(["001"])
        self.assertEqual(self.check(body)[0], 0)
        one = body.replace(v16_support.SUMMARY, v16_support.SUMMARY + "\n\n行动：明天给主流程写一句验收标准。")
        code, res = self.check(one)
        self.assertEqual(code, 2)
        self.assertIn("coach_action_label", rules(res))
    def test_summary_rejects_sources_titles(self):
        for extra, rule in (("〔001〕", "summary_has_source"), ("（来源 001）", "summary_has_source"),
                            (" https://example.com", "summary_has_title_or_link")):
            body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + extra)
            self.assertIn(rule, rules(self.check(body)[1]), rule)

    def test_summary_allows_explicit_titles(self):
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + "《虚构》")
        code, result = self.check(body)
        self.assertEqual(code, 0, result)
        self.assertNotIn("title_marks", rules(result))
        self.assertNotIn("summary_has_title_or_link", rules(result))

    def test_counter_rules_each_trigger(self):
        cases = {
            "loss_frame": "你两次都把选哪个换成了哪个都不亏。",
            "forced_uplift": "底气往往从一次可以要也可以不要的小事里长出来。",
            "contrived_action": "明天故意不买一件本来要买的东西。",
            "emotion_guess": "这时真正难受的也许不是钱。",
        }
        for rule, sentence in cases.items():
            body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + sentence)
            self.assertIn(rule, rules(self.check(body)[1]), rule)

    def test_correct_reframe_not_flagged(self):
        body = v16_support.three_layer_body(["001"]).replace(
            v16_support.SUMMARY, v16_support.SUMMARY + "两个选项都有收益，选哪个都会赚。")
        self.assertEqual(self.check(body)[0], 0)

    def test_profile_facts_drive_misattribution(self):
        wrong = "同学到手八千过得舒服，你到手一万二却被消耗。"
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + wrong)
        code, result = self.check(body, profile=FICTIONAL_PROFILE)
        self.assertIn("misattribution", rules(result))
        dumped = json.dumps(result["violations"], ensure_ascii=False)
        self.assertNotIn("一万二", dumped)            # 不回显正文
        self.assertNotIn("具体的人和事", dumped)       # 不回显画像事实
        right = "你被消耗主要来自具体的人和事，不是钱。"
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + right)
        self.assertNotIn("misattribution", rules(self.check(body, profile=FICTIONAL_PROFILE)[1]))
        negated = "你被消耗来自具体的人和事，不是到手收入的差距。"
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + negated)
        self.assertNotIn("misattribution", rules(self.check(body, profile=FICTIONAL_PROFILE)[1]))
        mixed = "同学到手八千，你却被消耗，难受的不是那几千块。"
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + mixed)
        self.assertIn("misattribution", rules(self.check(body, profile=FICTIONAL_PROFILE)[1]))
        # 没有画像 facts 时不判归因
        body = v16_support.three_layer_body(["001"]).replace(v16_support.SUMMARY, v16_support.SUMMARY + wrong)
        self.assertNotIn("misattribution", rules(self.check(body)[1]))


class CounterRegressionTests(unittest.TestCase):
    """12-10 旧日报的四类真实错误（虚构改写）必须被稳定拦下；套上三层格式也一样。"""

    EXPECT = ["banned_small_action", "banned_fixed_lead", "loss_frame", "forced_uplift", "contrived_action",
              "emotion_guess", "misattribution"]

    def regress(self, files, expect):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            (root / "profile").mkdir(parents=True)
            (root / "profile" / "coach-profile.json").write_text(json.dumps(FICTIONAL_PROFILE, ensure_ascii=False),
                                                                 encoding="utf-8")
            return call(powanjuan.command_regress, files=[str(f) for f in files], root=str(root), date=None,
                        expect=expect, with_judge=False)

    def test_v152_style_body_blocked_with_all_four_error_types(self):
        code, result = self.regress([COUNTER / "counter-5-v152-coach-errors.md"], self.EXPECT + ["v16_structure"])
        self.assertEqual(code, 0, result)
        self.assertTrue(result["cases"][0]["blocked"])

    def test_same_errors_in_v16_shell_still_blocked(self):
        code, result = self.regress([COUNTER / "counter-6-v16-shell-same-errors.md"],
                                    ["loss_frame", "forced_uplift", "contrived_action", "emotion_guess", "misattribution"])
        self.assertEqual(code, 0, result)

    def test_blocking_is_stable(self):
        outcomes = {json.dumps(self.regress([COUNTER / "counter-5-v152-coach-errors.md"], self.EXPECT)[1]["cases"][0]["rules"])
                    for _ in range(5)}
        self.assertEqual(len(outcomes), 1)

    def test_gold_not_blocked_by_counter_rules(self):
        for gold in sorted((SKILL / "references" / "gold").glob("gold-*.md")):
            code, result = self.regress([gold], [])
            self.assertEqual(code, 2, gold.name)  # 没有违规＝未被拦下（regress 期望拦下，故返回 2）
            self.assertEqual(result["cases"][0]["rules"], [], gold.name)

    @unittest.skipUnless(os.environ.get("PWJ_REGRESS_FILE"), "本机私有反例（旧 12-10 日报备份）只在本机跑")
    def test_local_private_old_daily_blocked(self):
        root = os.environ.get("PWJ_REGRESS_ROOT")
        code, result = call(powanjuan.command_regress, files=[os.environ["PWJ_REGRESS_FILE"]], root=root, date=None,
                            expect=["banned_small_action", "banned_fixed_lead", "loss_frame", "forced_uplift",
                                    "contrived_action", "emotion_guess", "misattribution"], with_judge=False)
        self.assertEqual(code, 0, result["cases"][0]["rules"])


class CoverageTests(Fixture):
    def test_full_coverage_passes_with_notes(self):
        self.notes()
        code, result = self.validate()
        self.assertEqual(code, 0, rules(result))
        self.assertEqual(result["coverage"]["coverage"], 1.0)
        self.assertEqual(result["coverage"]["read_ok"], 5)

    def test_missing_item_blocks(self):
        self.notes()
        body = v16_support.three_layer_body(["001", "002", "003", "004"])
        self.write(body)
        code, result = self.validate()
        self.assertIn("coverage_missing", rules(result))
        self.assertEqual(result["coverage"]["missing"], ["007"])

    def test_citing_unread_item_is_fabrication(self):
        self.notes()
        self.write(v16_support.three_layer_body(self.ok_ids + ["005"]))
        self.assertIn("cited_unread", rules(self.validate()[1]))
        self.write(v16_support.three_layer_body(self.ok_ids + ["006"]))
        self.assertIn("cited_unread", rules(self.validate()[1]))
        self.write(v16_support.three_layer_body(self.ok_ids + ["099"]))
        self.assertIn("cited_unknown", rules(self.validate()[1]))

    def test_not_kept_counts_as_covered(self):
        self.notes()
        self.write(v16_support.three_layer_body(self.ok_ids, not_kept=("007",)))
        code, result = self.validate()
        self.assertEqual(code, 0, rules(result))
        self.assertEqual(result["coverage"]["not_kept"], ["007"])

    def test_notes_gate(self):
        self.notes(skip=("003",))
        result = self.validate()[1]
        self.assertIn("notes_missing", rules(result))
        bad = self.root / "memory" / "notes" / DAY / "20261130-002.json"
        bad.write_text(json.dumps({"id": "20261130-002", "gist": "", "category": "别的"}), encoding="utf-8")
        self.assertIn("notes_invalid", rules(self.validate()[1]))


class NotesPipelineTests(Fixture):
    def test_plan_batches_only_read_ok_and_balanced(self):
        code, plan = call(powanjuan.command_notes_plan, root=str(self.root), date=DAY, workers=2)
        self.assertEqual(code, 0)
        ids = sorted(i[-3:] for b in plan["batches"] for i in b["ids"])
        self.assertEqual(ids, self.ok_ids)
        self.assertEqual(len(plan["batches"]), 2)
        task = Path(plan["batches"][0]["task_file"]).read_text(encoding="utf-8")
        self.assertIn("not_keep_reason", task)
        self.assertIn("读者主线", task)

    def test_task_reader_lines_omit_private_notes(self):
        prof = dict(FICTIONAL_PROFILE, main_lines=[{"priority": "P2", "name": "解决难题的能力", "note": "虚构求职细节X"}])
        (self.root / "profile" / "coach-profile.json").write_text(json.dumps(prof, ensure_ascii=False), encoding="utf-8")
        code, plan = call(powanjuan.command_notes_plan, root=str(self.root), date=DAY, workers=1)
        task = Path(plan["batches"][0]["task_file"]).read_text(encoding="utf-8")
        self.assertIn("P2 解决难题的能力", task)
        self.assertNotIn("虚构求职细节X", task)
        self.assertNotIn("虚构：消耗来自", task)

    def test_plan_can_keep_user_notes_with_host(self):
        code, plan = call(powanjuan.command_notes_plan, root=str(self.root), date=DAY, workers=2, exclude_user_notes=True)
        ids = sorted(i[-3:] for b in plan["batches"] for i in b["ids"])
        self.assertNotIn("001", ids)
        self.assertEqual(plan["host_only"], ["20261130-001"])

    def test_notes_run_dispatches_in_parallel_and_collects(self):
        calls = []

        def runner(cmd):
            calls.append(cmd)
            task_file = re.search(r"任务书 (\S+) ", cmd[cmd.index("-Prompt") + 1]).group(1)
            workdir = Path(self.tmp.name) / "doubao" / f"run{len(calls)}"
            (workdir / "notes").mkdir(parents=True)
            for item in re.findall(r"(20261130-\d{3})\.json", Path(task_file).read_text(encoding="utf-8")):
                note = {"id": item, "read": True, "title": "虚构", "gist": "虚构笔记", "points": ["虚构"],
                        "category": "新信息", "keep": True, "use_for_you": "虚构", "not_keep_reason": ""}
                (workdir / "notes" / f"{item}.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")
            (workdir / "notes" / "20261129-001.json").write_text(json.dumps({"id": "20261129-001"}), encoding="utf-8")
            return {"ok": False, "workdir": str(workdir), "text": "", "exit_code": 1}  # 遥测报错也以产出为准

        args = SimpleNamespace(root=str(self.root), date=DAY, workers=3, model=None, only_missing=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = powanjuan.command_notes_run(args, runner=runner)
        result = json.loads(out.getvalue())
        self.assertEqual(code, 0, result)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all("-Project" in c for c in calls))
        self.assertEqual(sorted(i[-3:] for i in result["collected"]), self.ok_ids)
        self.assertIn("20261129-001.json", result["rejected"])
        digest = Path(result["digest"]).read_text(encoding="utf-8")
        self.assertIn("〔002〕", digest)

    def test_dispatch_stdout_utf8_or_gbk(self):
        workdir = Path(self.tmp.name) / "豆包 工作目录"
        workdir.mkdir()
        line = json.dumps({"ok": True, "workdir": str(workdir)}, ensure_ascii=False)
        for encoding in ("utf-8", "gbk"):
            raw = ("日志行\n" + line + "\n").encode(encoding)
            self.assertEqual(powanjuan.parse_dispatch_stdout(raw)["workdir"], str(workdir), encoding)

    def test_dispatch_requires_local_config(self):
        result = powanjuan.doubao_dispatch({"dispatch": ""}, "p", "t", "x")
        self.assertFalse(result["ok"])
        self.assertIn("v16.dispatch", result["error"])


class JudgeTests(Fixture):
    def sentences(self):
        return dv.judge_sentences(powanjuan._daily_body(self.root, date.fromisoformat(DAY)))

    def test_sentences_numbered_for_summary_and_gains(self):
        sentences = self.sentences()
        self.assertTrue(any(s["layer"] == "今日摘要" for s in sentences))
        self.assertEqual(len([s for s in sentences if s["layer"] == "今日收获"]) >= 8, True)
        self.assertEqual(sentences[0]["sid"], "S01")

    def test_prompt_has_rubric_profile_and_notes(self):
        (self.root / "profile" / "coach-profile.json").write_text(json.dumps(FICTIONAL_PROFILE, ensure_ascii=False),
                                                                  encoding="utf-8")
        self.notes()
        code, result = call(powanjuan.command_judge_prompt, root=str(self.root), date=DAY)
        text = Path(result["prompt_file"]).read_text(encoding="utf-8")
        for word in ("logic", "generic", "speculation", "misattribution", "unfaithful", "S01", "工作消耗", "〔002〕"):
            self.assertIn(word, text)
        self.assertTrue(str(result["prompt_file"]).startswith(str(self.root)))

    def test_prompt_prefers_judge_truth_and_hides_main_line_notes(self):
        prof = json.loads(json.dumps(FICTIONAL_PROFILE))
        prof["facts"][0]["judge_truth"] = "虚构：消耗来自某位同事的做事方式"
        prof["main_lines"][0]["note"] = "虚构私密备注Y"
        (self.root / "profile" / "coach-profile.json").write_text(json.dumps(prof, ensure_ascii=False), encoding="utf-8")
        code, result = call(powanjuan.command_judge_prompt, root=str(self.root), date=DAY)
        text = Path(result["prompt_file"]).read_text(encoding="utf-8")
        self.assertIn("某位同事的做事方式", text)
        self.assertNotIn("具体的人和事", text)
        self.assertNotIn("虚构私密备注Y", text)

    def test_evaluate_rules(self):
        s = self.sentences()
        good = json.loads(v16_support.pass_verdict(s))
        self.assertTrue(dv.evaluate_verdict(good, s)["pass"])
        skipped = dict(good, sentences=good["sentences"][1:])
        self.assertFalse(dv.evaluate_verdict(skipped, s)["pass"])
        flagged = json.loads(json.dumps(good))
        flagged["sentences"][0].update(ok=False, issues=["generic"], why="换个人也成立")
        result = dv.evaluate_verdict(flagged, s)  # 自报 PASS 也不算
        self.assertFalse(result["pass"])
        self.assertTrue(any("空话套话" in i for i in result["issues"]))
        low = dict(good, scores={"logic": 5, "specific": 3, "attribution": 5, "faithful": 5})
        self.assertFalse(dv.evaluate_verdict(low, s)["pass"])
        self.assertFalse(dv.evaluate_verdict(None, s)["pass"])
        self.assertFalse(dv.evaluate_verdict(dict(good, verdict="FAIL"), s)["pass"])
        no_insight = dict(good, has_insight=False)
        result = dv.evaluate_verdict(no_insight, s)
        self.assertFalse(result["pass"])
        self.assertTrue(any("has_insight" in i for i in result["issues"]))
        fake_quote = dict(good, insight_quote="这句根本不在日报里，不能作为证据")
        result = dv.evaluate_verdict(fake_quote, s)
        self.assertFalse(result["pass"])
        self.assertTrue(any("证据不实" in i for i in result["issues"]))
        with_problem = dict(good, problems=["S01：这句话还太空"])
        self.assertFalse(dv.evaluate_verdict(with_problem, s)["pass"])

    def test_extract_json_from_fenced_reply(self):
        reply = "好的，评审如下：\n```json\n{\"verdict\": \"PASS\", \"scores\": {}}\n```\n以上。"
        self.assertEqual(dv.extract_json(reply)["verdict"], "PASS")

    def test_record_requires_independent_model(self):
        day = date.fromisoformat(DAY)
        verdict = v16_support.pass_verdict(self.sentences())
        record = powanjuan.record_judge(self.root, day, verdict, "同一模型", "同一模型")
        self.assertFalse(record["pass"])
        self.assertIn("独立评审", record["issues"][0])
        record = powanjuan.record_judge(self.root, day, verdict, "Kimi K3.1 Pro 高速", "MiniMax M4 高速")
        self.assertTrue(record["pass"])
        history = (self.root / "state" / f"judge-{DAY}-history.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(history), 2)

    def test_judge_run_with_fake_dispatch(self):
        self.notes()
        seen = {}

        def runner(cmd):
            seen["cmd"] = cmd
            body = powanjuan._daily_body(self.root, date.fromisoformat(DAY))
            flagged = json.loads(v16_support.pass_verdict(dv.judge_sentences(body)))
            flagged["verdict"] = "FAIL"
            flagged["sentences"][1].update(ok=False, issues=["logic"], why="跳步")
            flagged["problems"] = ["S02：补上中间推理"]
            return {"ok": True, "workdir": "x", "text": "```json\n" + json.dumps(flagged, ensure_ascii=False) + "\n```"}

        args = SimpleNamespace(root=str(self.root), date=DAY, model="Kimi K3.1 Pro 高速", writer_model="MiniMax M4 高速")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = powanjuan.command_judge_run(args, runner=runner)
        result = json.loads(out.getvalue())
        self.assertEqual(code, 2)
        self.assertIn("-Model", seen["cmd"])
        self.assertEqual(seen["cmd"][seen["cmd"].index("-Model") + 1], "Kimi K3.1 Pro 高速")
        self.assertTrue(any(i.startswith("S02") for i in result["issues"]))
        same = SimpleNamespace(root=str(self.root), date=DAY, model="MiniMax M4 高速", writer_model="MiniMax M4 高速")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(powanjuan.command_judge_run(same, runner=runner), 2)

    def test_finish_daily_requires_fresh_passing_judge(self):
        self.notes()
        code, result = self.finish()
        self.assertEqual((code, result["stage"]), (2, "judge"))
        self.assertIn("judge_missing", rules(result))
        v16_support.judge_pass(powanjuan, self.root, DAY)
        # 改写正文后旧评审作废
        text = self.daily.read_text(encoding="utf-8").replace("这落在你解决难题的主线上", "这落在你的主线上")
        self.daily.write_text(text, encoding="utf-8")
        code, result = self.finish()
        self.assertIn("judge_stale", rules(result))
        day = date.fromisoformat(DAY)
        failing = json.loads(v16_support.pass_verdict(self.sentences()))
        failing["sentences"][0].update(ok=False, issues=["speculation"], why="揣测动机")
        powanjuan.record_judge(self.root, day, json.dumps(failing, ensure_ascii=False), "Kimi K3.1 Pro 高速", "MiniMax M4 高速")
        code, result = self.finish()
        self.assertIn("judge_failed", rules(result))
        v16_support.judge_pass(powanjuan, self.root, DAY)
        code, result = self.finish()
        self.assertEqual(code, 0, result)


class DocsAndCardTests(unittest.TestCase):
    def test_card_is_v16_and_keeps_v152_conventions(self):
        card = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8")
        self.assertIn("今日执行卡（v{{VERSION}}）", card)  # v1.7.1：标题版本由版本号渲染
        self.assertNotIn("小动作", card)
        self.assertNotIn("看出一件关于我自己的事", card)
        self.assertIn("上一条消息", card)
        self.assertIn("解析视频", card)
        for layer in ("今日摘要", "今日收获", "分类档案"):
            self.assertIn(layer, card)

    def test_skill_drops_round6_rules(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("今日收获", skill)
        self.assertIn("分类档案", skill)
        self.assertIn("judge-run", skill)
        self.assertIn("notes-run", skill)
        for line in skill.splitlines():
            if "小动作" in line or "今天最值得带走" in line:
                self.assertRegex(line, "禁用|不要|删除|不再|banned", line)

    def test_standard_mentions_judge_rubric(self):
        std = (SKILL / "references" / "coach-writing-standard.md").read_text(encoding="utf-8")
        for word in ("今日收获", "分类档案", "读过但不留", "LLM-as-Judge", "misattribution"):
            self.assertIn(word, std)

    def test_no_local_paths_or_private_reader_description_in_scripts(self):
        for name in ("powanjuan.py", "daily_v16.py"):
            text = (SKILL / "scripts" / name).read_text(encoding="utf-8")
            self.assertNotIn("D:" + "\\私人", text)
            self.assertNotIn("Pan" + "ny", text)
            self.assertNotIn("阿里" + "云", text)


if __name__ == "__main__":
    unittest.main()
