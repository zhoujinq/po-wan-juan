"""v2.1.2：用户原文随笔笔记红线与轻量硬门。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "po-wan-juan" / "scripts"))

import daily_v16 as dv
import v2_attribution as va


class UserNoteRedlineTests(unittest.TestCase):
    def test_note_prompt_contains_user_note_redline(self):
        self.assertIn("用户原文随笔红线", dv.NOTE_TASK_TEMPLATE)
        self.assertIn("待验证", dv.NOTE_TASK_TEMPLATE)
        self.assertIn("如实转述", dv.NOTE_TASK_TEMPLATE)

    def test_rejects_downgraded_user_note_with_extract(self):
        extract = {
            "id": "20261224-004",
            "status": "用户原文",
            "text": "腾讯LLM确实跟不上步伐",
        }
        polluted = {
            "id": "20261224-004",
            "read": True,
            "title": "随笔",
            "gist": "你在2026年12月23日23:59记下的一句判断：腾讯LLM确实跟不上步伐。它是一条待验证的本人判断，不是已经核过的结论。",
            "points": [
                "判断内容（本人原话）：腾讯的LLM确实跟不上步伐。",
                "材料里没有支撑：没有写具体是哪一代模型，所以这条只能当待验证判断用，不能当结论引用。",
            ],
            "category": "课题",
            "keep": True,
            "use_for_you": "这是一条你自己提出的待验证判断。",
            "not_keep_reason": "",
            "speaker_attribution": "self",
            "own_words": "腾讯LLM确实跟不上步伐",
            "quoted_text": "",
        }
        problems = dv.validate_note(polluted, "004", extract=extract)
        self.assertTrue(any("审计/降级口吻" in p for p in problems), problems)

    def test_rejects_downgraded_user_note_without_extract(self):
        polluted = {
            "id": "20261224-004",
            "read": True,
            "title": "随笔",
            "gist": "作者写下了一句判断，但不能当结论引用。",
            "points": ["原话：腾讯LLM确实跟不上步伐。"],
            "category": "课题",
            "keep": True,
            "use_for_you": "无",
            "not_keep_reason": "",
            "speaker_attribution": "self",
            "own_words": "腾讯LLM确实跟不上步伐",
            "quoted_text": "",
        }
        problems = va.validate_note_attribution(polluted)
        self.assertTrue(any("审计/降级口吻" in p for p in problems), problems)

    def test_accepts_faithful_user_note(self):
        extract = {
            "id": "20261224-004",
            "status": "用户原文",
            "text": "腾讯LLM确实跟不上步伐",
        }
        clean = {
            "id": "20261224-004",
            "read": True,
            "title": "随笔",
            "gist": "2026年12月23日23:59记下的一句本人随笔：腾讯LLM确实跟不上步伐。",
            "points": [
                "本人原话：腾讯LLM确实跟不上步伐。",
                "记录时间：2026-12-23 23:59，属纯本人随笔，无引用或转发。",
            ],
            "category": "课题",
            "keep": True,
            "use_for_you": "记录你对腾讯大模型的当下观察，可与当天关于腾讯混元的材料对照。",
            "not_keep_reason": "",
            "speaker_attribution": "self",
            "own_words": "腾讯LLM确实跟不上步伐",
            "quoted_text": "",
        }
        self.assertEqual(dv.validate_note(clean, "004", extract=extract), [])

    def test_does_not_false_positive_on_external_article_or_own_words(self):
        ext_extract = {
            "id": "20261224-010",
            "status": "已读",
            "text": "某行业分析文章讨论了若干观点。",
        }
        ext_note = {
            "id": "20261224-010",
            "read": True,
            "title": "行业分析",
            "gist": "文章提出了几条待验证假设，材料里没有支撑数据。",
            "points": ["原文列举了若干猜想。"],
            "category": "新信息",
            "keep": True,
            "use_for_you": "参考",
            "not_keep_reason": "",
            "speaker_attribution": "external",
            "own_words": "",
            "quoted_text": "",
        }
        self.assertEqual(dv.validate_note(ext_note, "010", extract=ext_extract), [])

        own_extract = {
            "id": "20261224-011",
            "status": "用户原文",
            "text": "这个想法目前只是待验证假设，明天再试",
        }
        own_note = {
            "id": "20261224-011",
            "read": True,
            "title": "随笔",
            "gist": "你记下这个想法目前只是待验证假设，明天再试。",
            "points": ["本人原话：这个想法目前只是待验证假设，明天再试。"],
            "category": "点子",
            "keep": True,
            "use_for_you": "跟进次日实验。",
            "not_keep_reason": "",
            "speaker_attribution": "self",
            "own_words": "这个想法目前只是待验证假设，明天再试",
            "quoted_text": "",
        }
        self.assertEqual(dv.validate_note(own_note, "011", extract=own_extract), [])


if __name__ == "__main__":
    unittest.main()
