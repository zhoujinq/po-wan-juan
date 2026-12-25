"""v2.1.1：模型白名单、finish 拒绝禁用模型、句末〔编号〕切句修复。"""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'po-wan-juan' / 'scripts'))

import daily_v16 as dv
import powanjuan as pw
import v16_support

DAY = '2026-12-24'
DAY_OBJ = date.fromisoformat(DAY)


class AllowedModelsTests(unittest.TestCase):
    def test_allowlist_contains_only_two(self):
        self.assertEqual(
            pw.ALLOWED_DOUBAO_MODELS,
            frozenset({'MiniMax M4 高速', 'Kimi K3.1 Pro 高速'}),
        )

    def test_rejects_deepseek(self):
        with self.assertRaises(ValueError) as ctx:
            pw.assert_allowed_doubao_model('DeepSeek V4 Pro', role='评审模型')
        self.assertIn('DeepSeek', str(ctx.exception))

    def test_doubao_dispatch_rejects_forbidden_model(self):
        result = pw.doubao_dispatch(
            {'dispatch': 'unused.ps1', 'effort': 'max'},
            'proj', 'task', 'prompt',
            model='DeepSeek V4 Pro',
            runner=lambda cmd: {'ok': True},
        )
        self.assertFalse(result['ok'])
        self.assertIn('不在允许名单', result['error'])

    def test_skill_and_card_ban_deepseek(self):
        skill = (ROOT / 'po-wan-juan' / 'SKILL.md').read_text(encoding='utf-8')
        card = (ROOT / 'po-wan-juan' / 'references' / 'daily-run-prompt.md').read_text(encoding='utf-8')
        self.assertIn('禁止 DeepSeek', skill)
        self.assertIn('Kimi K3.1 Pro 高速', skill)
        self.assertIn('MiniMax M4 高速', skill)
        self.assertIn('禁止 DeepSeek', card)
        self.assertIn('Kimi K3.1 Pro 高速', card)


class OrphanRefSentenceTests(unittest.TestCase):
    def test_period_then_ref_reattached(self):
        body = (
            '## 今日摘要' + chr(10)*2 +
            '这是一句不可替换的短判断，用来占位摘要首句内容足够长一点。' + chr(10)*2 +
            '第二段继续写结论，不标来源。' + chr(10)*2 +
            '第三段收束。' + chr(10)*2 +
            '## 今日收获' + chr(10)*2 +
            '1. 虚构知识点：验收标准写在第一行。对你有什么用：定范围先问怎么验收〔001〕。' + chr(10) +
            '2. 另一条：方法一省时间；方法二降风险。对你有什么用：按场景二选一。〔002〕' + chr(10) +
            '3. orphan形式：正文一句。〔003〕' + chr(10)*2 +
            '## 分类档案' + chr(10)*2 + '### 课题' + chr(10) + '- 〔001〕条目' + chr(10)
        )
        gains = [s for s in dv.judge_sentences(body) if s['layer'] == '今日收获']
        texts = ' | '.join(s['text'] for s in gains)
        self.assertIn('〔002〕', texts)
        self.assertIn('〔003〕', texts)
        self.assertIn('〔001〕', texts)
        for s in gains:
            without = dv.SOURCE_REF_RE.sub('', s['text']).strip()
            self.assertGreaterEqual(dv.compact_len(without), 4)


class ForbiddenJudgeGateTests(unittest.TestCase):
    def test_finish_rejects_deepseek_pass_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'daily').mkdir()
            (root / 'state').mkdir()
            body = v16_support.three_layer_body(['001', '002', '003'])
            daily = root / 'daily' / f'{DAY}.md'
            daily.write_text(body + chr(10)*2 + '---' + chr(10)*2 + '## 今日材料' + chr(10) + '- 占位' + chr(10), encoding='utf-8')
            body_only = pw.split_daily_body(daily.read_text(encoding='utf-8'))[0]
            sha = dv.body_sha(body_only)
            record = {
                'date': DAY,
                'body_sha': sha,
                'judge_model': 'DeepSeek V4 Pro',
                'writer_model': 'MiniMax M4 高速',
                'independent': True,
                'pass': True,
                'issues': [],
            }
            (root / 'state' / f'judge-{DAY}.json').write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8'
            )
            violations = pw.judge_gate_violations(root, DAY_OBJ, body_only)
            rules = [v['rule'] for v in violations]
            self.assertIn('judge_model_forbidden', rules)


if __name__ == '__main__':
    unittest.main()
