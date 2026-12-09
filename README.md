# 破万卷 · po-wan-juan

**定位一句话：个人认知教练，不是新闻摘要。** 一个可安装的个人阅读分身 Skill：每天把你投喂的微信聊天导出 zip 消化掉——**先去重（批内＋跨天）→ 按载体分给 5–10 个并行子 Agent 做轻量抽取（正文/字幕/OCR）→ 合并一步按「个人认知教练」写法写出不超过 400 字的日摘（判断与长进，不是标题清单）**，一天约 100 条在 30–60 分钟内完成。完整抽取与消化知识进 Agent 记忆，原始投喂与证据落盘本地档案。每周另给约 1000 字周总结（这一周认知上的变化），并推荐一篇值得你亲自读的文章。面向你的输出只有日摘和周总结。

**公开演示 v1.5.0**：https://zhoujinq.github.io/po-wan-juan/  
**Skill 目录**：[`po-wan-juan/`](po-wan-juan/) · **安装与启动**：[`docs/安装与启动.md`](docs/安装与启动.md)

> 公开网站只是介绍与虚构演示，不处理真实记录。你的聊天、档案、评测集和知识库只保存在仓库之外的本地数据目录，不应上传到这个仓库。预览页为 v1.3.0 的每日循环形态（完整执行卡、≤400 字日摘、每周亲读、健壮流水线与自检）。

> **v1.4.0**：图片自动下载＋看图硬门槛（`pending-views` / `record-view`）；验证墙、App 内页、重复单列不算未读；网页并行抓取。详见 [CHANGELOG](CHANGELOG.md)。

## v1.5.0 跨 Agent 快速上手（Grok Bot / 豆包工作 / Workbuddy / 任何 Agent）

不管在哪个 Agent 里用，**你每天做的事都一样**：附上当天的微信聊天导出 zip，或把 22:00 弹窗复制的完整「今日执行卡」贴进新对话。不必记住长交接词。人的触发口令仍可以是「破万卷：这是今天的聊天记录」。Agent 会写日报、按同一个标准硬性验收、存档并做消息级去重，最后弹一次系统窗「破万卷·今日结果」。格式和质量不因 Agent 不同而变。

| Agent | 怎么接 |
|---|---|
| **Grok Bot** | 把发布页的 `po-wan-juan-skill-v1.5.0.zip` 发给它，说“装成我的破万卷 skill，数据目录用 <你的目录>”。详见 [`adapters/grok-bot.md`](po-wan-juan/adapters/grok-bot.md) |
| **豆包工作 CLI** | 每天把 22:00 弹窗复制的完整执行卡贴进去（或运行 `print-daily-prompt` 生成）。详见 [`adapters/doubao-work.md`](po-wan-juan/adapters/doubao-work.md) |
| **Workbuddy** | 把 [`adapters/generic-agent.md`](po-wan-juan/adapters/generic-agent.md) 的提示词放进自定义指令，见 [`adapters/workbuddy.md`](po-wan-juan/adapters/workbuddy.md) |
| **其他 Agent** | 同上，用 `generic-agent.md`（需要能读文件、跑 Python 3.10+） |

生成给 Agent 的完整执行卡（推荐每天用这一份，而不是手写交接词）：

```bash
python po-wan-juan/scripts/powanjuan.py print-daily-prompt --root "<数据目录>" --date YYYY-MM-DD --zip "<今天的zip>"
```

所有 Agent 都走同一条命令链：


```bash
python po-wan-juan/scripts/powanjuan.py run-daily    --root "<数据目录>" --zip "<今天的zip>" --date YYYY-MM-DD
python po-wan-juan/scripts/powanjuan.py pending-views --root "<数据目录>" --date YYYY-MM-DD   # v1.4.0：列出待看图片
# Agent 逐张看图并 record-view 记描述；再读画像与抽取，替换「## 今日摘要」下的【待撰写】为正文
python po-wan-juan/scripts/powanjuan.py finish-daily --root "<数据目录>" --date YYYY-MM-DD --agent-seconds <秒>
```

`finish-daily` 先跑 `validate-daily --strict`，不过就返回 `violations` 让 Agent 改写（最多 3 轮，默认不弹窗）；3 轮仍不过时加 `--give-up` 弹失败窗告知卡在哪条规则。写法标准见 [`references/coach-writing-standard.md`](po-wan-juan/references/coach-writing-standard.md)；三份虚构金标准在 [`references/gold/`](po-wan-juan/references/gold/)，四份必须判不合格的反例在 [`references/counter/`](po-wan-juan/references/counter/)。

## 它做什么

- **选择加入**：装上不会自动跑。你明确说「启动每天破万卷」才进入每日循环；说「停止每天破万卷」即退出，数据不删除。
- **每天 22:00 提醒投喂**：每晚只弹一次窗，点确定后把完整「今日执行卡」复制到剪贴板（已尽量填入 Skill 目录、数据目录、日期和当天 zip）。你只需附上 zip，不必记住长交接词（提醒须你确认后安装）。
- **硬性去重**：同一链接、同一段文字、同一附件只算一条；跨天重复同样跳过，去重清单可核验。
- **固定流水线**：先去重 → 按载体分给 5–10 个并行子 Agent → 每条只做轻量抽取（公众号纯文/图文/纯图与贴图识图 OCR/视觉；视频号、Bilibili CC 字幕或等价途径、其他视频拉字幕看关键帧）→ 合并一步写日摘。一天约 100 条硬指标 30–60 分钟，不串行精修、交卷后不空转。
- **中间产出只有四类**：原始投喂归档（每天 zip 的当天专用本地文件夹，永不进公开仓库）、逐条机器可读抽取（`memory/extracts/`）、每日 400 字日摘、每周 1000 字周总结。人类可见层只有日摘与周总结；抽取与证据进 `memory/`、`inbox/`、`archive/`、`notes/`，供你查阅，不主动推送。
- **不假装读过**：无法访问、没有字幕、没有画面都如实标注；没有值得打断你的内容就直说没有。
- **存放目录由你选定**：安装后在对话里指定一次本地存放目录，Agent 记住即可；可给建议，但由你选定后再用，不写死任何本机默认路径。
- **v1.0.0 健壮流水线**：`run-daily` 一键跑完归档→去重→逐条抽取→日摘草稿→校验；幂等重跑、跨天去重、单条失败隔离（失败清单可见）、中断可续、单条超时与总预算、每次运行一份可读日志。
- **v1.0.0 B站 CC 字幕**：优先 UP主上传的 CC，其次登录态 AI 字幕，再本地转写（若可用），都没有就标「无字幕」，每条写明用了哪一级。登录态默认经主 Edge 调试端口（9222）以 CDP 只在内存读取，cookie 绝不落盘、不入日志、不入仓库；端口未开且无已登录专用档时该条标「需B站登录/需开启Edge调试端口」，降级链继续、待办清单可见，绝不静默。
- **v1.0.0 自检**：`doctor` 检查 Python、yt-dlp、浏览器锁库/加密与 B站登录态，并显示上次运行与失败清单。
- **v1.0.0 聊天落盘存档（第3轮）**：zip 路径直接粘贴给 `ingest-zip`（带/不带引号、含中文空格都行）；先落盘存档到仓库外（原始 zip 留底、聊天记录按实际消息时间范围智能重命名、附件按内容哈希去重、`_存档索引.md` 看合并覆盖/gap/overlap），再只以新消息拆条。重叠导出消息级去重：同内容不同时间不算重复；`archive-backfill` 批量补录旧导出幂等零新增；源目录只读只复制。聊天原文绝不进仓库/证据/报告。
- **v1.0.0 VCaption/SRT 导出字幕（第3轮，零登录）**：没有 B站登录态时，把浏览器扩展导出的 `.md`/`.srt` 字幕贴给 `bili_cc.py fetch --user-export` 即可离线取字幕（显式贴最优先、不取 cookie）；`--user-export-fallback` 或 `config.bili.user_exports` 按 BV 映射作 CC/AI 之后、ASR 之前的兜底。
- **v1.0.0 日报新格式＋结果摘要＋结果弹窗（第5轮）**：日报＝`# 破万卷日报 <日期>` → `## 今日摘要`＋正文（≤400字放最前）→ `---` → 非正文信息；`validate-daily` 只数正文，旧格式兼容。`daily-summary` 写 `state/summary-<date>.json`（脚本/端到端耗时、本次新消息时间范围、四类计数、去重跳过、路径；遗留条目不计入）；`show-result.ps1` 弹「破万卷·今日结果」三选项窗（查看今日日报／打开所在文件夹并复制路径／今天先不看；不自动关闭）；`run-daily --notify` 自动串起（默认关闭）。22:00 提醒主文案新增「也可以直接把 zip 的路径贴给 Agent」，降级提示改为「关启动增强/后台两项 → 双击 edge-debug-helper.cmd 输 Y」四步写法。
- **v1.0.0 个人认知教练定位（第6轮）**：日报正文＝判断与长进——①先给一两句今天最值得带走的判断；②再讲它与你自己（工作、做 Agent 产品与工具、投资、生活状态）的关系、修正或加深了哪个常见认知；③最多一个小动作或值得想的问题；④不列标题、不堆数字（只留一个支撑结论的关键数字），没价值的内容直接不提；⑤你转给自己的随笔、情绪图也是信号，可点到、不说教；⑥写人话。正文禁令由 `validate-daily` 强制：书名号标题、“共 N 条/篇/个”计数、“建议精读/二选一”、“可略过/无需处理”、【待撰写】占位，命中即不合格（`violations` 只给规则名/提示/字符序号，不回显原文）。标题清单、一句话要点、统计、降级、来源、路径全部放分隔线后的非正文（新增**今日材料**小节）。`run-daily` 无人值守草稿正文改为【待撰写】占位（`draft_is_placeholder: true`＋`writing_brief`），保证未定稿不被当成最终日报；`daily-summary` 增 `body_status`，占位时弹窗加一行「正文待 Agent 撰写」。周报同定位：约 1000 字写这一周认知上的变化，`week` 输出附 `writing_brief`。
- **v1.0.0 用户画像只放本地（第6轮）**：数据目录新增唯一本地画像配置 `profile/coach-profile.json`（`init` 建空白模板、`migrate-config` 补建、已存在绝不覆盖）；撰写日报/周报前先读它，缺失或空白按通用定位写并提示补全。`coach-profile --root R` 只报告路径与填写状态，不打印内容；该文件绝不进公开仓库（`.gitignore` 已加规则），仓库只放虚构示例 `examples/coach-profile-虚构示例.json`。

## 获取与开始

1. 下载完整的 `po-wan-juan/` 文件夹，或用 `python tools/build_skill_zip.py` 打包出安装 zip。
2. 把文件夹放到所用 Agent 的用户技能目录，保持 `SKILL.md`、`references/`、`scripts/` 结构不变。
3. 对 Agent 说「安装破万卷」，然后说下面这句明确的话启动：

   > **启动每天破万卷**

详细步骤、不同宿主的放置方式与卸载方法见 [`docs/安装与启动.md`](docs/安装与启动.md)。也可以不启动循环，直接把一条链接、图片、视频、书或一段随笔交给 Agent，说“用破万卷读一篇”；或把一天的记录交出去做一次性批量处理。

## 本地数据工具

脚本仅依赖 Python 标准库。以下命令中的数据目录必须位于仓库之外。

```bash
python po-wan-juan/scripts/powanjuan.py init --root "<数据目录>" --timezone "Asia/Shanghai"
python po-wan-juan/scripts/powanjuan.py start-daily --root "<数据目录>" --reminder-time "22:00"
python po-wan-juan/scripts/powanjuan.py ingest --root "<数据目录>" --date 2026-11-28 --text "一条虚构测试记录"
python po-wan-juan/scripts/powanjuan.py dedupe-items --file "<条目清单.jsonl>" --root "<数据目录>" --commit
python po-wan-juan/scripts/powanjuan.py run-daily --root "<数据目录>" --zip "<投喂.zip>" --date 2026-11-28
python po-wan-juan/scripts/powanjuan.py validate-daily --strict --file "<数据目录>/daily/2026-11-28.md"
python po-wan-juan/scripts/powanjuan.py print-daily-prompt --root "<数据目录>" --date 2026-11-28
python po-wan-juan/scripts/powanjuan.py finish-daily --root "<数据目录>" --date 2026-11-28 --agent-seconds 1500
python po-wan-juan/scripts/powanjuan.py coach-profile --root "<数据目录>"
python po-wan-juan/scripts/powanjuan.py week --date 2026-11-28 --root "<数据目录>"
python po-wan-juan/scripts/powanjuan.py daily-summary --root "<数据目录>" --date 2026-11-28
python po-wan-juan/scripts/powanjuan.py status --root "<数据目录>" --date 2026-11-28
python po-wan-juan/scripts/powanjuan.py doctor --root "<数据目录>"
python po-wan-juan/scripts/powanjuan.py stop-daily --root "<数据目录>"
```

- `start-daily` / `stop-daily`：记录选择加入与退出，只写本地配置，不创建系统任务、不删除数据。
- `dedupe-items`：条目清单是 JSONL（每行含 `id` 以及 `url`、`text`、`path` 之一）；默认只检查不写入，加 `--root` 与历史批次（跨天）比对，`--commit` 才记录。
- `run-daily`：每日流水线；`--budget` 总预算秒数（默认 1800）、`--item-timeout` 单条超时（默认 90）。重跑同一命令即续跑：已完成跳过、失败重试、pending 补做。
- `doctor`：依赖与登录态自检；`--skip-browser` 跳过浏览器检测。
- `migrate-config`：旧数据目录升级到 v1.0.0 时补齐配置字段（含第3轮 `archive_dir`）与本地画像空白模板 `profile/coach-profile.json`（第6轮），不覆盖已有值/文件。
- `archive-zip` / `archive-backfill` / `archive-index`（第3轮）：单个 zip 只存档不拆条／按文件名时间升序批量补录（`--source` 只读，`--report` 报告只含计数/文件名/时间范围/哈希前缀）／重建存档索引。存档目录解析：`--archive-dir` ＞ `config.archive_dir`（`""`=禁用）＞ 每用户默认文件 `%LOCALAPPDATA%\PoWanJuan\archive-dir.txt`。
- `validate-daily`：校验日报正文≤400字＋新格式禁用语句（第6轮）。新格式以「`## 今日摘要` 与第一条 `---` 之间的正文」为准（>400 报错、空白报错，非正文不计字数）；正文命中书名号标题/计数/建议精读类/可略过类/【待撰写】占位即不合格（退出码 2，`violations` 只给规则名/提示/字符序号，不回显原文）；旧格式（无该标题）兼容旧规则（第一个独立 `---` 前全部非空白字符，含标题），不查禁用语句。
- `coach-profile`（第6轮）：只报告本地画像 `profile/coach-profile.json` 的路径、是否已填写、缺哪些字段；不打印内容。画像只放本地数据目录，绝不进公开仓库。
- `week`：ISO 周标签与边界；输出附 `writing_brief`（第6轮周报写法规则要点＋画像文件路径，不含画像内容）。
- `daily-summary`（第5轮起）：写 `state/summary-<date>.json` 结果摘要——脚本耗时、可选 `--agent-seconds` 端到端耗时、本次新消息时间范围（全重复为 null）、新增/重复计数、文章/图文/视频/随笔/贴图计数、日报与存档路径、`body_status`（第6轮：正文占位/缺失/空白为 placeholder，已撰写为 final）；只统计 message_time 落在新范围内的条目，遗留计入 `excluded_stale`。配合 `scripts/show-result.ps1` 弹「破万卷·今日结果」三选项窗（默认查看今日日报；打开所在文件夹并复制路径；今天先不看；不自动关闭；占位时加一行「正文待 Agent 撰写」；`-PrintMessage` 只打印不弹窗）；`run-daily --notify` 自动完成（默认关闭）。

Windows 提醒脚本位于 `po-wan-juan/scripts/windows-reminder.ps1`。只有使用者明确确认后才安装；`-ShowReminder` 预览弹窗，`-PrintPrompt` 只打印完整执行卡，`-PortCheckOnly` 只输出调试端口探测 JSON，`-PrintMessage` 打印完整提醒文案，`-Uninstall` 移除提醒且不删除个人数据。弹窗前自动探测主 Edge 调试端口（默认 9222）：不可用时提醒文案明示「今天 B站 CC 因 Edge 未开调试端口而降级（AI字幕→本地ASR→无字幕）」，并给开启方法——先在 `edge://settings/system` 关掉「启动增强」和「关闭 Edge 后继续运行后台扩展和应用」，再双击 `po-wan-juan\scripts\edge-debug-helper.cmd` 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常。主文案同时提醒「也可以直接把 zip 的路径贴给 Agent」。

## B站字幕：登录说明与排障（v1.0.0，方案B默认）

**为什么不走 yt-dlp cookie 解密**：新版 Edge/Chrome 的 cookie 是 v20 应用绑定加密，且浏览器运行时 Cookies 库被独占锁；非管理员无法卷影复制。实测 `--cookies-from-browser edge/chrome` 均失败，因此固定走 CDP：让浏览器自己解密，工具经 `Network.getCookies` 在内存取登录态。

**方案B（默认）：用你自己的主 Edge，一次性四步**

1. 运行一键助手（普通用户权限即可）：

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File po-wan-juan\scripts\edge-debug-helper.ps1
   ```

2. 助手检测到 9222 未开时，会明确告知「需要重启 Edge 才能开启调试端口，会关闭当前所有 Edge 窗口；标签可经『启动时恢复上次会话』恢复」，并只读诊断「启动增强/后台运行」。**输入 Y 确认**（或加 `-Force` 表示已确认）后，它**先建好 junction**，再只正常关闭 Edge 主窗口并等待最多 30s；若仍有残留（启动增强/后台扩展未退尽），会**列出残留（PID/有无窗口/命令行摘要）并再问一次 Y/N**，Y 才仅结束「无窗口且映像路径=本机 Edge」的后台进程（`Stop-Process -Id`，不结束进程树、不用外部强制结束工具），**有窗口的绝不强杀**、非 Edge 进程（尤其豆包）绝不触碰；结束后立刻带参重启。全程写日志、退出前停住等按键（见下「日志与退出」）。
3. Edge 带参重启后（同一份档案、同一份登录态），在 Edge 里确认 B站已登录；没登录就登录一次。
4. 验证登录态：

   ```bash
   python po-wan-juan/scripts/bili_cc.py check
   ```

   看到 `login: true` 即完成。此后 `fetch`、`run-daily`、22:00 提醒都默认走 9222，无需再配置。

为什么助手要建一个 junction：Edge 136+ 在有头模式下会**静默忽略**默认档案目录上的 `--remote-debugging-port`（本机 Edge 158 实测）。助手自动创建目录联接 `%LOCALAPPDATA%\PoWanJuan\edge-debug-profile` → 你真实的 Edge 档案目录（零复制、无需管理员），以该路径启动即绕过限制，登录态、扩展、历史全保留。

**可选：桌面快捷方式**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File po-wan-juan\scripts\edge-debug-helper.ps1 -CreateShortcut
```

在桌面创建「Edge（破万卷调试）」快捷方式（带同样参数）。以后用这个快捷方式打开 Edge（须先确保 Edge 已完全关闭）；如果 Edge 已在普通模式运行，先运行助手。任务栏：右键该快捷方式 → 更多 → 固定到任务栏。

**日常取字幕**（默认连 9222，`--connect-port` 可改，0=禁用主端口路径）：

```bash
python po-wan-juan/scripts/bili_cc.py fetch --url "<B站链接或BV号>" --out "<证据目录>"
python po-wan-juan/scripts/bili_cc.py check
python po-wan-juan/scripts/bili_cc.py detect
```

**方案A（可选兜底）：专用 Edge 档**

不想改变主 Edge 的启动方式、或要完全无人值守时，可建专用档（独立 user-data-dir，不影响日常浏览器）：

```bash
python po-wan-juan/scripts/bili_cc.py login --profile-dir "<数据目录>/runtime/bili-edge-profile"
```

在弹出窗口扫码登录 B站后关闭。此后主端口连不上时，工具自动 headless 拉起该专用档兜底取登录态；**仅当该档已存在且已登录才启用**，未登录不启用、不新建档。配置项 `bili.profile_dir` 指向它即可。

**降级与提醒**：主端口未开且无已登录专用档时，该条视频标「需B站登录/需开启Edge调试端口」，降级链继续（AI字幕→用户导出兜底→本地ASR→无字幕），标记写入抽取记录、运行日志与 `state/failures-<日期>.json` 的 `todo` 待办清单，`status`/`doctor` 可见；22:00 提醒文案也会明示降级与助手路径。开启端口/登录后重跑 `run-daily` 即可补 CC。

**零登录输入源：VCaption/SRT 用户导出（第3轮）**：不想开调试端口/登录时，可用浏览器扩展（如 VCaption）导出字幕文件，直接贴路径：

```bash
python po-wan-juan/scripts/bili_cc.py fetch --url "<BV号或链接>" --out "<证据目录>" --user-export "<导出.md或.srt>"
```

显式贴时**最优先且不取 cookie**（离线可用；匿名 view API 不可用时用导出文件自带标题）。加 `--user-export-fallback` 则排在 CC/AI（需登录）之后、本地 ASR 之前；也可在数据目录 `config.json` 的 `bili.user_exports` 按 BV 号映射导出路径，`run-daily` 自动走兜底位。支持 VCaption md（`MM:SS`/`HH:MM:SS` 时间戳＋章节标题）与标准 SRT；格式不识别、扩展名不支持给明确报错。结果标 `subtitle_source=用户导出(VCaption/SRT)`；导出字幕多为 AI 轨（含语气词），引用时如实标注来源级别。

**失败后重跑只需 3 步（第4轮）**

1. 若助手诊断提示「启动增强/后台运行」：到 `edge://settings/system` 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」（助手只提示，绝不代改注册表/设置/策略）。
2. 重跑助手（双击 `scripts\edge-debug-helper.cmd`，或运行上面的 `.ps1` 命令），按提示输 Y；若有残留后台进程，助手列出后再问一次，Y 才仅结束无窗口的 Edge 后台进程（有窗口的绝不强杀）。
3. 看到「成功：调试端口就绪」后，在 Edge 确认 B站已登录，跑 `python po-wan-juan/scripts/bili_cc.py check` 见 `login: true`。窗口退出前会停住等按键，不会一闪而过。

**启动增强/后台运行说明（第4轮新增诊断）**：Edge 的「启动增强」与「关闭后继续运行后台扩展和应用」会让无窗口后台 msedge 在关窗后仍不退出（注册表 `HKCU\...\Run` 的 `MicrosoftEdgeAutoLaunch_…--no-startup-window` 自启动项也会重新拉起），这正是旧版助手输 Y 后超时、junction 没建成的根因。第4轮助手只读检测这些因素（Run 键／无窗口后台进程数／Local State `startup_boost`／Preferences `background_mode`）并提示你去 `edge://settings/system` 关闭对应两项；`-CheckOnly` 也会打印该诊断。助手**绝不自动修改**任何注册表/设置/策略。

**日志与退出（第4轮）**：助手每一步追加时间戳日志到 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`（记录参数、探测、进程数/有无窗口、确认问答、关闭/结束进程 PID、junction、启动命令行、端口轮询、退出码与失败归因；不记 cookie/令牌/页面标题，个人路径以 `%LOCALAPPDATA%` 写法）。交互运行退出前停住等按键（`-NoPause` 或 `-Force` 跳过；`.cmd` 另有 `pause`）。退出码：0 成功/已可用/干跑；1 首次确认未通过；2 CheckOnly 不可用；3 残留无法安全清理；4 重启后 20s 端口未监听；5 junction 创建/校验失败。

**排障**：

| 症状 | 原因与处理 |
|---|---|
| 助手报「超时：仍有 N 个 Edge 进程」 | 启动增强/后台扩展仍持有档案。助手会列出残留并再问一次 Y/N：Y 才仅结束无窗口且映像=本机 Edge 的后台进程，有窗口的绝不强杀（提示你手动关）。也可右键任务栏 Edge 图标 →「关闭 Microsoft Edge」，或到 `edge://settings/system` 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」后重跑。 |
| 重启成功但端口仍不开 | 助手轮询 20s 后给出原因分类：残留进程/被合并进已有实例/档案被占用/未知，并附下一步。按提示完全关闭 Edge（含后台）后重跑；详见日志 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`。`-NoJunction` 仅供按字面默认档复核（Edge 158 有头已知无效）。 |
| 窗口一闪而过、看不到提示 | 第4轮已修：交互退出前停住等按键，`.cmd` 另有 `pause`；全过程见日志 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`。 |
| 9222 被别的程序占用 | 换端口：助手与 `fetch/check/detect` 都加 `-Port/--connect-port <新端口>`，并把数据目录 `config.json` 的 `bili.connect_port` 改成同值。 |
| `check` 报 login=false | 主 Edge 未登录 B站或登录过期：在带调试端口的 Edge 里登录一次；用方案A则重跑 `login`。 |
| 字幕清单为空 | 无登录拿不到字幕清单，或该视频没有 UP主 CC；登录态下再试 AI 字幕；都没有则标「无字幕」，可用 `--asr-cmd` 接本地转写。 |
| 想直接读浏览器 Cookies 文件 | 不行：运行时独占锁（复制报 WinError 32），且 v20 应用绑定加密离线解不开；非管理员无法卷影复制。只走 CDP。 |
| 隐私顾虑 | cookie 值只在进程内存；输出与日志只含登录与否。注意：9222 开着时本机任意进程都可经 CDP 读该档案 cookie（仅监听 127.0.0.1），这是方案B的已知代价；不用时可用普通方式重启 Edge 关闭端口。专用档目录含浏览器自身加密存储，属私有数据，不要提交或分享。 |

## 虚构示例

[`examples/`](examples/) 提供虚构的每日投喂 zip（12 条消息含 2 条重复）、虚构日摘（第6轮「个人认知教练」写法，正文＝判断与长进，标题清单在非正文「今日材料」）与虚构画像示例 `coach-profile-虚构示例.json`，用于演示输入输出格式和去重、字数与禁用语句校验；全部内容为虚构，不对应任何真实聊天或真实用户。

## 运行测试

```bash
python -m unittest discover -s tests -v
```

测试只使用临时目录和虚构记录，不读取真实个人数据。覆盖初始化不覆盖、归档去重、条目级与跨天去重、日摘字数校验、选择加入与退出、ISO 周计算、公开页锚点、隐私标识与内部术语扫描、cookie 值扫描、技能文件完整性、虚构示例存在性、提醒脚本的一行 zip 投喂提示词与端口降级文案（仅 Windows），以及 v1.0.0 的 B站 CC 选择/降级链/cookie 零泄漏/脱敏/WS 帧编解码、run-daily 幂等/跨天去重/失败隔离/续跑/预算/自检，和第2轮新增的方案B主端口优先/专用档兜底门槛/降级可见性/配置迁移默认 9222、edge-debug-helper 无端口分支/确认门/干跑/安全守卫（绝不真重启 Edge）用例；第3轮新增聊天落盘存档 38 例（粘贴路径清洗/智能重命名/消息级去重/附件哈希去重/索引合并覆盖/补录幂等/源只读/防 zip-slip/run-daily 衔接）与 VCaption/SRT 导出 9 例（解析/显式优先零登录/兜底位/格式报错/need_login_subtitle 透出）；第4轮 edge-debug-helper 测试增至 18 例（日志带时间戳且无敏感词/个人路径、junction 先于关闭、残留二次确认、只结束无窗口 Edge 后台的过滤纯函数[合成对象 mock，绝不真结束进程或重启 Edge]、命令行摘要剥离 URL/令牌/标题、pause 开关与 .cmd pause、启动增强只读诊断文案、Stop-Process 仅 -Id 无 taskkill/进程树守卫）；第5轮新增 22 例（日报新旧格式校验[≤400 过/401 败/空白报错/非正文不计/旧格式兼容]、run-daily 草稿新结构、daily-summary 计数[遗留排除/全重复与同 zip 重跑 range null/图文载体]、show-result -PrintMessage 文案[耗时/范围/四类计数/路径，绝不弹窗]、--notify 接线 mock 与默认关闭、提醒新措辞）；第6轮新增 `test_coach_daily.py` 28 例（五条禁用规则各一例/合格样例/violations 不回显原文/旧格式兼容/非正文今日材料不查/占位草稿判不合格/auto_daily_draft 无书名号含占位/init 与 migrate 画像空白模板不覆盖且无个人信息/coach-profile 不打印内容/run-daily 与 week 的 writing_brief 不含画像内容/示例过新 validator/仓库无真实画像/文档定位守卫），并更新 test_daily_summary/test_run_daily 的草稿与 daily_valid 断言、补 body_status 与弹窗占位行 3 例，全量 200 项。

## 项目结构

```text
.
├── index.html                 # GitHub Pages 公开入口（v1.5.0）；无后端、无外部运行依赖
├── 破万卷.html                # 初始介绍页原稿，保留作历史记录
├── po-wan-juan/               # 可安装的完整 Skill
│   ├── SKILL.md               # 产品主路径：选择加入 → zip 投喂 → 去重 → 消化 → 日摘/记忆/档案
│   ├── README.md              # 包内安装与启动速览
│   ├── references/            # 每日循环契约、写法标准、虚构金标准/反例、分载体抽取流程、数据模板、评分方法
│   ├── adapters/              # v1.1.0 起：Grok Bot / 豆包工作 / Workbuddy / 通用 Agent 接入说明（v1.3.0 起指向生成的执行卡）
│   └── scripts/               # 本地数据工具与 Windows 提醒脚本
├── examples/                  # 虚构投喂 zip 与虚构日摘（可复现生成）
├── tools/                     # Skill 安装 zip 打包脚本
├── docs/                      # 安装与启动、需求依赖矩阵、公开边界、验收记录
└── tests/                     # Python 标准库自动测试
```

## 隐私与边界

详见 [`docs/公开边界.md`](docs/公开边界.md)。核心原则：公开方法和虚构演示，不公开真实个人数据。原始记录默认保存在使用者选择的本地目录；除读取公开来源所必需外，不上传私人内容。**用户画像仅本地**：真实 `profile/coach-profile.json` 只放本地数据目录，绝不进公开仓库（`.gitignore` 已加规则）；仓库只有空白模板与虚构示例。

灵感来源为页面列出的公开课程实验；本项目不是官方课程作品。