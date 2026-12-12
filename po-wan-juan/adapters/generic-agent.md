# 破万卷 · 通用 Agent 接入（任何能读文件、跑 Python 3.10+ 的 Agent）

不要在系统提示词里维护一份与 Skill 脱节的长交接词。把 Skill 装好、记住数据目录后，每天把完整「今日执行卡」贴给 Agent（22:00 弹窗点确定即复制，或运行下面命令生成）：

```text
python <SKILL目录>/scripts/powanjuan.py print-daily-prompt --root "<数据目录>" --date <今天YYYY-MM-DD> --zip "<附件路径>"
```

执行卡已经写清：先完整读 `SKILL.md`、`references/coach-writing-standard.md` 和 `references/gold/`；跑 `run-daily`；跑 `notes-run` 拿到逐篇笔记；按标准写三层日报（今日摘要／今日收获／分类档案）；`judge-run` 让另一个模型独立评审；用 `finish-daily` 验收并弹窗（最多 3 轮，仍不过加 `--give-up`）；成果落到数据目录的 `daily/`、`memory/extracts/`、`archive/`、`notes/`。

人的触发口令仍可以是「破万卷：这是今天的聊天记录」。若用户只发了这句并附上 zip，也按同一份 Skill 走完，不要问用户整理格式。

没有 Python 时：按 `references/data-and-templates.md` 手工建目录，写日报后用同样的标准自查，并如实告诉用户“未经脚本校验”。
