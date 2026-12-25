# 破万卷 · 可安装 Skill（v2.1.2）

**定位一句话：个人认知教练，不是新闻摘要。** 把每天的微信聊天导出 zip 交给 Agent：先去重（批内＋跨天），再按载体分给 5–10 个并行子 Agent 做轻量抽取（正文/字幕/OCR），再由几个豆包工作 CLI 并行逐篇读全文写笔记，最后写成三层日报——**今日摘要**（≤400 字结论）、**今日收获**（最好的 8–15 条，每条对你有什么用＋来源）、**分类档案**（六类尽量全，读过不留的写理由），并过覆盖率、反例回归和独立评审几道门，一天约 100 条在 30–60 分钟内完成。完整抽取与知识进 Agent 记忆，原始投喂与证据落盘本地档案。每周另给约 1000 字周总结（这一周认知上的变化），并推荐一篇值得你亲自读的文章。面向你的输出只有日报和周总结。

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

之后每天 22:00 只弹一次窗，点确定后把完整「今日执行卡」复制到剪贴板（里面写清要读哪份 Skill、今天的 zip、数据目录、步骤和成果落点）。你只需把执行卡连同当天 zip 交给任意 Agent（没有新内容可略过）；人的触发口令仍可以是「破万卷：这是今天的聊天记录」。不必记住长交接词。

对话里只交付 400 字内日摘正文和文件位置。

停止说「**停止每天破万卷**」；数据不删除，卸载提醒另行确认。

## 隐私边界

真实聊天、日摘、档案、记忆只放在你确认的本地数据目录（仓库之外）。公开仓库与预览页只用虚构示例。**用户画像仅本地**：`profile/coach-profile.json` 只放本地数据目录（`init` 建空白模板、已存在绝不覆盖），绝不进公开仓库；撰写日报/周报前先读它，缺失或空白按通用定位写并提示补全；`coach-profile` 子命令只报告路径与填写状态，不打印内容。Agent 不假装读过：无法访问、无字幕、无画面都会如实标注。

## v2.1.0 新增

- **自动空日占位**：某自然日无有效聊天记录时，流水线/ensure-empty-day 自动生成 daily/<YYYY-MM-DD>.md（严格一日一档），正文写明「当天没有聊天记录，不做破万卷分析」；validate-daily / finish-daily 将其视为已完成空日交付。
- **22 点执行卡同步**：弹窗标题与内容升至 v2.1.0，补齐 carrier: "贴图" 说明与空日占位规则。

## v2.0.1 新增

- **模块化解耦**：新增 `v2_candidates.py`、`v2_attribution.py`、`v2_judge.py` 三个标准库子模块，保持全部既有 CLI 向后兼容。
- **候选稿全链路与显式 `promote-daily`**：`validate-daily` / `judge-*` / `finish-daily` 全支持 `--file`；`--strict` 改为 fail-closed（绝不静默跳过看图/覆盖率/笔记/归因四道门）；评审按 `(date, body_sha)` 独立落盘；通过后用 `promote-daily` 原子升级为正式版，原正式版自动备份进 `daily/archive/`。
- **笔记层归属前移**：阶段一笔记显式拆分 `own_words` / `quoted_text` / `speaker_attribution`，从源头拦截破折号后引用被误写成用户经历。
- **范式去机械化与防翻案评审**：摘要 350 字下限与「你」次数降为软提示 `advisories`；修复分号 `；` 误切句；评审回传上一轮通过句防跨轮翻案，事实/归属错不设轮次上限、纯措辞类限 3 轮；明确 95% 生活/个人成长行动句边界。

## v1.5.2 新增

- 执行卡不再带 zip 路径：你先把 zip 的完整路径单独发给 Agent，再粘贴执行卡；卡上写明「路径从上一条消息里取」。`print-daily-prompt` 与 Windows 提醒不再往卡里填 zip。
- 视频两种模式：默认不解析视频，视频条目标「视频未解析（默认模式）」，不算未读、不挡 finish-daily；你说「解析视频」时 Agent 用 `run-daily --video`，走 CC → AI 字幕 → yt-dlp 音频＋本机 SenseVoice 转写＋ffmpeg 抽帧。
- 22:00 提醒弹窗单实例：新弹窗启动时关掉上一个还开着的破万卷提醒弹窗（按 runtime\reminder-popup.pid，只结束那一个 PID）。

## v1.5.1 新增

- 不再要求你改转发习惯：直接在微信里「分享给自己」就对。所有让你换一种方式重新发的提示都已删除。
- 微信只认微信客户端的公众号分享链接（纯图帖尤其如此），脚本会**只读**电脑微信内置浏览器的本机缓存补读：你在电脑微信里点开过的文章和图片，重跑就能进日报。不改微信文件、不读聊天数据库、不解密、不联网。
- 视频：ffmpeg 抽帧＋本机 SenseVoice-Small 转写声音；B 站没有字幕时 yt-dlp 下音频再转写；其他公开视频链接（YouTube/抖音等）下载后抽帧＋转写。全部在你电脑上跑，`doctor` 显示工具是否就绪。

## v1.5.0 新增

- 每日执行卡只剩 9 行：日期、zip、数据目录、「先读 SKILL.md 的每日流程」和要交付什么；做法与关卡都在 `SKILL.md`，新对话里粘贴也能按同一格式和质量交付。
- 每种微信消息都有去向：合并转发聊天记录收成一条；只有标题没有网址的链接、小程序、视频号、语音、微信搜一搜页、需登录页标「需人工」不算未读；PDF/EPUB/Word/文本附件自动抽文字；视频文件抽帧看图。
- 只认自己发给自己的导出，和别人的聊天不会被自动选中，也会被拒收。

## v1.4.0 新增

- 图片由 `run-daily` 自动下载（公众号正文图、图片消息、纯图帖、聊天贴图），`pending-views` 列清单、`record-view` 记看图描述；有图没看，`finish-daily` 判 `image_unviewed` 不通过。
- 「今日材料」由脚本按抽取状态生成：`需人工（验证墙/App内页/视频号）`、`重复`、`内容已删除` 不算未读，单列并附链接；微信验证墙只识别、不绕过。
- 微信「文字页」正文解析；网页并行抓取应对一天几十上百篇；`run-daily --force` 可重抽旧日期。

## v1.3.0 新增

- 每日提示词改为由 `references/daily-run-prompt.md` 生成的完整执行卡；`print-daily-prompt` 与 22:00 弹窗/剪贴板输出同一份（尽量自动填入 Skill 目录、数据目录、日期和当天 WeChatBridge zip）。用户只需附上 zip 或点确定复制执行卡。
- 多模态规则写进 Skill：图片要看图理解画面，不只做 OCR；无字幕视频用本机 SenseVoice-Small 转写；没读到的条目如实写入「今日材料」。
- `finish-daily --give-up`：修改 3 轮仍不通过时弹失败系统窗，告知卡在哪条规则。

## v1.1.0 新增

- 跨 Agent 统一交付：`adapters/`（Grok Bot / 豆包工作 / Workbuddy / 通用），同一份 `SKILL.md` 与同一个校验器。
- 写法标准 `references/coach-writing-standard.md`，虚构金标准 `references/gold/` 与反例 `references/counter/`。
- `validate-daily --strict` 硬性验收；`finish-daily` 验收通过后写结果摘要并弹一次系统窗（Windows/macOS/Linux/stdout）。

## v1.0.0 新增

- `run-daily`：每日流水线一键执行（幂等、跨天去重、单条失败隔离、中断可续、时间预算、可读日志）。
- `doctor` / `status`：自检 Python、yt-dlp、浏览器锁库/加密与 B站登录态，显示上次运行与失败/待办清单。
- `bili_cc.py`：B站 UP主 CC 字幕优先，AI 字幕/本地转写降级，无字幕如实标注；登录态经 CDP 只在内存读取，cookie 绝不落盘。**默认方案B：连主 Edge 调试端口 9222**；端口未开且无已登录专用档时该条标「需B站登录/需开启Edge调试端口」，降级链继续、待办可见。
- `edge-debug-helper.ps1`（+`.cmd`）：主 Edge 调试端口一键助手。一次性四步：运行助手 → 确认重启 Edge（Y/N，只正常关窗）→ 在 Edge 里确认 B站已登录 → `python scripts/bili_cc.py check` 看到 login=true。可选 `-CreateShortcut` 建桌面「Edge（破万卷调试）」快捷方式；`-CheckOnly` 只探测（含启动增强只读诊断）、`-WhatIf` 干跑、`-NoPause` 跳过退出按键。Edge 136+ 默认档会静默忽略调试开关，助手用 junction（指向同一真实档案，零复制）绕过。**第4轮加固**：junction 先于关闭流程创建；残留进程列出后再问一次 Y/N，Y 才仅结束「无窗口且映像=本机 Edge」的后台进程（有窗口的绝不强杀、非 Edge 进程尤其豆包绝不触碰、不用 taskkill/不结束进程树）；结束后立刻带参重启、端口轮询 20s 并给出失败归因（残留进程/被合并进已有实例/档案被占用/未知）；全程写日志 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`（不记 cookie/令牌/标题）、交互退出前停住等按键；只读诊断「启动增强/后台运行」并提示去 `edge://settings/system` 关闭，绝不自动改注册表/设置/策略。
- 方案A兜底（可选）：`python scripts/bili_cc.py login --profile-dir "<数据目录>/runtime/bili-edge-profile"` 一次性登录专用档；仅当该档已存在且已登录时，主端口连不上才自动兜底。
- 旧数据目录升级：`python scripts/powanjuan.py migrate-config --root "<数据目录>"`（不覆盖已有值/文件；`bili.connect_port` 未设置时补默认 9222；第3轮起补 `archive_dir`；第6轮起补本地画像空白模板 `profile/coach-profile.json`）。
- **聊天落盘存档（第3轮）**：`ingest-zip --zip` 直接粘贴 zip 路径即可（带/不带引号、含中文空格都行）。脚本先把聊天落盘存档到**仓库外**的存档目录（`config.archive_dir` 可改；未设置时读每用户默认文件 `%LOCALAPPDATA%\PoWanJuan\archive-dir.txt`），再只以**新消息**拆条。存档里：原始 zip 留底、聊天记录按实际消息时间范围智能重命名《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》.txt（同范围不同内容加 -2/-3；解析不出时间保留原名并标注）、附件按内容哈希去重；`_存档索引.md` 看文件表、合并覆盖区间、间隙与重叠、最近入档记录。重叠导出消息级去重：同内容不同时间不算重复，全重复标 `all duplicate`。批量补录旧导出：`archive-backfill --source "<来源目录>" --report "<报告.md>"`（源只读只复制，重跑零新增）；`archive-index` 重建索引。聊天原文绝不进仓库/证据/报告。
- **VCaption/SRT 导出字幕（第3轮，零登录）**：B站视频没有登录态时，可把浏览器扩展导出的字幕文件直接贴给 `python scripts/bili_cc.py fetch --url <BV号或链接> --out "<输出目录>" --user-export "<导出.md或.srt>"`——显式贴时最优先、不取 cookie、离线可用；加 `--user-export-fallback` 则排在 CC/AI 之后作兜底，也可在 `config.json` 的 `bili.user_exports` 按 BV 号映射。格式不识别会明确报错。
- **v1.6 三层日报**（取代第5轮单段正文与第6轮「个人认知教练」写法）：`# 破万卷日报 <日期>` → `## 今日摘要`（≤400 字结论）→ `## 今日收获`（8–15 条，≤1000 字）→ `## 分类档案`（六类＋读过但不留）→ `---` → 脚本生成的「今日材料」。`validate-daily --strict` 查结构、禁用写法、反例回归、覆盖率与笔记；`finish-daily` 另要求独立评审通过。详见 `references/coach-writing-standard.md`。
- **无人值守草稿＝占位（第6轮）**：`run-daily` 自动草稿正文是一行【待撰写】占位（validator 判不合格，输出 `draft_is_placeholder: true` 与 `writing_brief` 规则要点＋画像路径），材料在「今日材料」；Agent 先读 `profile/coach-profile.json` 撰写定稿并通过校验后才交付。`daily-summary` 增 `body_status`（placeholder/final），占位时结果弹窗加一行「正文待 Agent 撰写」。周报同定位：约 1000 字写这一周认知上的变化＋一篇亲读推荐（为什么对你此刻重要），`week` 输出附 `writing_brief`。
- **用户画像只放本地（第6轮）**：`init` 在数据目录建空白模板 `profile/coach-profile.json`（字段：schema_version/role_context/focus_areas/priorities/tone/avoid/notes），`migrate-config` 对旧目录补建，已存在绝不覆盖；撰写日报/周报前先读它，缺失或空白按通用定位写并提示补全。`python scripts/powanjuan.py coach-profile --root "<数据目录>"` 只报告路径与填写状态，不打印内容；该文件绝不进公开仓库（`.gitignore` 已加规则），仓库只放虚构示例 `examples/coach-profile-虚构示例.json`。
- **结果摘要与弹窗（第5轮）**：`python scripts/powanjuan.py daily-summary --root "<数据目录>" --date YYYY-MM-DD [--agent-seconds N]` 写 `state/summary-<date>.json`（脚本/端到端耗时、本次新消息时间范围[全重复为 null]、新增/重复计数、文章/图文/视频/随笔/贴图计数、日报与存档路径；遗留条目计入 excluded_stale 不进计数）。`scripts/show-result.ps1 -SummaryPath "<summary.json>"` 弹「破万卷·今日结果」三选项窗（查看今日日报／打开所在文件夹并复制路径／今天先不看；不自动关闭）；`-PrintMessage` 只打印不弹窗、`-NoOpen` 时「查看今日日报」不打开文件。`run-daily --notify` 结束后自动完成（默认关闭）。
- **22:00 提醒措辞（第5轮）**：主文案新增「也可以直接把 zip 的路径贴给 Agent」；B站降级提示改为四步写法——先在 `edge://settings/system` 关掉「启动增强」和「关闭 Edge 后继续运行后台扩展和应用」，再双击 `scripts\edge-debug-helper.cmd` 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常。
- **22:00 只弹一次＋提示词补足信息（第7轮 t56u）**：22:00 只保留第一个弹窗（不再弹出「投喂提示词已复制」）。v1.3.0 起弹窗与剪贴板改为完整执行卡，不再是两行短句。

详细流程见 `SKILL.md` 与 `references/daily-loop.md`；B站登录与排障见仓库 `README.md`。