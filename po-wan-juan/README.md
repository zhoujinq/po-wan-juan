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
- `edge-debug-helper.ps1`（+`.cmd`）：主 Edge 调试端口一键助手。一次性四步：运行助手 → 确认重启 Edge（Y/N，只正常关窗）→ 在 Edge 里确认 B站已登录 → `python scripts/bili_cc.py check` 看到 login=true。可选 `-CreateShortcut` 建桌面「Edge（破万卷调试）」快捷方式；`-CheckOnly` 只探测（含启动增强只读诊断）、`-WhatIf` 干跑、`-NoPause` 跳过退出按键。Edge 136+ 默认档会静默忽略调试开关，助手用 junction（指向同一真实档案，零复制）绕过。**第4轮加固**：junction 先于关闭流程创建；残留进程列出后再问一次 Y/N，Y 才仅结束「无窗口且映像=本机 Edge」的后台进程（有窗口的绝不强杀、非 Edge 进程尤其豆包绝不触碰、不用 taskkill/不结束进程树）；结束后立刻带参重启、端口轮询 20s 并给出失败归因（残留进程/被合并进已有实例/档案被占用/未知）；全程写日志 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`（不记 cookie/令牌/标题）、交互退出前停住等按键；只读诊断「启动增强/后台运行」并提示去 `edge://settings/system` 关闭，绝不自动改注册表/设置/策略。
- 方案A兜底（可选）：`python scripts/bili_cc.py login --profile-dir "<数据目录>/runtime/bili-edge-profile"` 一次性登录专用档；仅当该档已存在且已登录时，主端口连不上才自动兜底。
- 旧数据目录升级：`python scripts/powanjuan.py migrate-config --root "<数据目录>"`（不覆盖已有值；`bili.connect_port` 未设置时补默认 9222；第3轮起补 `archive_dir`）。
- **聊天落盘存档（第3轮）**：`ingest-zip --zip` 直接粘贴 zip 路径即可（带/不带引号、含中文空格都行）。脚本先把聊天落盘存档到**仓库外**的存档目录（`config.archive_dir` 可改；未设置时读每用户默认文件 `%LOCALAPPDATA%\PoWanJuan\archive-dir.txt`），再只以**新消息**拆条。存档里：原始 zip 留底、聊天记录按实际消息时间范围智能重命名《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》.txt（同范围不同内容加 -2/-3；解析不出时间保留原名并标注）、附件按内容哈希去重；`_存档索引.md` 看文件表、合并覆盖区间、间隙与重叠、最近入档记录。重叠导出消息级去重：同内容不同时间不算重复，全重复标 `all duplicate`。批量补录旧导出：`archive-backfill --source "<来源目录>" --report "<报告.md>"`（源只读只复制，重跑零新增）；`archive-index` 重建索引。聊天原文绝不进仓库/证据/报告。
- **VCaption/SRT 导出字幕（第3轮，零登录）**：B站视频没有登录态时，可把浏览器扩展导出的字幕文件直接贴给 `python scripts/bili_cc.py fetch --url <BV号或链接> --out "<输出目录>" --user-export "<导出.md或.srt>"`——显式贴时最优先、不取 cookie、离线可用；加 `--user-export-fallback` 则排在 CC/AI 之后作兜底，也可在 `config.json` 的 `bili.user_exports` 按 BV 号映射。格式不识别会明确报错。
- **日报新格式（第5轮）**：`daily/YYYY-MM-DD.md`＝`# 破万卷日报 <日期>` → `## 今日摘要`＋正文（≤400字放最前，先给「建议读/看什么、为什么」）→ `---` → `## 以下为非正文信息（统计 / 降级 / 来源 / 路径）`。`validate-daily` 只数「今日摘要与第一条 --- 之间」的正文（>400 报错、空白报错），旧格式兼容；run-daily 自动草稿同此结构。
- **结果摘要与弹窗（第5轮）**：`python scripts/powanjuan.py daily-summary --root "<数据目录>" --date YYYY-MM-DD [--agent-seconds N]` 写 `state/summary-<date>.json`（脚本/端到端耗时、本次新消息时间范围[全重复为 null]、新增/重复计数、文章/图文/视频/随笔/贴图计数、日报与存档路径；遗留条目计入 excluded_stale 不进计数）。`scripts/show-result.ps1 -SummaryPath "<summary.json>"` 弹「破万卷·今日结果」窗，点确定用默认程序打开完整日报、取消不打开；`-PrintMessage` 只打印不弹窗、`-NoOpen` 确定后不打开。`run-daily --notify` 结束后自动完成这两步（默认关闭）。
- **22:00 提醒措辞（第5轮）**：主文案新增「也可以直接把 zip 的路径贴给 Agent」；B站降级提示改为四步写法——先在 `edge://settings/system` 关掉「启动增强」和「关闭 Edge 后继续运行后台扩展和应用」，再双击 `scripts\edge-debug-helper.cmd` 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常。

详细流程见 `SKILL.md` 与 `references/daily-loop.md`；B站登录与排障见仓库 `README.md`。