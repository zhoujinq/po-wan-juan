"""v2.0.0 范式与架构重构回归测试：
1. --strict fail-closed 门控（候选稿自动定位真跑四道门；缺失数据根/日期直接报错）
2. 候选稿全链路（validate / judge-* / finish-daily --file）与 per-sha 评审隔离不覆盖原正式版
3. finish-daily 先校验后写归档（失败绝不改原文件）
4. 显式 promote-daily（原正式版自动备份进 daily/archive/ + 原子升级 + 评审连续有效）
5. 笔记层归属前移（破折号拆分 own_words/quoted_text，类〔039〕脱敏样例在笔记阶段拦截）
6. 范式去机械化（350 字下限与「你」次数降为 advisories 软提示，>400 仍硬拦截）
7. 防跨轮翻案评审、中文分号不误切句、分层轮次预算（事实/归属无限轮，纯措辞限 3 轮）
8. 22 点执行卡与全套文档 v2.0.0 一致性（含 95% 生活/个人成长行动句边界）

全部使用 100% 脱敏虚构样本与临时目录，不触碰任何本机私人数据。
"""

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v16_support  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "po-wan-juan"
SPEC = importlib.util.spec_from_file_location("powanjuan_v200", SKILL / "scripts" / "powanjuan.py")
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

dv = powanjuan.daily_v16()
vc = powanjuan.v2_candidates()
va = powanjuan.v2_attribution()
vj = powanjuan.v2_judge()

DAY = "2026-12-13"
DAY_OBJ = date.fromisoformat(DAY)


def call(fn, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(SimpleNamespace(**kwargs))
    return code, json.loads(out.getvalue())


def make_valid_daily(summary: str, day_str: str = DAY) -> str:
    """构造一份覆盖 001–008（8 条虚构条目）的三层合规日报。"""
    gains = "\n".join(
        f"{i}. 虚构机制第 {i} 条给出了可验证的量化判据，能直接替代拍脑袋。对你有什么用：下次评估方案先核对第 {i} 条边界条件。〔00{i}〕"
        for i in range(1, 9)
    )
    return (
        f"# 破万卷日报 {day_str}\n\n"
        f"## 今日摘要\n\n{summary}\n\n"
        f"## 今日收获\n\n{gains}\n\n"
        "## 分类档案\n\n"
        "### 课题\n- 虚构课题记录 〔001〕\n\n"
        "### 点子\n- 虚构点子记录 〔002〕\n\n"
        "### 新信息\n- 虚构新信息 〔003〕\n- 虚构新信息二 〔004〕\n\n"
        "### 真知灼见\n- 虚构洞察 〔005〕\n- 虚构洞察二 〔006〕\n\n"
        "### 时政热点\n- 虚构热点 〔007〕\n\n"
        "### 技术突破\n- 虚构突破 〔008〕\n\n"
        "### 读过但不留\n无\n\n"
        "---\n\n"
        "## 今日材料\n- 〔001〕虚构材料\n"
    )


def seed_day(root: Path, day_str: str = DAY, *, with_unviewed_image: bool = False, with_notes: bool = True):
    call(powanjuan.command_init, root=str(root), timezone="Asia/Shanghai")
    ext_dir = root / "memory" / "extracts" / day_str
    notes_dir = root / "memory" / "notes" / day_str
    ext_dir.mkdir(parents=True, exist_ok=True)
    notes_dir.mkdir(parents=True, exist_ok=True)
    prefix = day_str.replace("-", "")
    for i in range(1, 9):
        item_id = f"{prefix}-00{i}"
        entry = {
            "id": item_id,
            "carrier": "随笔" if i == 1 else "公众号文章",
            "status": "用户原文" if i == 1 else "全文已读",
            "title": f"虚构标题{i}",
            "text": "先做最小一步再复盘" if i == 1 else f"虚构正文内容第{i}篇，包含可核对的事实与边界。",
            "images": [{"file": "img01.png", "desc": ""}] if (with_unviewed_image and i == 2) else [],
        }
        (ext_dir / f"{item_id}.json").write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        if with_notes:
            note = {
                "id": item_id,
                "read": True,
                "title": f"虚构标题{i}",
                "gist": f"虚构笔记第{i}篇的核心机制与结论。",
                "points": [f"虚构要点{i}A", f"虚构要点{i}B"],
                "category": "新信息",
                "keep": True,
                "use_for_you": f"虚构用途{i}",
                "not_keep_reason": "",
                "speaker_attribution": "self" if i == 1 else "external",
                "own_words": "先做最小一步再复盘" if i == 1 else "",
                "quoted_text": "",
            }
            (notes_dir / f"{item_id}.json").write_text(json.dumps(note, ensure_ascii=False), encoding="utf-8")


class StrictFailClosedAndCandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pwj-v2-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "data"
        self.summary_v1 = (
            "虚构材料里反复强调先跑通最小闭环，和你凌晨写下的先做最小一步再复盘指向同一处："
            "你缺的不是更多分析框架，而是把已经算清的那一步立刻落地。\n\n"
            "你今天看到的对照样本把门槛讲透了，真正拉开差距的不是工具花哨，而是每天留出固定时间把动作做完。"
            "对你来说，今晚先做完最小闭环，比继续加规则更值。"
        )
        self.summary_v2 = (
            "虚构材料关于边界条件的对照，和你写下的先做最小一步再复盘合在一起说明一件事："
            "你现在最该砍掉的是无休止的自我内耗，直接按已有判据执行。\n\n"
            "你把规则收紧到客观事实之后，节奏反而更稳；把精力留给生活与个人成长主线，收益远高于空转。"
        )

    def test_rewrite_candidate_runs_all_four_gates_and_blocks_missing_image_or_notes(self):
        seed_day(self.root, with_unviewed_image=True, with_notes=False)
        cand = self.root / "daily" / f"{DAY}-重写版.md"
        cand.parent.mkdir(parents=True, exist_ok=True)
        cand.write_text(make_valid_daily(self.summary_v1), encoding="utf-8")

        code, res = call(powanjuan.command_validate_daily, file=str(cand), limit=400, strict=True)
        self.assertEqual(code, 2)
        rules = {v["rule"] for v in res["violations"]}
        self.assertIn("image_unviewed", rules)
        self.assertIn("notes_missing", rules)
        self.assertEqual(res["gates"]["images"], "failed")
        self.assertEqual(res["gates"]["notes"], "failed")
        self.assertEqual(res["gates"]["coverage"], "failed")
        self.assertTrue(res["is_candidate"])

    def test_strict_fails_closed_when_data_root_or_day_missing(self):
        seed_day(self.root)
        # Case 1: daily/ 下无日期文件名
        bad_name = self.root / "daily" / "draft-rewrite.md"
        bad_name.write_text(make_valid_daily(self.summary_v1), encoding="utf-8")
        code, res = call(powanjuan.command_validate_daily, file=str(bad_name), limit=400, strict=True)
        self.assertEqual(code, 2)
        self.assertIn("strict_context_missing", {v["rule"] for v in res["violations"]})
        self.assertEqual(res["gates"]["coverage"], "failed")

        # Case 2: daily/ 下日期没有对应 extracts 目录
        missing_day = self.root / "daily" / "2026-12-30-重写版.md"
        missing_day.write_text(make_valid_daily(self.summary_v1, "2026-12-30"), encoding="utf-8")
        code2, res2 = call(powanjuan.command_validate_daily, file=str(missing_day), limit=400, strict=True)
        self.assertEqual(code2, 2)
        self.assertIn("strict_context_missing", {v["rule"] for v in res2["violations"]})

        # Case 3: 外部文件显式传 --root --date 但 extracts 不存在
        ext_file = Path(self.tmp.name) / "outside.md"
        ext_file.write_text(make_valid_daily(self.summary_v1), encoding="utf-8")
        code3, res3 = call(
            powanjuan.command_validate_daily,
            file=str(ext_file), root=str(self.root), date="2026-12-30", limit=400, strict=True,
        )
        self.assertEqual(code3, 2)
        self.assertIn("strict_context_missing", {v["rule"] for v in res3["violations"]})

    def test_per_sha_judge_isolation_and_promote_daily_archives_previous(self):
        seed_day(self.root)
        official = self.root / "daily" / f"{DAY}.md"
        cand = self.root / "daily" / f"{DAY}-重写版.md"
        official.write_text(make_valid_daily(self.summary_v1), encoding="utf-8")
        cand.write_text(make_valid_daily(self.summary_v2), encoding="utf-8")
        official_original_bytes = official.read_bytes()

        # 1) 先给原正式版记录 PASS 评审
        body_v1, _ = powanjuan.split_daily_body(official.read_text(encoding="utf-8"))
        rec1 = powanjuan.record_judge(
            self.root, DAY_OBJ, v16_support.pass_verdict(dv.judge_sentences(body_v1)),
            "评审模型甲", "撰写模型乙",
        )
        self.assertTrue(rec1["pass"])
        legacy_before = (self.root / "state" / f"judge-{DAY}.json").read_text(encoding="utf-8")

        # 2) 未评审候选稿不能 promote
        code_block, res_block = call(
            powanjuan.command_promote_daily, root=str(self.root), date=DAY, file=str(cand), limit=400,
        )
        self.assertEqual(code_block, 2)
        self.assertEqual(res_block["stage"], "judge")
        self.assertEqual(official.read_bytes(), official_original_bytes)

        # 3) 给候选稿跑 judge-prompt --file 和 judge-record --file
        code_p, res_p = call(powanjuan.command_judge_prompt, root=str(self.root), date=DAY, file=str(cand))
        self.assertEqual(code_p, 0)
        self.assertIn("state/judge/", res_p["prompt_file"].replace("\\", "/"))

        body_v2, _ = powanjuan.split_daily_body(cand.read_text(encoding="utf-8"))
        verdict_file = Path(self.tmp.name) / "v2-pass.json"
        verdict_file.write_text(v16_support.pass_verdict(dv.judge_sentences(body_v2)), encoding="utf-8")
        code_r, res_r = call(
            powanjuan.command_judge_record,
            root=str(self.root), date=DAY, file=str(cand),
            verdict_file=str(verdict_file), judge_model="评审模型甲", writer_model="撰写模型乙",
        )
        self.assertEqual(code_r, 0)
        self.assertTrue(res_r["is_candidate"])

        # 关键断言：原正式版的 state/judge-<day>.json 一字未动，原正式版依然 PASS 不报 judge_stale
        self.assertEqual((self.root / "state" / f"judge-{DAY}.json").read_text(encoding="utf-8"), legacy_before)
        self.assertEqual(powanjuan.judge_gate_violations(self.root, DAY_OBJ, body_v1), [])

        # 4) finish-daily --file 候选稿验收通过，但绝不自动覆盖正式版
        code_f, res_f = call(
            powanjuan.command_finish_daily,
            root=str(self.root), date=DAY, file=str(cand), limit=400, no_popup=True,
        )
        self.assertEqual(code_f, 0)
        self.assertTrue(res_f["is_candidate"])
        self.assertIn("promote-daily", res_f["next"])
        self.assertEqual(official.read_bytes(), official_original_bytes)

        # 5) 显式 promote-daily：原正式版自动备份进 daily/archive/，正式版原子切换为候选稿
        code_prom, res_prom = call(
            powanjuan.command_promote_daily, root=str(self.root), date=DAY, file=str(cand), limit=400,
        )
        self.assertEqual(code_prom, 0)
        backup = Path(res_prom["archived_previous"])
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.parent.name, "archive")
        self.assertEqual(backup.read_bytes(), official_original_bytes)
        new_body, _ = powanjuan.split_daily_body(official.read_text(encoding="utf-8"))
        self.assertEqual(dv.body_sha(new_body), dv.body_sha(body_v2))

        # 6) 升级后正式版直接过 finish-daily（评审连续有效）
        code_final, res_final = call(
            powanjuan.command_finish_daily,
            root=str(self.root), date=DAY, limit=400, no_popup=True,
        )
        self.assertEqual(code_final, 0, res_final)

    def test_finish_daily_does_not_modify_file_when_validation_fails(self):
        seed_day(self.root)
        official = self.root / "daily" / f"{DAY}.md"
        bad_text = make_valid_daily("字" * 420) + "\n自定义标记-绝不能在校验失败时被覆盖\n"
        official.write_text(bad_text, encoding="utf-8")
        before = official.read_bytes()

        code, res = call(
            powanjuan.command_finish_daily, root=str(self.root), date=DAY, limit=400, no_popup=True,
        )
        self.assertEqual(code, 2)
        self.assertEqual(res["stage"], "validate")
        self.assertEqual(official.read_bytes(), before)


class AttributionAndDeMechanizationTests(unittest.TestCase):
    def test_dash_splitter_separates_own_words_and_quote(self):
        res = va.split_dash_attribution("凌晨想通先行动 —— 一年试六次陌生社交，来源：虚构天书")
        self.assertEqual(res["own_words"], "凌晨想通先行动")
        self.assertEqual(res["quoted_text"], "一年试六次陌生社交，来源：虚构天书")
        self.assertEqual(res["speaker_attribution"], "mixed")
        self.assertTrue(res["has_dash_quote"])

        res2 = va.split_dash_attribution("纯本人随笔记录，没有破折号引用")
        self.assertEqual(res2["speaker_attribution"], "self")
        self.assertFalse(res2["has_dash_quote"])

    def test_note_attribution_blocks_case_039_style_misattribution_before_daily(self):
        extract = {
            "id": "20261213-039",
            "status": "用户原文",
            "text": "凌晨想通先行动 —— 一年试六次陌生社交，来源：虚构天书",
        }
        bad_note = {
            "id": "20261213-039",
            "read": True,
            "title": "随笔",
            "gist": "你一年试六次陌生社交后总结出行动心得。",
            "points": ["你一年试六次陌生社交的真实经历"],
            "category": "课题",
            "keep": True,
            "use_for_you": "对照主线",
            "not_keep_reason": "",
            "speaker_attribution": "self",
            "own_words": "一年试六次陌生社交",
            "quoted_text": "",
        }
        problems = dv.validate_note(bad_note, "039", extract=extract)
        self.assertTrue(len(problems) >= 2, problems)

        good_note = {
            "id": "20261213-039",
            "read": True,
            "title": "随笔",
            "gist": "你凌晨记下先行动的想法，并引用虚构天书里「一年试六次陌生社交」的方法。",
            "points": ["本人原话：凌晨想通先行动", "引用摘录：虚构天书建议一年试六次陌生社交"],
            "category": "课题",
            "keep": True,
            "use_for_you": "对照主线",
            "not_keep_reason": "",
            "speaker_attribution": "mixed",
            "own_words": "凌晨想通先行动",
            "quoted_text": "一年试六次陌生社交，来源：虚构天书",
        }
        self.assertEqual(dv.validate_note(good_note, "039", extract=extract), [])

    def test_short_summary_and_low_you_count_are_soft_advisories_not_hard_failures(self):
        with tempfile.TemporaryDirectory(prefix="pwj-v2-soft-") as td:
            root = Path(td) / "data"
            seed_day(root)
            concise_summary = (
                "虚构材料强调先跑通最小闭环，和你写下的先做最小一步指向同一处：先把边界条件落到行动上，"
                "再根据反馈迭代，而不是停在反复推演。\n\n"
                "真正拉开差距的是执行密度，今天把最小闭环做完就够了。"
            )
            daily = root / "daily" / f"{DAY}.md"
            daily.write_text(make_valid_daily(concise_summary), encoding="utf-8")

            code, res = call(powanjuan.command_validate_daily, file=str(daily), limit=400, strict=True)
            self.assertEqual(code, 0, res["violations"])
            self.assertTrue(res["ok"])
            adv_rules = {a["rule"] for a in res["advisories"]}
            self.assertIn("summary_below_recommended_floor", adv_rules)
            self.assertIn("summary_you_count_advisory", adv_rules)


class JudgeV2Tests(unittest.TestCase):
    def test_semicolon_does_not_split_sentences(self):
        body = (
            "## 今日摘要\n\n"
            "第一层把规则定死；第二层把边界留活，这才是完整的一句判断。\n\n"
            "## 今日收获\n\n"
            "1. 方法一省时间；方法二降风险。对你有什么用：按场景二选一。〔001〕\n\n"
            "## 分类档案\n\n### 课题\n无\n"
        )
        sents = dv.judge_sentences(body)
        summary_sents = [s for s in sents if s["layer"] == dv.LAYER_SUMMARY]
        self.assertEqual(len(summary_sents), 1)
        self.assertIn("；", summary_sents[0]["text"])

    def test_anti_flip_prompt_and_tiered_round_budget(self):
        with tempfile.TemporaryDirectory(prefix="pwj-v2-judge-") as td:
            root = Path(td) / "data"
            seed_day(root)
            daily = root / "daily" / f"{DAY}.md"
            s_pass = "虚构材料把边界条件讲清了，和你写下的先做最小一步指向同一处。"
            s_fix_v1 = "这里有一处需要改写的表述，下一轮会调整。"
            s_fix_v2 = "你今晚只需要先把最小闭环做完，其余推演明天再看。"
            daily.write_text(make_valid_daily(f"{s_pass}\n\n{s_fix_v1}"), encoding="utf-8")

            body1, _ = powanjuan.split_daily_body(daily.read_text(encoding="utf-8"))
            sents1 = dv.judge_sentences(body1)
            verdict1 = json.loads(v16_support.pass_verdict(sents1))
            verdict1["verdict"] = "FAIL"
            verdict1["sentences"][1]["ok"] = False
            verdict1["sentences"][1]["issues"] = ["misattribution"]
            verdict1["sentences"][1]["why"] = "引用归属混淆"
            verdict1["problems"] = ["S02：修正引用归属"]
            rec1 = powanjuan.record_judge(
                root, DAY_OBJ, json.dumps(verdict1, ensure_ascii=False), "评审模型甲", "撰写模型乙",
            )
            self.assertFalse(rec1["pass"])
            self.assertEqual(rec1["issue_category"], "fact_or_attribution")
            self.assertTrue(rec1["round_budget"]["unlimited"])
            self.assertTrue(rec1["round_budget"]["can_continue"])

            daily.write_text(make_valid_daily(f"{s_pass}\n\n{s_fix_v2}"), encoding="utf-8")
            prompt_file, _, _ = powanjuan.write_judge_prompt(root, DAY_OBJ)
            prompt_text = prompt_file.read_text(encoding="utf-8")
            self.assertIn("防跨轮翻案硬约束", prompt_text)
            self.assertIn("上一轮 PASS 且正文未改动的句子", prompt_text)
            self.assertIn("S01", prompt_text)
            self.assertIn("「今日收获」格式与行动句口径", prompt_text)

            history = [
                {"time": "t1", "pass": False, "issue_category": "style_only"},
                {"time": "t2", "pass": False, "issue_category": "style_only"},
            ]
            style_rec = {
                "time": "t3",
                "pass": False,
                "issues": ["S02：空话套话"],
                "gates": {"has_insight": True, "reusable": True},
                "verdict": {"sentences": [{"sid": "S02", "ok": False, "issues": ["generic"], "why": "偏泛"}]},
            }
            budget = vj.round_budget_status(history, style_rec, style_limit=3)
            self.assertEqual(budget["category"], "style_only")
            self.assertEqual(budget["style_rounds_used"], 3)
            self.assertFalse(budget["can_continue"])


class V2DocsAndPopupConsistencyTests(unittest.TestCase):
    def test_run_card_and_docs_aligned_to_v200(self):
        card = powanjuan.render_daily_run_card(day=DAY_OBJ)
        self.assertIn("# 破万卷 · 今日执行卡（v2.0.0）", card)
        self.assertIn("严禁凭空替我派任务", card)
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertIn("promote-daily", skill)
        self.assertIn("95%", skill)
        std = (SKILL / "references" / "coach-writing-standard.md").read_text(encoding="utf-8-sig")
        self.assertIn("v2.0.0", std)
        self.assertIn("95%", std)


    def test_ps1_scripts_keep_utf8_bom_for_windows_powershell(self):
        for name in ("windows-reminder.ps1", "show-result.ps1"):
            raw = (SKILL / "scripts" / name).read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), f"{name} 必须带 UTF-8 BOM 以兼容 Windows PowerShell 5.1")


if __name__ == "__main__":
    unittest.main()
