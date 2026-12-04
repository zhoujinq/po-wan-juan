# 破万卷 · 跨 Agent 接入层

所有接入层都只是**一层薄薄的说明**，指向同一份 `SKILL.md`、同一份写法标准 `references/coach-writing-standard.md`、同一个校验器 `scripts/powanjuan.py validate-daily --strict` 和同一个收尾命令 `finish-daily`。换哪个 Agent，输入、格式、质量、弹窗都一样。

每日给 Agent 的提示词不要手写第二份与 Skill 脱节的长文：由 `references/daily-run-prompt.md` 生成完整「今日执行卡」。运行 `python scripts/powanjuan.py print-daily-prompt --root "<数据目录>"`，或在 22:00 弹窗点确定复制。

| 文件 | 用在哪 |
|---|---|
| `grok-bot.md` | Grok Bot（有 Skill 机制，安装 skill 文件夹即可） |
| `doubao-work.md` | 豆包工作 CLI（把当日执行卡贴进去） |
| `workbuddy.md` | Workbuddy（作为系统提示词/自定义指令） |
| `generic-agent.md` | 任何能读文件、跑 Python 的 Agent（Claude Code、Codex、Cursor、自建 Agent 等） |

用户每天在任何一个 Agent 里做的事都一样：附上当天的微信聊天导出 zip（或把完整执行卡贴进新对话）。人的触发口令仍可以是「破万卷：这是今天的聊天记录」。
