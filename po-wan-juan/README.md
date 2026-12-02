# 破万卷 · 可安装 Skill（v1.0.0）

把每天的微信聊天导出 zip 交给 Agent：先去重（批内＋跨天），再按载体分给 5–10 个并行子 Agent 做轻量抽取（正文/字幕/OCR），最后合并一步写出不超过 400 字的日摘，一天约 100 条在 30–60 分钟内完成。完整抽取与知识进 Agent 记忆，原始投喂与证据落盘本地档案。每周另给约 1000 字周总结，并推荐一篇值得你亲自读的文章。面向你的输出只有日摘和周总结。

## 安装（三步）

1. **下载**：获取完整的 `po-wan-juan/` 文件夹（或打包好的 Skill zip 并解压）。
2. **放入 Agent**：把整个文件夹放到所用 Agent 的用户技能目录，保持 `SKILL.md`、`references/`、`scripts/` 的相对结构不变。不同产品的技能目录不同，请按所用产品的说明放置；放好后新开会话或让 Agent 重新加载技能。
3. **确认安装**：对 Agent 说「安装破万卷，技能文件夹在 <路径>」。Agent 应能读到本文件与 `SKILL.md`，并复述产品主路径。

本地脚本只依赖 Python 标准库；没有 Python 时 Agent 可按 `references/data-and-templates.md` 手工建目录。

## 启动（一句明确的话，选择加入）

> **启动每天破万卷**

装上不会自动跑。说出这句话后，Agent 会：

1. 请你**选定一个本地存放目录**（建议在技能目录之外，例如你文档下新建的「破万卷」文件夹，或任意你选定的目录）；选定后 Agent 记住它，不写死任何默认路径。再确认时区与提醒时间（默认每天 22:00）。
2. 运行 `init` 初始化数据目录，运行 `start-daily` 记录选择加入。
3. 提醒安装须你**另行确认**：用宿主定时能力，或 Windows 脚本 `scripts/windows-reminder.ps1`。

之后每天 22:00 提醒你把当天的微信聊天导出 zip 交给 Agent。你每天只需说一行话并附上 zip：

> **破万卷：这是今天的聊天记录**

对话里只交付 400 字内日摘正文和文件位置。

停止说「**停止每天破万卷**」；数据不删除，卸载提醒另行确认。

## 隐私边界

真实聊天、日摘、档案、记忆只放在你确认的本地数据目录（仓库之外）。公开仓库与预览页只用虚构示例。Agent 不假装读过：无法访问、无字幕、无画面都会如实标注。

## v1.0.0 新增

- `run-daily`：每日流水线一键执行（幂等、跨天去重、单条失败隔离、中断可续、时间预算、可读日志）。
- `doctor` / `status`：自检 Python、yt-dlp、浏览器锁库/加密与 B站登录态，显示上次运行与失败/待办清单。
- `bili_cc.py`：B站 UP主 CC 字幕优先，AI 字幕/本地转写降级，无字幕如实标注；登录态经 CDP 只在内存读取，cookie 绝不落盘。**默认方案B：连主 Edge 调试端口 9222**；端口未开且无已登录专用档时该条标「需B站登录/需开启Edge调试端口」，降级链继续、待办可见。
- `edge-debug-helper.ps1`（+`.cmd`）：主 Edge 调试端口一键助手。一次性四步：运行助手 → 确认重启 Edge（Y/N，只正常关窗、绝不强杀）→ 在 Edge 里确认 B站已登录 → `python scripts/bili_cc.py check` 看到 login=true。可选 `-CreateShortcut` 建桌面「Edge（破万卷调试）」快捷方式；`-CheckOnly` 只探测、`-WhatIf` 干跑。Edge 136+ 默认档会静默忽略调试开关，助手用 junction（指向同一真实档案，零复制）绕过。
- 方案A兜底（可选）：`python scripts/bili_cc.py login --profile-dir "<数据目录>/runtime/bili-edge-profile"` 一次性登录专用档；仅当该档已存在且已登录时，主端口连不上才自动兜底。
- 旧数据目录升级：`python scripts/powanjuan.py migrate-config --root "<数据目录>"`（不覆盖已有值；`bili.connect_port` 未设置时补默认 9222）。

详细流程见 `SKILL.md` 与 `references/daily-loop.md`；B站登录与排障见仓库 `README.md`。