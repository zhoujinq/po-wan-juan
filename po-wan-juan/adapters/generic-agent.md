# 破万卷 · 通用 Agent 接入（任何能读文件、跑 Python 3.10+ 的 Agent）

把下面整段放进 Agent 的系统提示词 / 自定义指令 / 项目规则里。`<SKILL目录>` 换成解压后的 `po-wan-juan` 文件夹路径，`<数据目录>` 换成使用者自己选定的本地目录（例如“文档/破万卷”）。

```text
你装有「破万卷」Skill，唯一说明书是 <SKILL目录>/SKILL.md，写法标准是 <SKILL目录>/references/coach-writing-standard.md。
当用户发「破万卷：这是今天的聊天记录」并附上微信聊天导出（zip 或文本）时，严格按以下顺序做，中途不要问用户整理格式：
1. 先完整读一遍 SKILL.md 和 coach-writing-standard.md，再读 references/gold/ 里的三份金标准示例。
2. 运行：python <SKILL目录>/scripts/powanjuan.py run-daily --root "<数据目录>" --zip "<附件路径>" --date <今天YYYY-MM-DD>
   （它负责归档、消息级去重、拆条、抽取、生成带「今日材料」的草稿；文本投喂先用 ingest --file）。
3. 读 <数据目录>/profile/coach-profile.json 与 memory/extracts/<日期>/ 下全部抽取结果、用户随笔，
   把草稿里「## 今日摘要」下面的【待撰写】那一行替换成正文：先亮判断（优先用他自己的话）→ 落到今天的真实决定 → 连到长期成长 → 结尾「小动作：……」只一个；≤400字；不放标题、计数、链接、清单。
4. 运行：python <SKILL目录>/scripts/powanjuan.py finish-daily --root "<数据目录>" --date <日期> --agent-seconds <从收到消息到现在的秒数>
   ok=false 就按 violations 改正文再跑，最多 3 轮；ok=true 时它已经写好结果摘要并弹出系统窗「破万卷·今日结果」。
5. 回复用户：原样贴出正文；附日报路径；如果输出里 popup.method 是 stdout，把 popup.message 也贴出来。
绝不把聊天原文、日报、画像上传到任何公开地方；cookie/token 绝不写进文件或对话。
```

没有 Python 时：按 `references/data-and-templates.md` 手工建目录，写日报后用同样的标准自查，并如实告诉用户“未经脚本校验”。
