# 破万卷 · Grok Bot 接入

1. 把发布页的 `po-wan-juan-skill-v1.5.2.zip` 发给 Grok Bot，说「把这个装成我的破万卷 skill，数据目录用 <你的本地目录>」。Grok Bot 会把 `po-wan-juan/` 存成技能，并记住数据目录。
2. 每天：把 22:00 弹窗复制的完整执行卡贴给它，或发「破万卷：这是今天的聊天记录」＋当天微信聊天导出 zip。也可用 `print-daily-prompt --root "<数据目录>"` 生成执行卡。
3. Grok Bot 按 `SKILL.md` 的「每日 zip 投喂」走：`run-daily` → 读画像与抽取（图片要看图，不只做 OCR；无字幕视频用本机 SenseVoice-Small 转写）→ 写正文 → `finish-daily`（`validate-daily --strict` 不过就改，最多 3 轮；仍不过加 `--give-up` 弹失败窗）→ 弹结果窗 → 在对话里原样贴正文。

运行位置：
- 数据目录在你自己的 Windows/macOS 电脑上时，Grok Bot 在那台电脑上执行脚本，`finish-daily` 用系统原生弹窗（Windows 是 `show-result.ps1`，macOS 是 `osascript`）。
- 在 Grok Bot 自己的云端机器上跑时没有桌面，`finish-daily` 自动退回 `stdout`：把 `popup.message` 作为一条消息发给你，效果等同提醒。

系统提示词不必另写一份长交接词；每日输入以执行卡为准，细节以 `SKILL.md` 为准。
