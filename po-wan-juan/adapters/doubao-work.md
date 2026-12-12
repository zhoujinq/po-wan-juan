# 破万卷 · 豆包工作 CLI 接入（交接提示词）

豆包工作 CLI 每次都是一个新会话。**不要手写第二份与 Skill 脱节的长交接词。** 每天把 22:00 弹窗复制的完整「今日执行卡」整段贴进新对话即可；也可运行下面命令生成（把路径和日期换成实际值）：

```text
python "<SKILL目录>\scripts\powanjuan.py" print-daily-prompt --root "<数据目录>" --date <日期> --zip "<zip路径>"
```

执行卡会写明：先完整读 `<SKILL目录>\SKILL.md`、`<SKILL目录>\references\coach-writing-standard.md` 和 `references/gold/`；今天的 zip 与数据根目录；步骤是 `run-daily` 去重抽取 → `notes-run` 并行派豆包工作 CLI 逐篇读全文写笔记 → 按写法标准写三层日报（今日摘要／今日收获／分类档案）→ `validate-daily --strict` → `judge-run`（与撰写不同的模型独立评审）→ `finish-daily`（最多 3 轮；仍不过加 `--give-up` 弹窗）→ 成果落到 `daily/`、`memory/extracts/`、`memory/notes/`、`archive/`、`notes/`。

人的触发口令仍可以是「破万卷：这是今天的聊天记录」。没有新内容可略过。

说明：
- 弹窗由 `finish-daily` 在 Windows 上后台拉起 `show-result.ps1`，不会卡住 CLI。
- 质量门槛和 Grok Bot、Workbuddy 是同一个 `validate-daily --strict`，所以三家写出来的格式一样。
- 多模态规则已写在 Skill 里（看图不只做 OCR；无字幕视频用本机 SenseVoice-Small 转写；没读到的条目如实写进「今日材料」），不必每次手工补充。
