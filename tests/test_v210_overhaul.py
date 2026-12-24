"""v2.1.0 回归门控：同行朋友红线、反橡皮图章评审硬门、评审与写作解耦、执行卡与精简度检查。"""

import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"

SPEC = importlib.util.spec_from_file_location("pwj_v210", SKILL / "scripts" / "powanjuan.py")
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)
dv = powanjuan.daily_v16()

import v16_support


def wrap_body(summary: str, gains: str = "1. 虚构知识：验收标准写在第一行。对你有什么用：定范围先问怎么验收。〔001〕") -> str:
    return f"# 破万卷日报 2026-01-08\n\n## 今日摘要\n\n{summary}\n\n## 今日收获\n\n{gains}\n\n## 分类档案\n\n### 课题\n\n无\n"


class V210MechanicalGateTests(unittest.TestCase):
    def test_blocks_homework_downgrade_probe_and_bare_id(self):
        bad_action = wrap_body("这是一句判断。\n\n行动：今晚发出第一条动态。")
        self.assertIn("coach_action_label", {v["rule"] for v in dv.v210_violations(bad_action)})

        bad_downgrade = wrap_body("你这句判断先降级成待验证假设，再看数据。")
        self.assertIn("coach_downgrade", {v["rule"] for v in dv.v210_violations(bad_downgrade)})

        bad_probe = wrap_body("你只留下一句买了某标的，却没说是多少成本。")
        self.assertIn("coach_probe", {v["rule"] for v in dv.v210_violations(bad_probe)})

        bad_next = wrap_body("你的下一步：把流程再写一遍。")
        self.assertIn("coach_next_step", {v["rule"] for v in dv.v210_violations(bad_next)})

        bad_id = wrap_body("009 里那个数字正好说明今天的主线。")
        self.assertIn("summary_bare_internal_id", {v["rule"] for v in dv.v210_violations(bad_id)})

    def test_allows_user_own_stated_decision(self):
        good = wrap_body("你今天给自己定下的规矩很清楚：先写验收标准，再决定要不要加新功能。")
        self.assertEqual(dv.v210_violations(good), [])

    def test_link_words_are_advisory_only(self):
        text = wrap_body("第一段说这是同一个判断，第二段又说它们指向同一处。")
        self.assertEqual(dv.v210_violations(text), [])
        adv = dv.v210_advisories(text)
        self.assertEqual(len(adv), 1)
        self.assertEqual(adv[0]["rule"], "summary_link_words_advisory")


class V210JudgeGateTests(unittest.TestCase):
    def setUp(self):
        self.body = v16_support.three_layer_body(["001"])
        self.sentences = dv.judge_sentences(self.body)
        self.good = json.loads(v16_support.pass_verdict(self.sentences))

    def test_good_verdict_passes(self):
        res = dv.evaluate_verdict(self.good, self.sentences)
        self.assertTrue(res["pass"], res["issues"])

    def test_fails_when_insight_irreplaceable_is_false(self):
        bad = dict(self.good, insight_irreplaceable=False)
        res = dv.evaluate_verdict(bad, self.sentences)
        self.assertFalse(res["pass"])
        self.assertTrue(any("insight_irreplaceable" in i for i in res["issues"]))

    def test_fails_when_insight_delta_is_missing(self):
        bad = dict(self.good, insight_delta="   ")
        res = dv.evaluate_verdict(bad, self.sentences)
        self.assertFalse(res["pass"])
        self.assertTrue(any("insight_delta" in i for i in res["issues"]))

    def test_fails_when_tone_boundary_or_mainline_focus_false(self):
        for gate in ("tone_boundary", "mainline_focus"):
            bad = dict(self.good, **{gate: False})
            res = dv.evaluate_verdict(bad, self.sentences)
            self.assertFalse(res["pass"])
            self.assertTrue(any(gate in i for i in res["issues"]))

    def test_fails_when_paragraph_mainlines_has_unrelated(self):
        bad = dict(self.good, paragraph_mainlines=[
            {"paragraph": 1, "belongs_to": "主线", "why": "主线"},
            {"paragraph": 2, "belongs_to": "无关", "why": "硬凑拼盘"},
        ])
        res = dv.evaluate_verdict(bad, self.sentences)
        self.assertFalse(res["pass"])
        self.assertTrue(any("与主线无关" in i for i in res["issues"]))

    def test_judge_prompt_contains_v210_gates_and_decoupling(self):
        prompt, _ = dv.build_judge_prompt(self.body, {}, "虚构笔记", "虚构原话")
        for marker in ("insight_irreplaceable", "insight_delta", "tone_boundary", "mainline_focus", "评审与写作解耦"):
            self.assertIn(marker, prompt)


class V210LeanAndSyncTests(unittest.TestCase):
    def test_skill_md_is_lean_and_synced(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertIn("# 破万卷（v2.1.0）", skill)
        self.assertIn("候选判断", skill)
        self.assertIn("懂他的同行朋友", skill)
        self.assertLess(len(skill.splitlines()), 80)

    def test_run_card_synced_to_v210(self):
        card = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8-sig")
        self.assertIn("同行朋友", card)
        self.assertIn("候选判断", card)
        self.assertIn("不替写改句", card)


if __name__ == "__main__":
    unittest.main()
