"""v2.1.0 回归门控：同行朋友红线、反橡皮图章评审硬门、评审与写作解耦、执行卡与精简度检查。"""

import importlib.util
import json
import tempfile
import unittest
from datetime import date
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

    def test_link_words_and_time_opening_are_advisories_wired_to_validate_daily(self):
        text = wrap_body(
            "15:15 收到通知后你做了个决定，这是同一个判断。\n\n"
            "第二段又说两条线指向同一处，这里补足三百字以上的正文内容以确保不触发字数拦截。"
            + "验收先行决定了每版只保留可核对的主流程。" * 18
        )
        self.assertEqual(dv.v210_violations(text), [])
        adv_rules = {a["rule"] for a in dv.v210_advisories(text)}
        self.assertIn("summary_link_words_advisory", adv_rules)
        self.assertIn("summary_opening_time_advisory", adv_rules)

        # P1-1：确认 command_validate_daily 实际接入了 v210_advisories
        with tempfile.TemporaryDirectory() as tmp:
            daily_path = Path(tmp) / "2026-01-08.md"
            daily_path.write_text(text + "\n---\n\n## 今日材料\n\n无\n", encoding="utf-8")
            code, res = powanjuan.call_captured(powanjuan.command_validate_daily, file=str(daily_path), limit=450)
            self.assertEqual(code, 0, res)
            out_rules = {a["rule"] for a in res.get("advisories", [])}
            self.assertIn("summary_link_words_advisory", out_rules)
            self.assertIn("summary_opening_time_advisory", out_rules)


class V210JudgeGateTests(unittest.TestCase):
    def setUp(self):
        self.body = v16_support.three_layer_body(["001"])
        self.sentences = dv.judge_sentences(self.body)
        self.good = json.loads(v16_support.pass_verdict(self.sentences))

    def test_good_verdict_passes(self):
        res = dv.evaluate_verdict(self.good, self.sentences, body=self.body)
        self.assertTrue(res["pass"], res["issues"])
        self.assertFalse(res["judge_invalid"])

    def test_fails_when_insight_irreplaceable_is_false(self):
        bad = dict(self.good, insight_irreplaceable=False)
        res = dv.evaluate_verdict(bad, self.sentences)
        self.assertFalse(res["pass"])
        self.assertTrue(any("insight_irreplaceable" in i for i in res["issues"]))

    def test_p01_blocks_filler_bool_punct_and_copy_in_insight_delta(self):
        for bad_val in ("   ", "无", "没有", "同上", "。", "……", True, 123, self.good["insight_quote"]):
            bad = dict(self.good, insight_delta=bad_val)
            res = dv.evaluate_verdict(bad, self.sentences)
            self.assertFalse(res["pass"], f"should reject insight_delta={bad_val!r}")
            self.assertTrue(any("insight_delta" in i for i in res["issues"]), res["issues"])

    def test_p01_blocks_missing_or_empty_mainline_and_bad_tone_check(self):
        for bad_mainline in (None, "", "无", "。", True):
            bad = dict(self.good, mainline=bad_mainline)
            res = dv.evaluate_verdict(bad, self.sentences)
            self.assertFalse(res["pass"], f"should reject mainline={bad_mainline!r}")
            self.assertTrue(any("mainline" in i for i in res["issues"]), res["issues"])

        for bad_tone in (None, "", "无", True):
            bad = dict(self.good, tone_check=bad_tone)
            res = dv.evaluate_verdict(bad, self.sentences)
            self.assertFalse(res["pass"], f"should reject tone_check={bad_tone!r}")
            self.assertTrue(any("tone_check" in i for i in res["issues"]), res["issues"])

    def test_fails_when_tone_boundary_or_mainline_focus_false(self):
        for gate in ("tone_boundary", "mainline_focus"):
            bad = dict(self.good, **{gate: False})
            res = dv.evaluate_verdict(bad, self.sentences)
            self.assertFalse(res["pass"])
            self.assertTrue(any(gate in i for i in res["issues"]))

    def test_p01_paragraph_mainlines_count_types_and_synonyms(self):
        # 3 段摘要，只报 1 段或 2 段（回放 12-23 实际 3 段只报 2 段的漏洞）
        three_para_summary = (
            "第一段先定下今天的取舍判断：每一版只留能验收的部分。\n\n"
            "第二段用下午砍掉导出报表的决定印证这条标准。\n\n"
            "第三段落在副线上：你今天给自己划了沟通边界。"
        )
        body3 = v16_support.three_layer_body(["001"], summary=three_para_summary)
        s3 = dv.judge_sentences(body3)
        base3 = json.loads(v16_support.pass_verdict(s3))

        # 只报 1 段 -> 必须不通过
        one_row = [{"paragraph": 1, "belongs_to": "主线", "why": "第一段提出核心取舍判断。"}]
        res_one = dv.evaluate_verdict(dict(base3, paragraph_mainlines=one_row), s3, body=body3)
        self.assertFalse(res_one["pass"])
        self.assertTrue(any("实际段数（3）不符" in i for i in res_one["issues"]), res_one["issues"])

        # 只报 2 段（12-23 同款漏段）-> 必须不通过
        two_rows = [
            {"paragraph": 1, "belongs_to": "主线", "why": "第一段提出核心取舍判断。"},
            {"paragraph": 2, "belongs_to": "副线", "why": "第二段接续本人原话。"},
        ]
        res_two = dv.evaluate_verdict(dict(base3, paragraph_mainlines=two_rows), s3, body=body3)
        self.assertFalse(res_two["pass"])
        self.assertTrue(any("实际段数（3）不符" in i for i in res_two["issues"]), res_two["issues"])

        # 直接填字符串项（C7）-> 必须不通过
        bad_str_item = dict(base3, paragraph_mainlines=["第1段主线", "第2段无关", "第3段副线"])
        res_str = dv.evaluate_verdict(bad_str_item, s3, body=body3)
        self.assertFalse(res_str["pass"])
        self.assertTrue(any("不是合法对象" in i for i in res_str["issues"]), res_str["issues"])

        # 同义规避词（「不相关」「无关联」「弱相关」「硬串」「拼盘」「无关」）-> 全部拦截
        for syn in ("无关", "不相关", "无关联", "弱相关", "硬串", "拼盘"):
            rows = [
                {"paragraph": 1, "belongs_to": "主线", "why": "第一段提出核心判断。"},
                {"paragraph": 2, "belongs_to": syn, "why": "与主线关系很弱。"},
                {"paragraph": 3, "belongs_to": "副线", "why": "第三段落在相连副线。"},
            ]
            res_syn = dv.evaluate_verdict(dict(base3, paragraph_mainlines=rows), s3, body=body3)
            self.assertFalse(res_syn["pass"], f"should reject belongs_to={syn!r}")
            self.assertTrue(any("与主线无关" in i for i in res_syn["issues"]), res_syn["issues"])

        # 3 段全部合规 -> 通过
        good_rows = [
            {"paragraph": 1, "belongs_to": "主线", "why": "第一段提出核心取舍判断。"},
            {"paragraph": 2, "belongs_to": "主线", "why": "第二段用当天取舍印证主线。"},
            {"paragraph": 3, "belongs_to": "副线", "why": "第三段围绕直接相连的副线给出判断。"},
        ]
        res_ok = dv.evaluate_verdict(dict(base3, paragraph_mainlines=good_rows), s3, body=body3)
        self.assertTrue(res_ok["pass"], res_ok["issues"])

    def test_p02_blocks_judge_rewrite_leak_and_marks_judge_invalid(self):
        import v2_judge as vj
        # 12-23 第一轮 5 种替写结构的匿名同构版（真实私人口径不进仓库）
        anon_five = [
            "S05：删掉查不到的时间关系。改成「你下午写下『边界要自己定』，这是你自己的分类标准」",
            "S14：把传闻和事实分开。改成「某厂在招交叉岗，流出信息称顶尖年薪到千万」",
            "S17：补上衔接或换落点。要么写成「你搭工具链时编码已经能交给模型，卡点变成把需求说清」",
            "S19：去掉派任务口吻，改成判断句：「这套做法和你自己搭的工具链是同一路子：记忆落成纯文本」",
            "S25：接到实际处境再写，例如「你清单里『每次都是我先认错』正卡在第二步：一次只谈一件事」",
        ]
        for text in anon_five:
            self.assertTrue(vj.find_judge_rewrite_leak({"problems": [text]}), text)
            res = dv.evaluate_verdict(dict(self.good, problems=[text]), self.sentences)
            self.assertFalse(res["pass"], text)
            self.assertTrue(res["judge_invalid"], text)

        bad_comment = dict(self.good, comment="整体不错，首句建议改为：「先写验收标准再定范围。」")
        res_c = dv.evaluate_verdict(bad_comment, self.sentences)
        self.assertFalse(res_c["pass"])
        self.assertTrue(res_c["judge_invalid"])

        bad_why = json.loads(json.dumps(self.good))
        bad_why["sentences"][0]["why"] = "这里可以写成「今天最大的分水岭是先写验收标准」。"
        res_w = dv.evaluate_verdict(bad_why, self.sentences)
        self.assertFalse(res_w["pass"])
        self.assertTrue(res_w["judge_invalid"])

        # 正常指出缺陷 + 复审确认语不得误伤
        legit = json.loads(json.dumps(self.good))
        legit["comment"] = "S01「先做小再做大有了可执行的定义」成立，若后续微调请朝具体后果方向深化，不偏离主线。"
        legit["sentences"][0]["why"] = "已改为「流出信息称」，不再写成既成事实，与来源一致。"
        res_legit = dv.evaluate_verdict(legit, self.sentences)
        self.assertTrue(res_legit["pass"], res_legit["issues"])
        self.assertFalse(res_legit["judge_invalid"])

        for past in (
            "作者已把传闻改成『流出信息称』，归属正确。",
            "他把计划改成『十一点前定两个闹钟』，这是他的决定，转述即可。",
        ):
            self.assertFalse(vj.find_judge_rewrite_leak({"problems": [past]}), past)

    def test_judge_prompt_contains_v210_gates_and_no_contradiction(self):
        prompt, _ = dv.build_judge_prompt(self.body, {}, "虚构笔记", "虚构原话")
        for marker in ("insight_irreplaceable", "insight_delta", "tone_boundary", "mainline_focus", "评审与写作解耦"):
            self.assertIn(marker, prompt)
        # P0-2：不再出现矛盾的「写清怎么改」
        self.assertNotIn("写清怎么改", prompt)
        # P1-3：包含换说法派任务/挑刺示例
        self.assertIn("你可以试试：", prompt)
        self.assertIn("却没记价格、数量和理由", prompt)


class V210MainlineArtifactTests(unittest.TestCase):
    def test_p12_check_mainline_artifact_catches_missing_incomplete_and_preset_external(self):
        day = date(2026, 1, 8)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) 缺文件
            r0 = dv.check_mainline_artifact(root, day)
            self.assertFalse(r0["exists"])
            self.assertIn("mainline_file_missing", {a["rule"] for a in r0["advisories"]})

            # 2) 12-23 同款：无 3 候选 + 预设支撑主线的外部材料
            state = root / "state"
            state.mkdir()
            mf = state / f"mainline-{day.isoformat()}.md"
            mf.write_text(
                "# 2026-01-08 主线\n\n## 主线（一句话）\n今天的主线。\n\n"
                "## 支撑主线的外部材料（写进摘要第二段）\n- 009\n- 027\n",
                encoding="utf-8",
            )
            r1 = dv.check_mainline_artifact(root, day)
            rules1 = {a["rule"] for a in r1["advisories"]}
            self.assertIn("mainline_candidates_incomplete", rules1)
            self.assertIn("mainline_self_check_missing", rules1)
            self.assertIn("mainline_preset_external_material", rules1)

            # 3) 合规 3 个候选判断 + 两条自检 + 无预设外部材料
            mf.write_text(
                "# 2026-01-08 主线\n\n"
                "## 候选 1：范围按可验收来划\n- 换一天是否成立：否\n- 比他原话多说清了什么：把口头原则落成筛选尺子\n\n"
                "## 候选 2：评测集要攒真实失败用例\n- 换一天是否成立：是\n- 比他原话多说清了什么：有限\n\n"
                "## 候选 3：先做减法再做加法\n- 换一天是否成立：是\n- 比他原话多说清了什么：泛泛\n",
                encoding="utf-8",
            )
            r2 = dv.check_mainline_artifact(root, day)
            self.assertEqual(r2["candidates_count"], 3)
            self.assertTrue(r2["has_self_checks"])
            self.assertFalse(r2["has_preset_external"])
            self.assertEqual(r2["advisories"], [])


class V210LeanAndSyncTests(unittest.TestCase):
    def test_skill_md_and_standard_are_lean_and_clean(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        std = (SKILL / "references" / "coach-writing-standard.md").read_text(encoding="utf-8-sig")
        self.assertRegex(skill, r"# 破万卷（v2\.\d+\.\d+）")
        self.assertIn("候选判断", skill)
        self.assertIn("懂他的同行朋友", skill)
        self.assertIn("他为什么转这条", skill)
        self.assertIn("--writer-model", skill)
        self.assertIn("思考强度 max", skill)
        self.assertNotIn("对齐", skill)
        self.assertNotIn("对齐", std)
        self.assertNotIn("落地", skill)
        self.assertNotIn("落地", std)
        self.assertIn("他为什么转这条", std)
        self.assertLess(len(skill.splitlines()), 80)
        self.assertLess(len(std.splitlines()), 75)

    def test_p03_no_legacy_action_rule_left_in_skill(self):
        for rel in (
            "scripts/powanjuan.py",
            "scripts/daily_v16.py",
            "references/data-and-templates.md",
            "SKILL.md",
            "references/coach-writing-standard.md",
        ):
            text = (SKILL / rel).read_text(encoding="utf-8-sig")
            self.assertNotIn("确实重要才写一句", text, f"legacy action wording still in {rel}")
            self.assertNotIn("写清怎么改", text, f"legacy judge rewrite wording still in {rel}")

    def test_run_card_synced_to_v210(self):
        card = (SKILL / "references" / "daily-run-prompt.md").read_text(encoding="utf-8-sig")
        self.assertIn("同行朋友", card)
        self.assertIn("候选判断", card)
        self.assertIn("不替写改句", card)



class V210R3HardeningTests(unittest.TestCase):
    """v2.1.0-r3：自然段口径、敷衍硬化、反替写 5 型、judge_invalid 不占轮次。"""

    def setUp(self):
        self.body = v16_support.three_layer_body(["001"])
        self.sentences = dv.judge_sentences(self.body)
        self.good = json.loads(v16_support.pass_verdict(self.sentences))

    def test_natural_paragraph_count_blank_line_not_line_break(self):
        # 三行无空行 = 1 个自然段（12-17 同款）
        one_para = "第一行判断。\n第二行承接。\n第三行收口。"
        body1 = v16_support.three_layer_body(["001"], summary=one_para)
        s1 = dv.judge_sentences(body1)
        self.assertEqual(dv._expected_summary_paragraph_count(s1, body=body1), 1)
        self.assertEqual(sorted({s["paragraph"] for s in s1 if s.get("layer") == "今日摘要"}), [1])

        # 空行分隔 = 3 自然段
        three = "第一段判断。\n\n第二段印证。\n\n第三段收口。"
        body3 = v16_support.three_layer_body(["001"], summary=three)
        s3 = dv.judge_sentences(body3)
        self.assertEqual(dv._expected_summary_paragraph_count(s3, body=body3), 3)

        # 标题行 / 作者行不计入
        dirty = "# 破万卷日报\n\n> 作者：豆包\n\n第一段。\n\n第二段。"
        # parse_layers 会把脏前缀留在摘要时也要排除
        paras = dv.summary_natural_paragraphs(dirty)
        self.assertEqual(len(paras), 2)

    def test_insight_quote_first_para_advisory_uses_natural_para(self):
        three = (
            "第一段先亮出今天的取舍判断：每一版只留能验收的部分。\n\n"
            "第二段用下午的决定印证。\n\n"
            "第三段落在副线。"
        )
        body = v16_support.three_layer_body(["001"], summary=three)
        sents = dv.judge_sentences(body)
        v = json.loads(v16_support.pass_verdict(sents))
        p1 = next(s for s in sents if s.get("paragraph") == 1)
        v["insight_quote"] = p1["text"]
        v["reusable_quote"] = p1["text"]
        res = dv.evaluate_verdict(v, sents, body=body)
        self.assertTrue(res["pass"], res["issues"])
        self.assertFalse(any("insight_quote 未落在" in a for a in res.get("advisories", [])))

    def test_filler_rejects_repetition_and_empty_shells(self):
        for bad in (
            "无无无无无无无无",
            "略略略略",
            "哈哈哈哈",
            "比原话多说了一些东西",
            "总结了今天的内容",
            "没有新增内容，没有新增",
            "有一定启发",
        ):
            bad_v = dict(self.good, insight_delta=bad)
            res = dv.evaluate_verdict(bad_v, self.sentences, body=self.body)
            self.assertFalse(res["pass"], bad)
            self.assertTrue(any("insight_delta" in i for i in res["issues"]), res["issues"])

        for bad in ("略略略略", "哈哈哈哈"):
            bad_v = dict(self.good, mainline=bad)
            res = dv.evaluate_verdict(bad_v, self.sentences, body=self.body)
            self.assertFalse(res["pass"], bad)

    def test_anon_five_rewrite_patterns_and_past_tense_ok(self):
        import v2_judge as vj
        anon_five = [
            "S05：删掉查不到的时间关系。改成「你下午写下『边界要自己定』，这是你自己的分类标准」",
            "S14：把传闻和事实分开。改成「某厂在招交叉岗，流出信息称顶尖年薪到千万」",
            "S17：补上衔接或换落点。要么写成「你搭工具链时编码已经能交给模型，卡点变成把需求说清」",
            "S19：去掉派任务口吻，改成判断句：「这套做法和你自己搭的工具链是同一路子：记忆落成纯文本」",
            "S25：接到实际处境再写，例如「你清单里『每次都是我先认错』正卡在第二步：一次只谈一件事」",
        ]
        for text in anon_five:
            self.assertTrue(vj.find_judge_rewrite_leak({"problems": [text]}), text)

        for past in (
            "作者已把传闻改成『流出信息称』，归属正确。",
            "他把计划改成『十一点前定两个闹钟』，这是他的决定，转述即可。",
            "已改为「流出信息称」，不再写成既成事实。",
            "原文已写成『流出信息称』，归属正确。",
        ):
            self.assertFalse(vj.find_judge_rewrite_leak({"problems": [past]}), past)

    def test_judge_invalid_does_not_burn_style_round_budget(self):
        import v2_judge as vj
        history = [
            {"pass": False, "judge_invalid": True, "issue_category": "style_only", "time": f"t{i}"}
            for i in range(4)
        ]
        current = {
            "pass": False,
            "judge_invalid": True,
            "issues": ["评审无效（需重跑评审）"],
            "verdict": {},
            "time": "t4",
        }
        budget = vj.round_budget_status(history, current)
        self.assertEqual(budget["style_rounds_used"], 0)
        self.assertEqual(budget["style_round_limit"], 3)
        self.assertTrue(budget["can_continue"])
        self.assertEqual(budget["category"], "judge_invalid")

    def test_history_jsonl_persists_judge_invalid_key(self):
        # 静态检查：写入 history 的字段元组必须包含 judge_invalid
        src = (SKILL / "scripts" / "powanjuan.py").read_text(encoding="utf-8")
        self.assertIn('"judge_invalid"', src)
        self.assertRegex(
            src,
            r'for k in \([^)]*"pass".*"judge_invalid".*"issues"',
        )


class R4RewriteGateTests(unittest.TestCase):
    """v2.1.0-r4：伪装成确认语的替写建议、正常确认语与原话引用、无效评审 issues 不回传原文。"""

    DISGUISED = [
        "建议作者把这里改成『先把节奏稳住』",
        "应该把传闻改成『流出信息称』",
        "作者应该把这里改成「先把节奏稳住」。",
        "作者可以把传闻改成「流出信息称」。",
        "他可以把这句改成「先把节奏稳住」。",
        "建议他把这句改成「先把节奏稳住」。",
        "作者不妨把这句改成「先把节奏稳住」。",
        "作者需要把这句改成「先把节奏稳住」。",
        "正文可以把这句改成「先把节奏稳住」。",
        "日报应当把这句改成「先把节奏稳住」。",
        "作者最好把这句改成「先把节奏稳住」。",
        "他已把传闻改成『流出信息称』，但下一句建议改成『若属实』。",
    ]

    NORMAL = [
        "S05：删掉查不到的时间关系，只保留他下午写下的原话。",
        "上一轮指出的 S14 已改为「流出信息称」，本轮核对无误。",
        "S14 已经改为「流出信息称」，与来源一致。",
        "作者已把传闻改成「流出信息称」，归属正确。",
        "作者已把传闻改成『流出信息称』，归属正确。",
        "他把计划改成『十一点前定两个闹钟』，这是他的决定，转述即可。",
        "已将原句改为『……』",
        "改成了客观陈述",
        "S03：第二段把三篇不相干文章硬串在一起，应收回到他当天自己的判断。",
        "S01：首句按时间复述事件，方向是改成先下判断。",
        "S02：这里不宜改成对他的要求，方向是转述他的决定。",
        "建议改为围绕他当天的原话展开。",
        "示范性的空话太多，信息增量不足。",
        "原文已写成『流出信息称』，归属正确。",
        "已将原句改为「流出信息称」。",
        "作者已将原句改为「流出信息称」，与来源一致。",
        "这一句已经改成了客观陈述。",
        "本轮作者把 S14 改成「流出信息称」，归属已正确。",
        "他在随笔里写道，例如「每次都是我先认错」，日报引用准确。",
        "日报引用了他的原话，比如「节奏先稳住」，没有改写。",
        "例如「每次都是我先认错」这句原话，日报没有引用，可以考虑。",
        "第二轮他把「被当成首选方向」改成「若属实」，降了一档，处理得当。",
    ]

    @classmethod
    def setUpClass(cls):
        import sys
        scripts = str(SKILL / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import v2_judge
        cls.vj = v2_judge
        cls.body = v16_support.three_layer_body(["001"])
        cls.sentences = dv.judge_sentences(cls.body)
        cls.good = json.loads(v16_support.pass_verdict(cls.sentences))

    def _leak(self, text):
        return bool(self.vj.find_judge_rewrite_leak({"problems": [text]}))

    def test_r4_disguised_suggestions_all_caught(self):
        missed = [t for t in self.DISGUISED if not self._leak(t)]
        self.assertEqual(missed, [], missed)

    def test_r4_normal_confirmations_and_quotes_not_flagged(self):
        fp = [t for t in self.NORMAL if self._leak(t)]
        self.assertEqual(fp, [], fp)

    def test_r4_example_quote_reference_vs_replacement(self):
        for cite in (
            "比如原文里的「节奏先稳住」语气偏重。",
            "例如他原话提到「节奏先稳住」，日报照录。",
            "比如第2句「节奏先稳住」是他自己的说法。",
        ):
            self.assertFalse(self._leak(cite), cite)
        for repl in (
            "可以写成判断句，例如「先把节奏稳住」。",
            "S25：接到实际处境再写，例如「你清单里『每次都是我先认错』正卡在第二步」",
        ):
            self.assertTrue(self._leak(repl), repl)

    def test_r4_multi_clause_confirmation_does_not_mask_later_suggestion(self):
        self.assertTrue(self._leak("作者已将原句改为「流出信息称」；下一句可以改成「若属实」。"))
        self.assertTrue(self._leak("S14 已改为「流出信息称」。末句建议写成「先把节奏稳住」。"))

    def test_r4_judge_invalid_issues_do_not_leak_rewrite(self):
        secret = "先把节奏稳住再谈推进"
        bad = dict(
            self.good,
            problems=[f"S01：首句只是复述。建议作者把这里改成『{secret}』"],
            comment=f"整体可以，例如「{secret}」更好。",
        )
        bad["sentences"] = json.loads(json.dumps(self.good["sentences"]))
        bad["sentences"][0]["ok"] = False
        bad["sentences"][0]["issues"] = ["generic"]
        bad["sentences"][0]["why"] = f"这里可以写成「{secret}」。"
        res = dv.evaluate_verdict(bad, self.sentences, body=self.body)
        self.assertTrue(res["judge_invalid"])
        self.assertFalse(res["pass"])
        joined = "\n".join(res["issues"])
        self.assertNotIn(secret, joined)
        self.assertNotIn("建议作者把这里改成", joined)
        self.assertIn("problems[1]", joined)
        self.assertIn("重跑", joined)
        self.assertEqual(res["advisories"], [])

    def test_r4_valid_fail_still_returns_problems(self):
        bad = dict(self.good, verdict="FAIL", problems=["S01：首句按时间复述事件，方向是先下判断。"])
        res = dv.evaluate_verdict(bad, self.sentences, body=self.body)
        self.assertFalse(res["judge_invalid"])
        self.assertTrue(any("首句按时间复述事件" in i for i in res["issues"]), res["issues"])


    def test_r5_tone_boundary_prompt_exempts_normal_gains_and_self_plan(self):
        prompt, _ = dv.build_judge_prompt(self.body, {}, "虚构笔记", "虚构原话")
        for marker in (
            "以下不算派任务",
            "正常说明「对你有什么用」的落点",
            "顺着读者原话转述读者自己已经定好的安排或决定",
            "凭空替读者布置新任务、下命令/祈使句",
        ):
            self.assertIn(marker, prompt)


if __name__ == "__main__":
    unittest.main()
