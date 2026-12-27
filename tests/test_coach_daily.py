"""第6轮 t55u 测试：个人认知教练定位——禁用语句/占位草稿/本地画像/writing_brief。

全部用合成数据与临时目录；不触网、不弹窗、不重启 Edge、不结束任何进程。
run-daily 集成用 mock 抽取器；show-result 相关用例在 test_daily_summary.py（只跑 -PrintMessage）。
"""

import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "po-wan-juan" / "scripts" / "powanjuan.py"
SPEC = importlib.util.spec_from_file_location("powanjuan", SCRIPT)
powanjuan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(powanjuan)

NEW_FORMAT = (
    "# 破万卷日报 2026-12-02\n\n## 今日摘要\n\n{body}\n\n---\n\n"
    "## 以下为非正文信息（今日材料 / 统计 / 降级 / 来源 / 路径）\n\n{nonbody}"
)

GOOD_BODY = (
    "今天最值得带走的判断：给 Agent 做记忆分层，本质是替未来的自己省注意力。"
    "这对你正在做的 Agent 产品是个提醒：信息密度和判断密度是两回事，产品该交付的是后者。"
    "你昨晚转给自己的那句「想清楚了再动手」，和这个判断是同一件事。"
    "信息一多，你就容易把「存下来」当成「学会了」，而真正能复用的判断只有那么几条，"
    "所以分层不是为了存更多，而是为了让那几条能被反复看见。"
    "今天读到的那篇讲检索的材料也指向同一处：召回不准的时候，存得再多也只是噪音。"
    "你真正缺的不是记忆容量，而是一条准入规则：什么值得存，什么只是当时觉得有用。"
    "把这句规则写下来，以后每次想存东西之前先对照一遍，存进去的才会是你一个月后还愿意翻的东西，"
    "第二层记忆也不会变成一个越堆越乱、最后谁都不想打开的仓库。"
    "小动作：今天给你的工具写一条长期记忆准入规则，一句话就够。"
)

FICTIONAL_SECRET = "虚构隐私暗号QXZY"

ARTICLE_HTML = (
    "<html><head><title>虚构文章标题</title></head>"
    '<body><div id="js_content"><p>这是虚构正文第一段。</p><p>第二段。</p></div></body></html>'
)


def call(function, **kwargs):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = function(SimpleNamespace(**kwargs))
    return code, json.loads(output.getvalue()), output.getvalue()


class FakeFetchArticle:
    def fetch_html(self, url, timeout=30):
        return ARTICLE_HTML

    def parse_article_html(self, html, base_url=""):
        spec = importlib.util.spec_from_file_location(
            "fa_real", ROOT / "po-wan-juan" / "scripts" / "fetch_article.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.parse_article_html(html, base_url)


class FakeBiliCC:
    def fetch_subtitle(self, url, out_dir, **kwargs):
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        text_file = out_dir / "fictional-subtitle.txt"
        text_file.write_text("第一句虚构字幕。\n第二句虚构字幕。", encoding="utf-8")
        return {
            "ok": True, "tool": "bili_cc.py(mock)", "bvid": "BV1fictional",
            "title": "虚构B站视频", "cid": 1, "level": "cc", "lan": "zh-CN",
            "chars": 12, "segments_count": 2, "login": True,
            "subtitle_file": str(text_file), "text_file": str(text_file),
            "attempts": [], "error": None,
        }


class ForbiddenPhraseTests(unittest.TestCase):
    """新格式正文禁用语句：每条规则各一例；violations 不回显原文；旧格式/非正文不查。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-r6-forbidden-")
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "daily.md"

    def validate(self, body, nonbody="统计与来源", limit=400):
        self.file.write_text(NEW_FORMAT.format(body=body, nonbody=nonbody), encoding="utf-8")
        return call(powanjuan.command_validate_daily, file=str(self.file), limit=limit)

    def assert_rule_hit(self, body, rule):
        code, result, raw = self.validate(body)
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        rules = [v["rule"] for v in result["violations"]]
        self.assertIn(rule, rules)
        for v in result["violations"]:
            self.assertEqual(set(v), {"rule", "hint", "position"})
            self.assertIsInstance(v["position"], int)
            self.assertGreaterEqual(v["position"], 0)
        return result, raw

    def test_title_marks_allowed(self):
        _, result, _ = self.validate("《虚构标题甲》里的判断值得记住。")
        self.assertNotIn("title_marks", [v["rule"] for v in result["violations"]])

    def test_count_phrase_hit(self):
        self.assert_rule_hit("今日共 12 条新记录，但判断只有一个。", "count_phrase")
        self.assert_rule_hit("今天共有三篇值得看，判断如下。", "count_phrase")

    def test_suggest_read_hit(self):
        self.assert_rule_hit("今天建议精读虚构乙文，其余随意。", "suggest_read")
        self.assert_rule_hit("建议只精读一篇，或者二选一。", "suggest_read")

    def test_skippable_hit(self):
        self.assert_rule_hit("没有价值的部分可以略过，判断如下。", "skippable")
        self.assert_rule_hit("其余无需处理，判断如下。", "skippable")

    def test_placeholder_hit(self):
        code, result, _ = self.validate(powanjuan.DAILY_PLACEHOLDER_BODY)
        self.assertEqual(code, 2)
        self.assertIn("placeholder", [v["rule"] for v in result["violations"]])
        # 占位正文本身不超长：不合格只因占位规则
        self.assertLessEqual(result["count_non_whitespace"], 400)

    def test_good_coach_body_passes(self):
        code, result, _ = self.validate(GOOD_BODY)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["violations"], [])
        self.assertEqual(result["format"], "new")

    def test_violations_do_not_echo_matched_text(self):
        marker = "虚构私密句QXZY"
        body = f"今天建议精读《{marker}》，共 5 条，其余可略过。"
        code, result, raw = self.validate(body)
        self.assertEqual(code, 2)
        self.assertNotIn(marker, raw)
        self.assertNotIn("今天建议精读", raw.replace("建议精读/建议只精读", ""))
        for v in result["violations"]:
            self.assertNotIn(marker, json.dumps(v, ensure_ascii=False))

    def test_legacy_format_not_checked(self):
        self.file.write_text(
            "# 旧日摘\n\n今天建议精读《虚构标题甲》，共 3 条，其余可略过。\n\n---\n\n来源",
            encoding="utf-8")
        code, result, _ = call(powanjuan.command_validate_daily, file=str(self.file), limit=400)
        self.assertEqual(code, 0)
        self.assertEqual(result["format"], "legacy")
        self.assertTrue(result["ok"])
        self.assertEqual(result["violations"], [])

    def test_nonbody_materials_with_titles_and_counts_pass(self):
        nonbody = (
            "**今日材料（标题清单与一句话要点）**\n"
            "- [20261202-001] 《虚构标题甲》（公众号文章｜全文已读）：虚构要点。亲读：候选。\n"
            "**统计**\n- 本次导出共 12 条消息：新增 10 条；建议精读清单见上。\n"
        )
        code, result, _ = self.validate(GOOD_BODY, nonbody=nonbody)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["violations"], [])


class CoachProfileTests(unittest.TestCase):
    """本地画像：init/migrate 建空白模板、已存在不覆盖、模板无个人信息、子命令不打印内容。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-r6-profile-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        code, _, _ = call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        self.assertEqual(code, 0)
        self.profile = self.root / "profile" / "coach-profile.json"

    def fill_fictional(self):
        data = json.loads(self.profile.read_text(encoding="utf-8"))
        data.update({
            "role_context": FICTIONAL_SECRET,
            "focus_areas": ["工作", "Agent 产品与工具"],
            "priorities": ["虚构优先项"],
            "tone": "写人话",
            "avoid": ["不写具体公司名"],
            "notes": "虚构备注",
        })
        self.profile.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data

    def test_init_creates_blank_template_without_personal_info(self):
        self.assertTrue(self.profile.is_file())
        data = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], 2)
        self.assertEqual(data["main_lines"], [])
        self.assertEqual(data["facts"], [])
        for field in ("role_context", "tone", "notes"):
            self.assertEqual(data[field], "")
        for field in ("focus_areas", "priorities", "avoid"):
            self.assertEqual(data[field], [])
        # 脚本内模板常量同样空白
        for field, value in powanjuan.COACH_PROFILE_TEMPLATE.items():
            if field != "schema_version":
                self.assertIn(value, ("", []))

    def test_init_never_overwrites_filled_profile(self):
        self.fill_fictional()
        code, result, _ = call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        self.assertEqual(code, 0)
        self.assertTrue(result["already_present"])
        self.assertIn(FICTIONAL_SECRET, self.profile.read_text(encoding="utf-8"))

    def test_migrate_backfills_blank_and_never_overwrites(self):
        self.profile.unlink()
        code, result, _ = call(powanjuan.command_migrate_config, root=str(self.root), archive_dir=None)
        self.assertEqual(code, 0)
        self.assertIn("profile/coach-profile.json", result["added"])
        data = json.loads(self.profile.read_text(encoding="utf-8"))
        self.assertEqual(data["role_context"], "")
        self.fill_fictional()
        code, result, _ = call(powanjuan.command_migrate_config, root=str(self.root), archive_dir=None)
        self.assertEqual(code, 0)
        self.assertNotIn("profile/coach-profile.json", result["added"])
        self.assertIn(FICTIONAL_SECRET, self.profile.read_text(encoding="utf-8"))

    def test_coach_profile_reports_blank_status(self):
        code, result, raw = call(powanjuan.command_coach_profile, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertTrue(result["exists"])
        self.assertFalse(result["filled"])
        self.assertEqual(result["missing_fields"],
                         ["role_context", "focus_areas", "priorities", "tone", "avoid", "notes"])
        self.assertEqual(result["path"], str(self.profile))

    def test_coach_profile_never_prints_content(self):
        self.fill_fictional()
        code, result, raw = call(powanjuan.command_coach_profile, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertTrue(result["filled"])
        self.assertEqual(result["missing_fields"], [])
        self.assertNotIn(FICTIONAL_SECRET, raw)
        self.assertNotIn("虚构优先项", raw)
        self.assertNotIn("虚构备注", raw)

    def test_coach_profile_broken_json_no_content_echo(self):
        self.profile.write_text("{不是合法JSON " + FICTIONAL_SECRET, encoding="utf-8")
        code, result, raw = call(powanjuan.command_coach_profile, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertFalse(result["parse_ok"])
        self.assertFalse(result["filled"])
        self.assertNotIn(FICTIONAL_SECRET, raw)

    def test_coach_profile_missing_file(self):
        self.profile.unlink()
        code, result, _ = call(powanjuan.command_coach_profile, root=str(self.root))
        self.assertEqual(code, 0)
        self.assertFalse(result["exists"])
        self.assertFalse(result["filled"])
        self.assertEqual(len(result["missing_fields"]), len(powanjuan.COACH_PROFILE_FIELDS))


class DraftPlaceholderTests(unittest.TestCase):
    """auto_daily_draft：正文＝占位（无书名号），材料入「今日材料」；validator 判不合格。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-r6-draft-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        self.root.mkdir(parents=True)
        self.extracts = [
            {"id": "20261202-001", "type": "link", "carrier": "公众号文章",
             "title": "虚构文章丙", "status": "全文已读",
             "source": "https://example.com/a", "text": "这是虚构正文第一句。第二句。"},
            {"id": "20261202-002", "type": "note", "title": "", "status": "用户原文",
             "source": "用户输入", "text": "一段虚构随笔。"},
            {"id": "20261202-003", "type": "image", "carrier": "其他图文",
             "title": "虚构贴图", "status": "未读全文", "source": "附件/虚构图.jpg", "text": ""},
        ]
        self.stats = {"total": 3, "unique": 3, "duplicate": 0, "read": 1, "failed": 0, "elapsed": 1.2}

    def draft(self):
        return powanjuan.auto_daily_draft(self.root, date(2026, 12, 2), self.extracts, self.stats)

    def test_body_is_single_line_placeholder_without_title_marks(self):
        body, fmt = powanjuan.split_daily_body(self.draft())
        self.assertEqual(fmt, "new")
        self.assertIn(powanjuan.DAILY_PLACEHOLDER_MARK, body)
        self.assertNotIn("《", body)
        self.assertNotIn("》", body)
        self.assertNotIn("建议", body)
        # v1.6：三层占位骨架，摘要层只有一行占位
        dv = powanjuan.daily_v16()
        layers = dv.parse_layers(body)
        self.assertEqual([x for x in layers["order"] if x in dv.LAYERS], list(dv.LAYERS))
        self.assertEqual(len([line for line in layers[dv.LAYER_SUMMARY].splitlines() if line.strip()]), 1)
        self.assertLessEqual(len(re.sub(r"\s+", "", layers[dv.LAYER_SUMMARY])), 400)

    def test_materials_titles_points_and_worth_in_nonbody(self):
        text = self.draft()
        nonbody = text.split("\n---\n", 1)[1]
        self.assertIn(powanjuan.NON_BODY_HEADING, nonbody)
        self.assertIn("今日材料", nonbody)
        # v1.3.2 起非正文只留「今日材料」：计数 / 未读与原因 / 明细位置；不列标题、要点、来源 URL
        self.assertIn("- 今日 3 条：", nonbody)
        self.assertIn("- 未读：003", nonbody)
        self.assertIn("memory/extracts/2026-12-02/", nonbody)
        self.assertNotIn("《虚构文章丙》", nonbody)
        self.assertNotIn("这是虚构正文第一句", nonbody)
        self.assertNotIn("https://example.com/a", nonbody)

    def test_placeholder_draft_rejected_by_validator(self):
        daily = Path(self.temp.name) / "daily.md"
        daily.write_text(self.draft(), encoding="utf-8")
        code, result, _ = call(powanjuan.command_validate_daily, file=str(daily), limit=400)
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertIn("placeholder", [v["rule"] for v in result["violations"]])

    def test_empty_extracts_still_placeholder_with_materials_note(self):
        text = powanjuan.auto_daily_draft(self.root, date(2026, 12, 2), [], self.stats)
        body, _ = powanjuan.split_daily_body(text)
        self.assertIn(powanjuan.DAILY_PLACEHOLDER_MARK, body)
        self.assertIn("今日 0 条：无条目", text)


class RunDailyBriefTests(unittest.TestCase):
    """run-daily 输出 writing_brief/draft_is_placeholder；week 输出 writing_brief；均不含画像内容。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pwj-r6-brief-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "synthetic-data"
        call(powanjuan.command_init, root=str(self.root), timezone="Asia/Shanghai")
        config_file = self.root / "config.json"
        config = json.loads(config_file.read_text(encoding="utf-8"))
        config["archive_dir"] = str(Path(self.temp.name) / "archive-store")
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        # 画像填虚构内容：验证任何输出都不回显
        profile = self.root / "profile" / "coach-profile.json"
        data = json.loads(profile.read_text(encoding="utf-8"))
        data.update({"role_context": FICTIONAL_SECRET, "focus_areas": ["工作"],
                     "priorities": ["虚构优先项"], "tone": "写人话",
                     "avoid": ["不写具体公司名"], "notes": "虚构备注"})
        profile.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self._orig_loader = powanjuan.load_sibling

        def fake_loader(name):
            if name == "fetch_article":
                return FakeFetchArticle()
            if name == "bili_cc":
                return FakeBiliCC()
            return self._orig_loader(name)

        powanjuan.load_sibling = fake_loader
        self.addCleanup(self._restore)

    def _restore(self):
        powanjuan.load_sibling = self._orig_loader

    def standard_zip(self):
        md = (
            "**虚构用户** · 2026-11-28 09:15\n\n"
            "[链接] 虚构文章一 https://example.com/a\n\n"
            "**虚构用户** · 2026-11-28 11:30\n\n"
            "这是一段虚构随笔。\n"
        )
        path = Path(self.temp.name) / "feed.zip"
        with zipfile.ZipFile(path, "w") as handle:
            handle.writestr("虚构聊天.md", md)
        return str(path)

    def run_daily(self, zip_path):
        return call(powanjuan.command_run_daily, root=str(self.root), zip=zip_path,
                    date="2026-11-28", budget=1800, item_timeout=90)

    def test_run_daily_emits_placeholder_flag_and_writing_brief(self):
        code, result, raw = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        self.assertTrue(result["draft_is_placeholder"])
        self.assertFalse(result["daily_valid"])
        brief = result["writing_brief"]
        self.assertIn("三层日报", brief["positioning"])
        self.assertTrue(brief["profile_file"].endswith("coach-profile.json"))
        self.assertTrue(brief["rules"])
        self.assertTrue(brief["forbidden"])
        # 画像内容绝不进入输出
        self.assertNotIn(FICTIONAL_SECRET, raw)
        self.assertNotIn("虚构优先项", raw)
        self.assertNotIn("虚构备注", raw)

    def test_run_daily_keeps_agent_final_body(self):
        daily = self.root / "daily" / "2026-11-28.md"
        daily.parent.mkdir(parents=True, exist_ok=True)
        final_text = NEW_FORMAT.format(body=GOOD_BODY, nonbody="**今日材料**\n- 虚构材料。")
        daily.write_text(final_text, encoding="utf-8")
        code, result, _ = self.run_daily(self.standard_zip())
        self.assertEqual(code, 0)
        self.assertFalse(result["daily_created"])
        self.assertFalse(result["draft_is_placeholder"])
        self.assertTrue(result["daily_valid"])
        # v1.4.0：正文原样保留；「今日材料」按抽取状态由脚本重算（防手写误标）
        after = daily.read_text(encoding="utf-8")
        self.assertEqual(powanjuan.split_daily_body(after)[0], powanjuan.split_daily_body(final_text)[0])
        self.assertNotIn("虚构材料。", after)
        self.assertRegex(after, r"- 今日 \d+ 条：")

    def test_week_writing_brief_without_profile_content(self):
        code, result, raw = call(powanjuan.command_week, date="2026-12-02", root=str(self.root))
        self.assertEqual(code, 0)
        brief = result["writing_brief"]
        self.assertTrue(brief["profile_file"].endswith("coach-profile.json"))
        self.assertTrue(any("认知" in rule for rule in brief["rules"]))
        self.assertTrue(any("亲读推荐" in rule for rule in brief["rules"]))
        self.assertNotIn(FICTIONAL_SECRET, raw)

    def test_daily_summary_body_status_placeholder(self):
        self.run_daily(self.standard_zip())
        code, summary, raw = call(powanjuan.command_daily_summary, root=str(self.root),
                                  date="2026-11-28", agent_seconds=None, archive_dir=None)
        self.assertEqual(code, 0)
        self.assertEqual(summary["body_status"], "placeholder")
        self.assertNotIn(FICTIONAL_SECRET, raw)


class ExampleAndRepoTests(unittest.TestCase):
    """示例同步＋仓库内无任何真实画像字段内容。"""

    def test_example_daily_passes_new_validator(self):
        example = ROOT / "examples" / "日摘-虚构示例.md"
        code, result, _ = call(powanjuan.command_validate_daily, file=str(example), limit=400)
        self.assertEqual(code, 0, result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["format"], "new")
        self.assertEqual(result["violations"], [])
        self.assertLessEqual(result["count_non_whitespace"], 400)
        text = example.read_text(encoding="utf-8")
        self.assertIn("今日材料", text.split("\n---\n", 1)[1])

    def test_example_coach_profile_is_fictional_and_complete(self):
        example = ROOT / "examples" / "coach-profile-虚构示例.json"
        data = json.loads(example.read_text(encoding="utf-8"))
        for field in powanjuan.COACH_PROFILE_FIELDS:
            self.assertIn(field, data)
        self.assertIn("虚构", data["role_context"])
        self.assertIn("虚构", data["notes"])
        self.assertTrue(data["focus_areas"])

    def test_repo_contains_no_real_coach_profile(self):
        # 仓库内不允许出现名为 coach-profile.json 的真实画像文件（任意层级）
        self.assertEqual(list(ROOT.rglob("coach-profile.json")), [])
        # 只允许虚构示例这一份画像样例
        samples = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.rglob("coach-profile*.json"))
        self.assertEqual(samples, ["examples/coach-profile-虚构示例.json"])
        # 脚本内模板空白（无真实个人信息）
        for field, value in powanjuan.COACH_PROFILE_TEMPLATE.items():
            if field != "schema_version":
                self.assertIn(value, ("", []))
        # .gitignore 有规则
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("coach-profile.json", gitignore)

    def test_docs_declare_coach_positioning_and_local_profile(self):
        skill = (ROOT / "po-wan-juan" / "SKILL.md").read_text(encoding="utf-8-sig")
        self.assertIn("懂他的同行朋友，不是新闻摘要", skill)
        self.assertIn("coach-profile.json", skill)
        self.assertIn("今日材料", skill)
        loop = (ROOT / "po-wan-juan" / "references" / "daily-loop.md").read_text(encoding="utf-8-sig")
        self.assertIn("个人认知教练", loop)
        self.assertIn("今日材料", loop)
        templates = (ROOT / "po-wan-juan" / "references" / "data-and-templates.md").read_text(encoding="utf-8-sig")
        self.assertIn("coach-profile.json", templates)
        self.assertIn("今日材料", templates)
        for readme in (ROOT / "README.md", ROOT / "po-wan-juan" / "README.md"):
            text = readme.read_text(encoding="utf-8-sig")
            self.assertIn("个人认知教练", text)
            self.assertIn("coach-profile.json", text)
        boundary = (ROOT / "docs" / "公开边界.md").read_text(encoding="utf-8-sig")
        self.assertIn("用户画像仅本地", boundary)


if __name__ == "__main__":
    unittest.main()