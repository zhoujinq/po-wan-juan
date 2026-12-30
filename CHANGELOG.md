# 更新日志

> **废弃声明**：以下 v0.2.2 及更早条目中提到的「阅读卡片」「知识地图」「日摘三要素（最值得知道/与你何干/留给你判断）」「写死本机默认路径」均为**已废弃做法**，仅作历史留痕，**不是现行提示或现行能力**。现行版本见 v1.5.2（执行卡不带 zip 路径；视频默认不解析；提醒弹窗单实例；在 v1.5.1 不让用户改转发习惯；本机微信缓存只读补读；本机视频工具链；在 v1.5.0 执行卡精简为几行、做法全在 SKILL.md；各类微信消息都有明确处理；只认自己发给自己的导出；在 v1.4.0 图片下载与看图硬门槛之上）：面向人的输出只有 ≤400 字日摘与约 1000 字周总结，存放目录由使用者选定，用户每天只需附上 zip 或点确定复制执行卡。

## v2.2.0（2026-12-30）

- **周日周总结**：`SKILL.md` 新增「每周亲读 / 周日周总结」，接上 `references/daily-loop.md`「周日附加」；平日交付日报后结束，周日交付日报后继续写当周 `weekly/YYYY-Www.md`。`finish-daily` 返回新增 `after_daily`（平日 `end`，周日 `weekly-summary`）。
- **周日提醒合并索取**：保留每天 21:30 先出日报的安排；周日在同一张执行卡末尾先列出本机已留档的三记好（三激好）日期，再合并索取周六 22:00 后至周日 22:00 前的微信聊天记录和缺失日期的三记好。平日执行卡不变。
- **本周三记好板块**：周总结模板新增「本周三记好」，按日期收录，记 1 件也算，尚未收到的如实标注；保留带原始链接的亲读推荐。
- **新命令**：`weekly-status` 扫描本机三记好留档（只输出日期与来源文件名）；`validate-weekly` 校验周总结含按日期的三记好与带链接的推荐。新增 `scripts/weekly_summary.py`，提醒脚本安装时复制到 `runtime/`。
- **版本同步**：执行卡、提醒脚本、结果弹窗、SKILL.md 与页面统一为 v2.2.0。

## v2.1.4（2026-12-28）

- **正文点名具体标题**：提及视频、文章或摘录时直接写出具体标题，不用「有个视频」「另一段视频摘录」等泛称；今日摘要允许出现《标题》，仍禁止链接和内部编号。
- **22:00 执行卡同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md / SKILL.md 升至 v2.1.4，执行卡同步加入点名标题的写法。

- **脚本与页面加固（2026-12-29）**：兼容 BOM 与 GB18030 编码，跳过格式异常的记录，限制抓取协议与内容大小，并改进公开页面的定位和标签页操作。
- **统一版本标识（2026-12-29）**：页面、README、接入说明统一为 v2.1.4；打包脚本默认读取 SKILL.md 的当前版本。

## v2.1.3（2026-12-27）

- **当天结果窗不再被跳过**：`finish-daily` 收尾当天正式日报时，即使带了 `--no-popup` 也会照常弹出「破万卷·今日结果」窗（`--give-up` 的未通过窗同样处理），返回 JSON 的 `popup` 里标明 `no_popup_ignored: true` 与原因。补跑以前的日期、验收候选稿（`--file`）时，`--no-popup` 仍可不弹窗。
- **执行卡与 SKILL.md**：写明当天正式日报跑 `finish-daily` 时不要加 `--no-popup`，必须正常弹出「今日结果」窗。
- **22:00 执行卡同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md / SKILL.md 升至 v2.1.3。

## v2.1.2（2026-12-25）

- **用户随笔笔记红线**：`notes-run` 提示词明确对「用户原文」随笔只如实转述原话、时间与上下文，禁止评判或降级成「待验证的本人判断/不能当结论引用/没有支撑」等审计口吻，避免上游笔记污染反向卡住独立评审。
- **随笔笔记轻量硬门**：`v2_attribution.validate_note_attribution` 新增随笔降级/审计口吻检测（用户原话自身包含的词不误伤）。
- **22:00 执行卡同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md / SKILL.md 升至 v2.1.2。

## v2.1.1（2026-12-25）

- **豆包模型白名单**：只允许 `MiniMax M4 高速` 与 `Kimi K3.1 Pro 高速`；默认撰写前者；独立评审换模型时用后者；禁止 DeepSeek。`judge-run` / `doubao_dispatch` 拒绝名单外模型；`finish-daily` 不认禁用模型的通过记录。
- **评审切句**：`judge_sentences` 把句末 `。〔编号〕` 切开后的纯编号碎片贴回上一句，避免评审看不到来源编号。
- **提醒测试**：`tests/test_reminder.py` 不再写死 `$ScriptVersion = '2.0.0'`，改为读取脚本当前版本号。
- **22:00 执行卡同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md / SKILL.md 升至 v2.1.1。

## v2.1.0（2026-12-24）

基于 39 天人工分级（T0 / T1 / T2）与 12-23 试跑复盘的精简重构，同时收口 v2.0.2 双分支：

- **精简 SKILL.md 与写作标准**：定位收口为「懂他的同行朋友」（第一红线：不纠错、不挑刺、不降级原话、不派任务），删去细碎表层量化规则，改用匿名化的 T0 vs T2/不及格结构锚点。
- **动笔前「候选判断」对比**：写正文前先从当天本人原话与身心日常里列 3 个候选核心判断，自检「换一天是否还成立」「比原话多说清了什么」，选最不可替代的一条再动笔；不再预设硬塞外部材料。
- **反橡皮图章独立评审**：新增 tone_boundary、mainline_focus、insight_irreplaceable（配 insight_delta 增量证明）硬门；明确**评审与写作解耦**（只判问题与方向，不替写改句）。
- **22:00 执行卡与空日规则同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md 统一升级至 v2.1.0，保持严格一日一档、空日占位与重跑不覆盖原档。

## v2.0.2（2026-12-24）

- **自动空日占位**：某自然日无有效聊天记录时，run-daily（无条目）与 ensure-empty-day 自动生成 daily/<YYYY-MM-DD>.md（严格一日一档，绝不合并多天），正文写明「当天没有聊天记录，不做破万卷分析」。
- **校验与收尾认可空日**：validate-daily / finish-daily 将空日占位视为已完成交付（跳过笔记/看图/独立评审硬门）；daily_body_status 新增 empty_day。
- **22 点执行卡同步**：windows-reminder.ps1 / show-result.ps1 / daily-run-prompt.md 升至 v2.0.2；执行卡补齐 carrier: "贴图" 说明与空日占位规则（发版必须同步弹窗卡）。
- **coverage_audit**：新增 --fill-empty-days，对「无聊天记录」且缺日报的自然日自动补空日占位。

## v2.0.1（2026-12-22）

- **端到端耗时自动记录与展示**：`run-daily` 保留当天最早 `started_at`（重试不覆盖起点）；`finish-daily` 自动计算端到端总耗时并写回 `state/run-<日期>.json`（`finished_at`、`elapsed_seconds`、`elapsed_human`）与 `state/summary-<日期>.json`，同步展示在 `show-result.ps1` 结果弹窗首行。
- **修复桌面结果弹窗在 Agent/Shell 环境下不可见/被回收**：`_spawn_windows_popup` 关闭继承的 `stdin/stdout/stderr` 管道，启用 `CREATE_NO_WINDOW` 并尝试 `CREATE_BREAKAWAY_FROM_JOB` 脱离调用方 Job Object；`show-result.ps1` 窗体显示时主动前置激活。
- **规范做减法 + 摘要字数只防极端**：文档与执行卡精简为自然偏好「今日摘要控制在 350–400 字左右」；`validate-daily` 仅对明显极端（`<300` 或 `>450`）硬拦截，`350–400` 区间作为轻量提示。
- **纯图 HTML 公众号文章自动判待看图**：剥离 HTML 标签计算正文纯文本长度，`<50` 字且含图（如全 `<img>` 排版）自动标为 `待看图`（`each` 模式），不再误判为 `全文已读`。
- **修复 `SKILL.md` 第 7 步 `validate-daily` 示例漏写 `--file`**。

## v2.0.0（范式与架构重构：fail-closed 严格门控、候选稿显式 promote、笔记层归属前移、防翻案评审与去机械化）

- **模块化拆解**：在 `po-wan-juan/scripts/` 新增 `v2_candidates.py`、`v2_attribution.py`、`v2_judge.py` 三个高内聚标准库子模块，解耦巨石脚本并保持全部既有 CLI 与测试向后兼容。
- **修复 `--strict` 静默跳过（fail-closed）**：`validate-daily` 支持 `--file` / `--root` / `--date`，自动识别 `YYYY-MM-DD-重写版.md` 等同日候选稿；定位不到抽取目录时直接报错（退出码 2），JSON 显式输出每道门状态 `gates`（`passed` / `failed` / `skipped`）。
- **打通候选稿全链路 + 显式 `promote-daily`**：`judge-prompt` / `judge-record` / `judge-run` / `finish-daily` 全支持 `--file`；`finish-daily` 改为先校验、通过后再刷新「今日材料」；新增 `promote-daily`，升级前自动把原正式版备份进 `daily/archive/<日期>-v<时间戳>.md` 并原子替换正式版。
- **按 `(date, body_sha)` 独立落盘评审记录**：候选稿评审写入 `state/judge/<日期>/<sha>.json`，绝不覆盖原正式版的 `state/judge-<日期>.json`。
- **笔记层归属前移**：扩展逐篇笔记 schema（`own_words` / `quoted_text` / `speaker_attribution`），按破折号拆分本人原话与引用，在笔记阶段直接拦截把引用写成用户本人经历的混淆。
- **范式去机械化与行动句边界**：摘要 350 字下限与「你」7–15 次降为 `advisories` 软提示；明确 95% 生活/个人成长行动句边界（严禁凭空派任务，仅当用户原话主动提到具体客户/工作难题时才可落工作动作）。
- **防跨轮翻案评审与分号切句修复**：修复中文分号 `；` 误切句；评审提示词补齐「今日收获」口径并回传上一轮 PASS 且未改句子禁止翻案；事实/归属类错误必须修完（不设轮次上限），纯措辞类限 3 轮。
- **全量版本同步**：`powanjuan.py`、`SKILL.md`、`coach-writing-standard.md`、`daily-run-prompt.md`、`windows-reminder.ps1`、`show-result.ps1`、公开页面与测试同步至 `v2.0.0`。

## v1.9.1（今日摘要 350 字下限：350–400 字是筛选后的精华区间）

- **摘要下限**：`## 今日摘要` 层非空白字符（含标点、不含标题）从「≤400 字」收紧为 350–400 字。写得少说明还没筛完：少于 350 判 `summary_too_short`，不通过。
- **校验参数**：`validate-daily` 新增 `--floor`（默认 350，与 `--limit` 400 一起构成区间）。历史旧文件需要重新校验时可用 `--floor 0` 关闭下限，默认值不变。
- **写法对齐**：SKILL.md 明确「今日摘要 350–400 字（下限 350，上限 ≤400 字）」；金标准、虚构示例与测试夹具的摘要同步落到 350–400 区间。
- **版本**：`powanjuan` 1.9.1；`windows-reminder.ps1`、`show-result.ps1`、runtime、公开页面与测试同步到 v1.9.1。

## v1.9.0（取消质量分档：唯一合格线 + 证据硬门）

- **取消 T0/T1/T2 档位**：那是用户对历史日报的事后评价，不是可交付档位。现在只有一条：**合格才交付，不合格不交付**；不设“还行先交”，不靠平均分放行。
- **写前约束**：先写一句今天的核心判断、依据（来源编号或原话）和「对他意味着什么」；写不出就继续读材料，不写正文。
- **评审加证据硬门**：`has_insight` 必须原样摘出日报里的 `insight_quote`，`reusable` 必须原样摘出 `reusable_quote`；引用句不是待审句子原文、任一维度低于 4、任一逐句问题或 problems 非空，都判 FAIL。
- **版本**：powanjuan 1.9.0；`windows-reminder.ps1`、`show-result.ps1`、runtime 与测试同步。

## v1.8.0（质量第一：T0/T1/T2 标准、引用归属、按天覆盖审计）

- **SKILL 大幅精简**：从 57,276 字节压到约 6.5 KB（约 1/9），只保留「读什么 → 每日流程 → 怎么写 → 放哪里」；命令细节留在 `references/`。
- **质量分级**：新增 T0 / T1 / T2 标准（T0 空缺时不硬给、T2 不交付）；「今日摘要」要求 2–4 段；禁用「小动作」「今天最值得带走的」和空泛建议；不硬把材料扯到工作。
- **引用归属**：明确「破折号之前是他自己写的，破折号之后是引用」；转发的文章、截图、独立摘抄不能写成他的原话或经历。
- **独立评审**：新增 `value`（信息增量）维度和整篇 `tier`（T0/T1/T2）输出；`tier=T2` 或 `value<4` 必须 FAIL；`tier` 缺失也判失败。画像 facts 补录两条历史误归因。
- **按天备份审计**：新增 `scripts/coverage_audit.py`，只读检查「按天 inbox 备份 → 聊天归档 → items 抽取 → 日报」是否接上，并提示 WeChatBridge 未入档 zip。
- **执行卡**：压缩为 4 段，保留版本占位符 `{{VERSION}}` 与「今日摘要第一句要下一个判断」等门控短语。
- **版本**：powanjuan 1.8.0；`windows-reminder.ps1` 与 `show-result.ps1` 同步到 v1.8.0；测试同步。

## v1.7.1（22 点提醒执行卡跟上 v1.7）

- **执行卡**：标题版本改为从版本号渲染（模板写 {{VERSION}}，PowerShell 用 $ScriptVersion、Python 用 VERSION 填入），不再手写；末段「只写材料里的事实和我自己说过的话，不猜我的情绪和动机。」换成 v1.7 规则：「今日摘要第一句要下一个判断，把今天的材料和我自己说的话串起来；事实只来自材料和我的原话，有依据的判断要写，但不替我编行动、不替我猜情绪。」其余原句和顺序不变。
- **版本号**：windows-reminder.ps1 第 1 行注释 v1.2.0 → v1.7.1，$ScriptVersion → 1.7.1；show-result.ps1 头部 → v1.7.1；SKILL、README、页面同步。
- **门控测试**：新增 tests/test_v171_card_version.py——执行卡标题版本 == SKILL.md 版本 == $ScriptVersion == show-result 头部版本 == powanjuan VERSION，不一致即失败；执行卡不得包含「不猜我的情绪和动机」；打印出的执行卡不得残留 {{VERSION}}。

## v1.7.0（摘要下判断＋评审一票否决复述＋结果弹窗分行）

- **摘要写法**：「不编造」不再等于「不下判断」。今日摘要第一句必须是一句判断，把当天外部材料和他自己的话串起来；每句回答对他意味着什么；有依据的推断可以写，替他编行动、计划、情绪仍禁止；禁止「外部材料一段、你自己的记录一段」的并列复述。主线照常写（P0 健康与生活质量、感情、工作与求职、投资），求职主线可以写判断，只是不展开公司内部细节。
- **新校验规则**（`validate-daily --strict`）：`summary_lead_not_judgment`（首句报目录）、`summary_parallel_restatement`（并列复述）；新增虚构脱敏反例 `references/counter/counter-7-v16-parallel-restatement.md`，必须判不合格。
- **独立评审**：rubric 新增一票否决 `restatement`（只描述不判断、换个人也写得出来）；评审提示带摘要正反例（本机私有 `profile/judge-examples.md`，缺省用仓库脱敏示例）；评审看当天全部笔记，不再只看收获引用的；新增「他自己的原话」一节，避免把他的原话误判成编造；有依据的综合归纳不算「过度」。
- **回到原文**：新增 `sources-digest`，把当天抽取全文和他随笔的原话拼成 `state/sources-<日期>.md`，写摘要前必读。
- **结果弹窗**：严格分行——第 1 行「端到端耗时」（不再显示脚本耗时），第 2 行「分析资料 N 条：文章｜图文｜视频｜你给自己的随笔｜贴图」，其余每项一行；窗口文本统一 CRLF（WinForms 只认 \r\n，旧版单 \n 会挤成一段）。
- **执行卡**：删掉「做完在对话里回复今日摘要和今日收获原文……」一句；交付改为对话里只简短告知完成情况和日报路径。
- **版本**：powanjuan 1.7.0；`windows-reminder.ps1` 的 `$ScriptVersion` 1.5.2 → 1.7.0。

## v1.6.0（三层日报＋两阶段流水线＋三道硬门：覆盖率、独立评审、反例回归）

- **三层输出**：日报改为「今日摘要」（≤400 字，只写结论、不标来源，碰到主线说清对他意味着什么，真重要才写一句「行动」）→「今日收获」（最好的 8–15 条，合计≤1000 字，每条＝具体知识/判断/新信息＋一句「对你有什么用」＋末尾〔来源编号〕）→「分类档案」（课题/点子/新信息/真知灼见/时政热点/技术突破六类，不限长；读过但不留的每条一句理由）。字数上限只管第一层。
- **删除第6轮「个人认知教练」规则**：不再要求「看出一件关于我自己的事＋小动作」、固定开头「今天最值得带走的」、正文禁清单、三行材料；「小动作」「今天最值得带走」改为禁用写法（`banned_small_action`、`banned_fixed_lead`）。执行卡改为 v1.6，保留 v1.5.2 约定（zip 路径取自上一条消息；视频默认不解析，说「解析视频」才解析）。
- **两阶段流水线**：新增 `notes-plan` / `notes-run` / `notes-collect` / `notes-check`。阶段一按篇幅均衡分批，并行派本机豆包工作 CLI 逐篇读全文、按条目 ID 写结构化笔记（`memory/notes/<日期>/`）；阶段二基于全部笔记＋本机画像写三层。派活脚本路径只写在本机 config 的 `v16.dispatch`。
- **覆盖率门控**：每条读到全文的条目必须出现在今日收获或分类档案（含读过但不留）；引用需人工/视频未解析/未读条目判 `cited_unread`（等于编造）；笔记缺失判 `notes_missing`。
- **独立评审（LLM-as-Judge）**：新增 `judge-prompt` / `judge-run` / `judge-record`。评审模型必须与撰写模型不同；摘要与收获逐句编号，rubric 覆盖逻辑断层/强行拔高、空话套话、揣测情绪动机、归因错误、与来源不符、禁用写法，四维度 1–5 分。脚本本地重算通过与否（漏审、任一句有问题、任一维度低于 4 分即不过），给出具体到句子的问题清单；评审记录绑定正文 sha256，`finish-daily` 只认针对当前正文、已通过的评审。
- **反例回归**：12-10 旧日报的四类错误（归因错误、认知重构写反、逻辑断层、造作「小动作」）固化为通用规则 `misattribution`（画像 `facts` 驱动）、`loss_frame`、`forced_uplift`、`contrived_action`，外加 `emotion_guess`；虚构改写的反例 counter-5（旧格式）与 counter-6（套上三层格式）必须稳定判不合格；新增 `regress` 命令在本机对真实旧日报做回归（只报规则名，不回显原文）。
- **画像**：`coach-profile.json` 模板升 schema 2，新增可选 `main_lines`（主线优先级）与 `facts`（事实纠偏）；真实画像只在本机。
- 金标准三份改写为三层格式，并各配一份虚构逐篇笔记；新增 `tests/test_v160_three_layer.py`。

## v1.5.2（执行卡不带 zip 路径；视频默认不解析、说「解析视频」才解析；提醒弹窗单实例）

- **执行卡（按他改好的 v1.5.2 文本）**：去掉 `{{ZIP_PATH}}`，改为「zip 是我在这条消息之前发给你的那份微信导出（我自己发给自己的），路径从上一条消息里取」；新增视频模式一段。`print-daily-prompt`（Python）与 `windows-reminder.ps1` 不再把 zip 写进卡；自动找 zip 保留，只在 `print-daily-prompt --json` 的 `zip_path` 字段里给出。SKILL.md「每日流程」写明 zip 路径取自上一条消息。
- **视频默认模式**：`run-daily` 默认不解析 B 站、其他公开视频链接和聊天视频文件，标 `视频未解析（默认模式）`（只登记标题等轻量信息；B 站标题走公开 view 接口、不带 cookie），不算未读、不挡 `finish-daily --strict`，在「今日材料」的「不算未读」里单列。
- **解析视频模式**：`run-daily --video`（用户说「解析视频」时用）。走原有链：UP主 CC → AI 字幕 → 用户导出 → yt-dlp 音频＋本机 SenseVoice-Small 转写；其他视频链接/视频文件抽帧＋转写。带 `--video` 重跑时，之前「视频未解析（默认模式）」的条目自动补解析。视频号仍是「需人工（视频号）」。
- **提醒弹窗单实例**：`windows-reminder.ps1 -ShowReminder`（含 runtime\daily-reminder.ps1 副本）启动时用命名互斥体 `Local\PoWanJuanReminderPopup` 串行化，读 runtime\reminder-popup.pid 里的旧 PID；确认该进程是 powershell 且命令行是提醒脚本的 `-ShowReminder` 才 `Stop-Process -Id`（不带进程树），再写入自己的 PID；关闭时只删自己的 PID 记录。PID 文件缺失时按命令行兜底查找同类弹窗。12-10 22:00 定时弹窗（v1.5.1 卡）与手动弹窗（v1.5.2 卡）同时开着的问题由此修复。
- **测试**：新增 `tests/test_v152_card_video_popup.py`。

## v1.5.1（不让你改转发习惯；本机微信缓存只读补读验证墙；视频在本机抽帧＋转写）

- **不再要求改转发习惯**：直接在微信里「分享给自己」是对的。删掉了所有让用户换一种方式重新发的提示（日报「今日材料」、抽取的 limits / manual_reason、各类消息提示、结果弹窗、SKILL.md、README、carrier-workflows）；「需你手动打开」改为「只能在微信或 App 里看」。新增测试扫描这些文件，出现这类话术即失败。
- **验证墙的根因**：长格式分享链接（`?__biz&mid&idx&sn`，无 `chksm`；纯图帖带 `t=pages/image_detail&from_masonry=1`，部分文章带 `scene=1&sharer_shareinfo`）微信只对微信客户端给内容，普通浏览器和脚本一律拿到「去验证」页。12-09 23:11 实测：规范链接与原分享链接间隔 25 秒都被拦，同一分钟里短链接和带签名链接正常——不是访问过快、不是 IP 被封，慢速重试无效。
- **本机微信缓存补读（`scripts/wechat_cache.py`，只读）**：电脑微信内置浏览器（WeChatAppEx）按标准 Chromium 磁盘缓存保存打开过的网页与图片。脚本按文件格式只读（Windows 共享读打开，微信运行中也可读），按 `__biz+mid+idx+sn` 认同一篇、按图片 ID 认图；不改微信文件、不读聊天数据库、不解密、不联网、不用 cookie。验证墙条目先查缓存，缓存缺的图再按公开图片地址下载，仍缺的如实计数；缓存里的图常是微信 wxgf 容器（HEVC 码流，扩展名照写 jpg/png，看图工具打不开），用本机 ffmpeg 经管道解成 PNG，解不开再走公开下载；重跑 `run-daily` 时上次是验证墙的条目会自动再查一次。`config.wechat_cache=false` 可关（默认 Windows 开）。
- **视频（`scripts/video_tools.py`）**：ffmpeg 抽 8 帧＋转 16k 音频；yt-dlp 下载公开音视频（不带 cookie、不改 UA）；SenseVoice-Small（sherpa-onnx int8）本机 CPU 转写，25 秒一段、带时间戳，下载的媒体转写后删除。B 站降级链：UP主 CC → AI 字幕 → 用户导出 → **本机转写** → 无字幕（`bili_cc.py` 1.0.1 新增 `asr_func` 钩子）。聊天里的视频文件：抽帧＋转写；其他公开视频链接（YouTube/抖音/西瓜/快手等，新载体「其他视频」）：下载 → 抽帧＋转写。工具按 config.video → PATH → winget 用户级位置查找，`doctor` 报告 ffmpeg / yt-dlp / 模型 / 缓存开关。视频全部在使用者电脑上处理，看帧交给宿主/豆包看图。
- **12-09 回填**：缓存补读 003（全文＋2 图）与 008（正文＋5 图，2 张来自缓存、3 张公开下载）；其余 9 条纯图帖没在电脑微信里打开过、缓存里没有，仍列为「需人工（验证墙）」。正文判断不变。
- **测试**：新增 `tests/test_v151_cache_video.py`（现造的 Chromium blockfile 缓存、验证墙补读与图片计数、话术扫描、ffmpeg/yt-dlp 查找、yt-dlp 不带 cookie、分段转写、B 站本机转写降级与 CC 优先、视频文件/其他视频链接）。

## v1.5.0（执行卡精简到 9 行；各类微信消息都有明确去向；只认自己发给自己的导出）

- **执行卡按提示词最佳实践重写**：`references/daily-run-prompt.md` 从约 60 行缩到 9 行，只放每天变化的东西（日期、zip、数据目录）、一个「先读 SKILL.md 的『每日流程』」的指针和要交付什么，并说明为什么（意思常在图里，所以要真看图；原文只留本机）。流程、命令、看图门槛、写法和红线全部移进 `SKILL.md`「每日流程」，可在任何客户端、没有前后文的新对话里单独使用；关卡仍由脚本把守（`--strict`、`image_unviewed`、3 轮上限）。22:00 弹窗/剪贴板、`print-daily-prompt` 输出同一张卡。
- **只认自己发给自己的导出**：自动选 zip（`print-daily-prompt` 与 22:00 提醒）只挑所有顶层消息同一个发送者的导出；`ingest-zip` / `run-daily` 收到和别人的聊天会拒收（`--allow-other-chat` 才放行）。修复 12-09 提醒把与他人的「图片和视频」聊天自动填进执行卡。
- **各类消息载体**（WeChatBridge txt 实测）：
  - `[链接] 标题`（导出没带网址）不再被当成「用户原文」随笔，改为 `需人工（导出无网址）`，附标题与时间，方便在微信里找到。历史存档里共 25 条这样被误记。
  - `[聊天记录]` 合并转发：缩进的整段收成一条「合并转发聊天记录」（全文已读），不再拆成多条随笔、把别人的话记成用户原文。
  - `[视频号] 标题 网址`（`weixin.qq.com/sph/`）→ 视频号，不再多出一条随笔；`[小程序]` → `需人工（App内页）`；`[语音]` → `需人工（语音）`；位置/名片/音乐等 → `需人工（…）`；`[握手]`、`[动画表情]` 等表情不成条。
  - 微信搜一搜/问一问跳转页（`search.weixin.qq.com`）→ `需人工（微信内页）`；QQ 邮箱等需登录页 → `需人工（需登录）`；小红书单独成类。
  - 附件文件：TXT/MD 直接读，EPUB/Word 用标准库抽文字，PDF 用 pypdf 或 pdftotext（有就用）；很长的标 `已读节选`（全文在 evidence/text.txt）。zip 里没有原件 → `无法访问`。
  - 聊天里的视频文件：有 ffmpeg 时均匀抽 8 帧 → `待看图`（不听声音，如实写明）；没有 ffmpeg → `需人工（视频文件）`。
  - 纯图帖（小绿书，`t=pages/image_detail`）分享链接不带签名，微信只返回验证页：仍标 `需人工（验证墙）`、不绕过。12-09 实测 10 条全部是验证页（v1.5.1 起先从本机微信缓存补读）。
- **验收（12-09 真实批次）**：豆包工作 CLI 在全新会话里只拿到 9 行执行卡，自己读 SKILL.md、跑完 run-daily → 看图 → 写正文 → `finish-daily --strict` 通过（约 30 分钟；577 张图另由 3 个并行看图会话分担）。90 条：全文已读 53、用户原文 9、已看画面 4、重复 10（同 12-03 至 12-08 的条目）、需人工 14（验证墙 11，其中纯图帖 10；微信内页 1；导出无网址 1；App内页 1）；未读 0。
- **测试**：新增 `tests/test_v150_carriers.py`（虚构 WeChatBridge 文本覆盖上述每种消息、自发自收判定、文件/EPUB/视频抽帧）。

## v1.4.0（多模态落地：图片自动下载＋看图硬门槛；验证墙/App内页单列不算未读；大批量并行）

- **图片不再只是链接**：`run-daily` 把公众号正文图、图片消息（`picture_page_info_list`）、纯图帖和聊天贴图全部落到本地（`archive/<日期>/evidence/<ID>/images/imgNN.*`，并行下载，过小的分隔线/表情不计，多图另出 `contact-sheet.jpg` 总览）。
- **看图硬门槛**：新增 `pending-views`（列出待看图片）与 `record-view`（逐张 `--file`／整组 `--batch`／批量 `--json` 记画面描述，拒绝「未看/略」类占位）。`validate-daily --strict` / `finish-daily` 新规则 `image_unviewed`：有任何一张下载到的图没记录就不通过。正文少于 200 字、图片消息、纯图帖、贴图 → 逐张；长文配图 → 一句整组说明。
- **状态分类单一信源**：新增 `待看图`／`已看画面`／`需人工（验证墙）`／`需人工（App内页）`／`需人工（视频号）`／`内容已删除`。「今日材料」改由脚本按抽取状态生成，`run-daily`（日报已存在时只重算非正文、正文原样保留）、`record-view`、`finish-daily` 自动重算覆盖，Agent 不再手写标签（修复 12-08 把验证墙、App 内页、重复条目误记为「未读」）。需人工、重复、内容已删除不算未读，单列并附原链接。
- **验证墙只识别、不绕过**：微信「环境异常 / 去验证」页（多因分享链接缺 `chksm`）识别为 `需人工（验证墙）`，并附原链接；脚本不伪造签名、不改客户端标识、不自动点验证。带签名却被拦的（多是访问过快）本轮末尾串行慢速补抓一次。实测（12-09）：普通抓取、去掉分享参数的规范链接、全新浏览器档无头打开，均仍是验证页，故不提供自动兜底。
- **文字页解析**：微信「文字页」（appmsg_type 10002）正文在 `cgiDataNew.text_page_info.content`，已解析并加回归测试（12-08 的 021、024 曾被误判为只有标题）。
- **App 内页识别**：`think.klv5qu.com` 等蚂蚁财富/支付宝分享页（`appId`+`startMultApp`）归为 `App内页`，不再抓启动页占位图冒充内容。
- **大批量**：网页/公众号并行抓取（`fetch_workers`，默认 4；`--workers` 可调），B 站与附件串行；单条失败隔离、预算用尽可续跑不变。`run-daily --force` 可对旧日期全部重抽（回归用）。
- **贴图定位**：导出把图放在子目录时按文件名在解压目录里找；聊天里有图片标记但 zip 里没有该图 → `无法访问` 并说明原因，不再笼统写「未读全文」。
- **结果摘要/弹窗**：多一行「未读 N 条；需你手动打开 M 条（不算未读）；已看图 K 张」。
- **回归（12-08 真实批次的本机副本，65 条）**：`run-daily --force` 15 秒跑完（并行抓取＋下载 410 张图）；豆包工作 CLI 按执行卡用看图工具看完 32 条、410 张（47 张总览图＋6 张单张，约 15 分钟），`finish-daily` 严格验收通过。终态：用户原文 21、全文已读 31、已看画面 1、需人工（验证墙）9、需人工（App内页）2、重复 1（同 12-03 的条目）；未读 0。测试 266 项（Windows 全跑；Linux 上 34 项 Windows 专属跳过）。
- **修复**：三份金标准示例的分隔线 `---` 与「## 以下为非正文信息」粘成一行（v1.3.2 引入），导致严格校验把今日材料当正文；同步修正 v1.3.1/v1.3.2 后过期的 10 项测试。

## v1.3.0（结果弹窗三选项：不点不关，路径可复制）

- **结果窗不自动消失**：`scripts/show-result.ps1` 改为自绘 WinForms `ShowDialog` 模态窗，不设倒计时、不自动关闭；`finish-daily` 仍后台拉起，不阻塞 Agent。
- **三个选项**：默认「查看今日日报」（用默认程序打开 md）；「打开所在文件夹并复制路径」（Explorer `/select` + 剪贴板）；「今天先不看」（只关本次窗口，不是从此关闭结果弹窗）。
- **人类入口路径优先**：展示与复制优先用成果夹下的 `每日日报\YYYY-MM-DD.md`（目录连接可用时），不再优先抄数据根里的 `daily\` 或旧 C 盘路径。
- **接口兼容**：`-PrintMessage` / `-NoOpen` / `-FailPath` 仍可用；摘要 JSON 增 `data_root`。
- **测试与文档**：新增 `tests/test_v130_result_popup.py`；SKILL / README / daily-loop / adapters / 安装说明同步三选项文案。

## v1.2.0（完整执行卡：提示词自包含，多模态规则写进 Skill）

- **单一信源在 Skill**：多模态补充要求（看图不只做 OCR、链接抓正文、B 站先用自带字幕、无字幕视频用本机 SenseVoice-Small 转写、没读到的条目如实写入「今日材料」、无论成败都要弹窗）直接写进 `SKILL.md` 与 `references/carrier-workflows.md`，不再让用户每次手工补四句。
- **每日执行卡**：新增模板 `references/daily-run-prompt.md` 与命令 `powanjuan.py print-daily-prompt`。22:00 弹窗和 `-PrintPrompt` 输出同一份完整 run card（尽量自动填入 Skill 目录、数据根目录、今天日期、当天 WeChatBridge zip），明确要读哪份 Skill、怎么分析、成果落到哪个文件夹。人的触发口令仍可以是「破万卷：这是今天的聊天记录」，但剪贴板里给 Agent 的不再是两行短句。
- **失败也弹窗**：`finish-daily --give-up` 在修改 3 轮仍不通过时弹出系统窗「破万卷·今日结果（未通过）」，告知卡在哪条规则，不硬交。
- **接入层与文档**：`adapters/`、仓库/包内 README、安装说明、预览页同步：用户只需附上 zip 或点确定复制执行卡，不必记住长交接词。
- **测试**：提醒脚本不再断言两行短句；新增执行卡生成、占位符、`--give-up` 与多模态落盘断言。

## v1.1.0（跨 Agent 满血版：冻结写法标准，任何 Agent 同格式同质量）

- **写法标准冻结**：新增 `references/coach-writing-standard.md`，把已验收的「个人认知教练」日报写法定成唯一标准——先亮判断（优先用使用者自己写给自己的话）→ 落到当天真实决定 → 连到长期成长 → 结尾只有一个「小动作：……」；≤400 字，正文无标题、计数、链接、清单。
- **金标准与反例（全部虚构）**：`references/gold/` 三份金标准日报＋对应虚构聊天输入（工作取舍、投资纪律、备考与状态）；`references/counter/` 四份反例（新闻流水账、占位稿、堆标题计数、泛泛说教）。
- **硬性验收 `validate-daily --strict`**：在原禁用语句之外新增 `bullet_digest`、`heading_in_body`、`url_in_body`、`path_in_body`、`digest_phrase`、`too_short`、`lead_takeaway`、`user_anchor`、`missing_action`/`too_many_actions`、`missing_materials`、`legacy_format`；只报规则名/提示/序号，不回显原文。不加 `--strict` 时行为与 v1.0.0 完全一致。
- **`finish-daily` 收尾命令**：严格验收通过 → 写结果摘要 → 弹一次「破万卷·今日结果」系统窗；不通过退出码 2、不弹窗，给出 `violations` 供 Agent 改写（写→验→改闭环，最多 3 轮）。
- **跨平台弹窗**：Windows 后台拉起 `show-result.ps1`（不阻塞 Agent）；macOS `osascript`；Linux `notify-send`；无桌面时 `popup.method=stdout` 返回同一份文案。`POWANJUAN_POPUP` 可强制方式。`run-daily --notify` 在非 Windows 上也改走同一套。
- **跨 Agent 接入层**：新增 `adapters/`（Grok Bot、豆包工作 CLI 交接提示词、Workbuddy 尽力适配、通用 Agent 系统提示词），全部指向同一份 `SKILL.md`、同一份写法标准和同一个校验器。`SKILL.md` 新增「v1.1.0 跨 Agent 统一交付（强制）」五步。
- **`writing_brief`** 增加 `standard_file`、`gold_examples`、`finish_command`。
- **隐私清理**：移除仓库根目录两份私人随手记（`11-30水一篇`、`需求草稿.txt`）；新增密钥/手机号/微信号/虚构链接守卫测试。B站 CDP 组件（`bili_cc.py`、`edge-debug-helper`）本版未改动，组件版本保持 1.0.0。
- **测试**：原 201 项全部保留并在 Linux CI 上也能通过（两项 Windows 专属断言改为在测试里模拟平台）；新增 32 项，共 233 项。
- **小修**：`migrate-config` 现在会为 `init` 写入的 `archive_dir: null` 补上 `--archive-dir`（`""`/`false` 仍表示显式禁用，不改）。

## v1.0.0（相对 v0.2.3 · 可日常干活）

- **第7轮·22:00 只弹一次、投喂提示词补足信息（t56u）**：22:00 提醒原先会连弹两个窗口（「今日投喂」后再弹「投喂提示词已复制」）。现只保留第一个弹窗：正文最前给出两行投喂提示词，点确定后复制到剪贴板，不再弹出第二窗（剪贴板失败也不再弹窗）。投喂提示词为两行：「破万卷：这是今天的聊天记录」＋「（请附上今天的微信聊天导出 zip；没有新内容可以直接略过。）」。分析完成后的结果弹窗（show-result.ps1 / run-daily --notify）不在 22:00 提醒路径上，本轮未关闭。

- **B站 CC 字幕落地**：新增 `scripts/bili_cc.py`（纯标准库）。固定走 CDP 内存取登录态（默认连主 Edge 调试端口 9222；专用 Edge 档 headless 仅作已登录时的兜底，`Network.getCookies`），**不走 yt-dlp cookie 解密**（本机实测 Edge 独占锁、Edge/Chrome v20 应用绑定加密均不可行）。字幕配方 view→cid→player/v2→subtitles；UP主 CC（lan 非 `ai-`）优先，降级链 CC→登录态 AI 字幕→本地 ASR（`--asr-cmd` 若可用）→标「无字幕」，每条记录实际级别，绝不静默失败。cookie 值绝不写入文件/日志/仓库/对话，异常文本脱敏，输出前再做一次零泄漏保险。子命令 `fetch`/`login`/`check`/`detect`；`detect` 识别 Edge/Chrome 锁库与 v20 加密并给明确提示。自实现最小 RFC6455 WebSocket 客户端（ws:// 文本帧），无第三方依赖。
- **第2轮·方案B为默认（主 Edge CDP）**：`fetch`/`check`/`detect` 与 `run-daily` 默认连 `127.0.0.1:9222`（`--connect-port`/`bili.connect_port` 可配置，0=禁用；`migrate-config` 对未设置值补 9222）。连不上→可见提示运行助手；方案A专用档**仅当目录已存在且已登录**才 headless 兜底，不新建档；全不行→该条标「需B站登录/需开启Edge调试端口」，降级链继续，标记进抽取记录、日志与 `state/failures-<date>.json` 的 `todo` 待办清单（`status`/`doctor` 可见），重跑可补 CC。
- **第2轮·一键助手**：新增 `scripts/edge-debug-helper.ps1`（+`.cmd` 双击入口）。探测 9222→明确告知需重启 Edge（会关闭所有 Edge 窗口、标签可恢复）→**必须 Y/N 确认或 -Force**→只 CloseMainWindow 正常关窗并等待（绝不强杀；超时提示手动关，含启动增强指引）→以同一真实档案带 `--remote-debugging-port=9222 --restore-last-session` 重启→轮询端口如实报告。实测 Edge 158 有头模式静默忽略默认档调试开关（msedge.dll 内含限制字符串＋同基座 Chromium 158 有头实测），助手自动建 junction（`%LOCALAPPDATA%\PoWanJuan\edge-debug-profile`→真实档案，零复制、无需管理员）绕过。`-CheckOnly` 只探测、`-CreateShortcut` 建桌面「Edge（破万卷调试）」快捷方式、`-WhatIf` 干跑、`-Port` 换端口、`-UserDataDir`/`-NoJunction` 高级复核。
- **第2轮·22:00 提醒接入端口检测**：`windows-reminder.ps1` 弹窗前探测 9222，不可用则文案明示「今天 B站 CC 因 Edge 未开调试端口而降级（AI字幕→本地ASR→无字幕），运行 edge-debug-helper.ps1」，其余流程照常；新增 `-PortCheckOnly`（JSON）与 `-PrintMessage`（完整文案）供检测与测试。
- **第3轮·聊天落盘存档与消息级去重**：新增 `scripts/chat_archive.py`（纯标准库）。ingest-zip **先落盘存档再拆条**：存档在仓库外（CLI `--archive-dir` ＞ `config.archive_dir`（`""`=禁用）＞ 每用户默认文件 `%LOCALAPPDATA%\PoWanJuan\archive-dir.txt`；产品默认路径不写死仓库），布局＝原始zip（`原名__sha8`）/聊天记录（智能重命名）/附件（内容 SHA-256 去重）/四个元文件。消息键＝发送者＋时间戳（源最细精度）＋规范化内容（零宽/全半角空白/附件尾序号规范化）＋同导出出现序号：重叠导出只写新消息、全重复标 `all duplicate`、同 zip SHA 标「已存在，跳过」；同内容不同时间不算重复。智能重命名《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》.ext（同范围异内容 -2/-3；未解析保留原名标「时间未解析」；缺年份按 zip 名推断并标注）。`_存档索引.md` 含文件表、合并覆盖/gap/overlap、最近 15 条入档记录。新增 `archive-zip`/`archive-backfill`（文件名时间升序、幂等、报告只含计数/文件名/时间范围/哈希前缀）/`archive-index`；`migrate-config` 补 `archive_dir`；源目录只读只复制。
- **第3轮·粘贴路径输入**：`ingest-zip`/`run-daily`/`archive-zip` 的 `--zip` 接受使用者直接粘贴的路径（带/不带英文或中文引号、含中文与空格），自动清洗校验；不存在/非 zip/损坏给明确报错。`parse_messages` 时间行适配真实导出格式（`YYYY年M月D日 HH:MM`、`YYYY/M/D HH:MM:SS`、`M月D日 HH:MM`）并识别「发送者行＋时间行＋消息体」块结构，发送者行不再混入正文。
- **第3轮·VCaption/SRT 用户导出字幕（零登录输入源）**：`bili_cc.py fetch --user-export "<.md/.srt>"` 显式贴时**最优先且不取 cookie**（离线可用，匿名 view 不可用时用导出自带标题）；`--user-export-fallback` 排 CC/AI（需登录）之后、本地 ASR 之前；`config.bili.user_exports` 可按 BV 号映射导出路径供 run-daily 兜底。支持 VCaption md（MM:SS/HH:MM:SS＋章节）与标准 SRT；格式不识别/扩展名不支持明确报错；结果标 `subtitle_source=用户导出(VCaption/SRT)`；`need_login_subtitle` 透出到 attempts。降级链更新为 CC→登录态 AI→用户导出兜底→本地 ASR→无字幕。
- **第3轮·测试**：新增 `test_chat_archive.py` 38 例（路径清洗/重命名/消息级去重/附件哈希/索引/补录幂等/源只读/防 zip-slip/run-daily 衔接，全合成夹具）与 `test_bili_cc.py` UserExportTests 9 例（md/srt 解析、显式优先零登录、兜底位、格式报错、need_login_subtitle 透出）；全量 136 项。既有测试 setUp 密闭化（存档指向临时目录，不污染真实存档）。
- **第4轮·edge-debug-helper 修复（t53u 根因：启动增强/后台残留＋junction 后置＋无日志无 pause）**：`edge-debug-helper.ps1`（+`.cmd`）重写——① 全程时间戳日志 `%LOCALAPPDATA%\PoWanJuan\edge-debug-helper.log`（参数/探测/进程数与有无窗口/确认问答/关闭与结束进程 PID/junction/启动命令行/端口轮询/退出码与失败归因；不记 cookie/令牌/页面标题，个人路径以 `%LOCALAPPDATA%` 写法）；② junction **先于关闭流程**创建（后面失败也留下可复用联接）；③ 残留进程列出（PID/有无窗口/命令行摘要）后**再问一次 Y/N**，Y 才仅对「无窗口且映像路径=本机 Edge」的 msedge 用 `Stop-Process -Id`（抽成可测纯函数 `Select-EdgeKillable`；有窗口绝不强杀、非 msedge 尤其豆包 doubao*/DoubaoWork 绝不触碰、不用 taskkill/不结束进程树；结束前逐个复核），结束后立刻带参启动＋最多 10s 确认旧进程退出并记录被抢先拉起的实例；④ 端口最多轮询 **20s**，失败给出原因分类（残留进程/被合并进已有实例/档案被占用/未知）＋下一步；⑤ 交互退出前停住等按键（新增 `-NoPause`，`.cmd` 加 `pause` 并回传退出码）；⑥ **启动增强/后台运行只读诊断**（Run 键 `MicrosoftEdgeAutoLaunch_…--no-startup-window`/无窗口后台进程数/Local State `startup_boost`/Preferences `background_mode`），只提示去 `edge://settings/system` 关闭「启动增强」与「关闭 Microsoft Edge 后继续运行后台扩展和应用」，`-CheckOnly` 也打印，**绝不自动改注册表/设置/策略**。不变量保持：无 Y/-Force 绝不关闭重启、`-CheckOnly`/`-WhatIf` 绝不触碰进程。`test_edge_helper.py` 7→18 例（日志无敏感词/junction 先于关闭/残留二次确认/过滤纯函数合成对象 mock/pause/启动增强文案/.cmd pause/Stop-Process 仅 -Id 守卫，绝不真结束进程或重启 Edge），全量 **147 项**。README（根＋包内）排障补「重跑 3 步」与启动增强说明。版本仍 v1.0.0。
- **第5轮·日报新格式（t53u）**：日报＝`# 破万卷日报 <日期>` → `## 今日摘要`＋**正文（≤400字含标点，放最前面，先给「建议读/看什么、为什么」）** → `---` → `## 以下为非正文信息（统计 / 降级 / 来源 / 路径）`。`validate-daily` 以「今日摘要与第一条 --- 之间的正文」为准：>400 报错、空白报错、非正文不计字数；旧格式（无该标题/无分隔线）按旧规则兼容。`run-daily` 自动草稿同此结构（来源链接/统计/降级/路径全部移入非正文）。`parse_messages` 整行裸 URL 沿用所在消息块时间（修复独占一行 URL 的 message_time 为空导致按范围计数漏计）。SKILL/daily-loop/data-and-templates/两份 README/虚构示例日摘同步。
- **第5轮·结果摘要与结果弹窗**：新增 `daily-summary --root R --date D [--agent-seconds N]` 写 `state/summary-<date>.json` 并打印（脚本耗时取 run-<date>.json、可选端到端耗时、本次新消息范围取存档 `_入档记录.jsonl` files[].min/max[全重复/已存在跳过为 null]、新增/重复消息数、文章/图文/视频/随笔计数[只统计 message_time 落在新范围内的条目，遗留计入 excluded_stale]、贴图数取 attachments.new、日报与存档路径）。新增 `scripts/show-result.ps1`：弹「破万卷·今日结果」窗（耗时/范围/四类计数/去重跳过/日报路径），点确定 `Start-Process` 打开完整日报、取消不打开；`-PrintMessage` 只打印不弹窗、`-NoOpen` 确定后不打开；支持 `-SummaryPath` 或 `-Root -Date`。`run-daily --notify` 结束后自动写摘要并调弹窗（默认关闭，仅 Windows，失败不影响流水线）。
- **第5轮·22:00 提醒措辞**：主文案新增「也可以直接把 zip 的路径贴给 Agent」；降级提示改为「先在 edge://settings/system 关掉『启动增强』和『关闭 Edge 后继续运行后台扩展和应用』，再双击 po-wan-juan\scripts\edge-debug-helper.cmd 并输入 Y（会重启 Edge，标签可恢复）；其余流程照常」（skill 相对路径，不写个人绝对路径）。已安装运行时 runtime\daily-reminder.ps1 先备份再同步，计划任务时间与动作不变。
- **第5轮·测试**：新增 `test_daily_summary.py` 22 例（新旧格式校验/草稿结构/daily-summary 计数[遗留排除/全重复与同 zip 重跑 range null/图文载体]/show-result -PrintMessage 文案与静态安全守卫/--notify mock 接线与默认关闭），`test_reminder.py` 降级断言更新为新四步措辞；全量 **169 项**。测试全合成数据，绝不弹窗/重启 Edge/结束进程。版本仍 v1.0.0。
- **第6轮·定位修正（t55u）：个人认知教练，不是新闻摘要**：日报正文＝判断与长进——①先给一两句今天最值得带走的判断；②再讲它与使用者自己（工作、做 Agent 产品与工具、投资、生活状态）的关系、修正或加深了哪个常见认知；③最多一个马上能做的小动作或值得想的问题；④不列文章标题、不堆数字（只可保留一个支撑结论的关键数字），没价值的内容直接不提；⑤转给自己的随笔、情绪图也是信号，可点到、不说教；⑥写人话，有真知灼见。`validate-daily` 对新格式正文增禁用语句检查（`title_marks` 书名号/`count_phrase` 共N条·今日共·新记录/`suggest_read` 建议精读·二选一/`skippable` 可略过·无需处理/`placeholder` 占位），命中即不合格（exit 2，`violations` 只给规则名/提示/字符序号，不回显原文）；旧格式兼容不查、非正文不查、字数规则不变。非正文标题改为「今日材料 / 统计 / 降级 / 来源 / 路径」，新增**今日材料**小节（标题清单、一句话要点、是否值得亲读）。周报同定位：约 1000 字写这一周认知上的变化＋一两个值得持续追的问题＋一篇亲读推荐（为什么对他此刻重要，不是内容摘要）；`week` 输出增 `writing_brief`（规则要点＋画像路径，不含画像内容）。SKILL/daily-loop/data-and-templates/两份 README/公开边界/虚构示例同步。
- **第6轮·用户画像只放本地**：数据目录新增唯一本地画像配置 `profile/coach-profile.json`（schema_version/role_context/focus_areas/priorities/tone/avoid/notes）；`init` 建空白模板、`migrate-config` 对旧目录补建、已存在绝不覆盖；撰写日报/周报前先读，缺失或空白按通用定位写并提示补全。新增 `coach-profile --root R` 子命令：只报告路径/是否已填写/缺哪些字段，不打印内容。`.gitignore` 加 `coach-profile.json` 规则；仓库只放空白模板与虚构示例 `examples/coach-profile-虚构示例.json`；公开边界文档补「用户画像仅本地」。
- **第6轮·无人值守草稿＝占位**：`auto_daily_draft` 不再生成“建议读哪几篇＋书名号标题”正文，改为一行【待撰写】占位（validator 的 placeholder 规则判不合格，保证未定稿不被当成最终日报）；标题清单与一句话要点入「今日材料」，统计/降级/来源/路径照旧。`run-daily` 输出增 `writing_brief` 与 `draft_is_placeholder`；`daily-summary` 增 `body_status`（placeholder/final）；`show-result.ps1` 占位时加一行「正文待 Agent 撰写」。`examples/build_example.py` 生成后自动校验虚构日摘通过新格式检查。
- **第6轮·测试**：新增 `test_coach_daily.py` 28 例（五条禁用规则各一例＋合格样例＋violations 不回显原文＋旧格式兼容＋非正文今日材料不查＋占位草稿判不合格＋auto_daily_draft 无书名号/含占位/材料入非正文＋init/migrate 画像空白模板不覆盖且无个人信息＋coach-profile 不打印内容[含坏 JSON]＋run-daily/week 的 writing_brief 与 draft_is_placeholder 不含画像内容＋示例过新 validator＋仓库无真实画像文件＋文档定位声明守卫）；`test_daily_summary.py` 草稿断言改为占位语义并补 body_status 与弹窗占位行 3 例、`test_run_daily.py` daily_valid 断言更新；全量 **200 项**通过。测试全合成数据与临时目录，不弹窗/不重启 Edge/不结束进程。版本仍 v1.0.0。
- **每日流水线脚本化**：`powanjuan.py run-daily` 一键完成归档→批内＋跨天去重→逐条轻量抽取（文章/B站字幕/随笔/附件登记）→日摘草稿→字数校验。幂等（同 zip 重跑产物不翻倍）、单条失败隔离（`state/failures-<date>.json` 可见）、中断可续（`state/run-<date>.json` 断点，重跑只补未完成项、失败条重试）、单条超时（默认 90s）与总预算（默认 1800s，用尽标 pending 并报告）、每次运行一份可读日志 `logs/run-<date>-<时分秒>.log`（不含 cookie）。日摘只在缺失时生成草稿，不覆盖 Agent 精修稿。
- **自检与状态**：新增 `doctor`（Python/yt-dlp 版本、浏览器锁库/加密、B站登录态、上次运行、失败清单；`--skip-browser` 可跳过浏览器检测）；`status` 增加 version、当天抽取数、上次运行与失败清单；新增 `migrate-config` 补齐旧目录配置（不覆盖已有值）。
- **版本号统一 v1.0.0**：SKILL.md、包内/仓库 README、安装与启动、预览页（index.html / 破万卷.html）标签、脚本 `VERSION` 与 `--version` 全部对齐；预览页流程新增「健壮与自检」一步。
- **文档**：README 新增「B站字幕：登录说明与排障」（第2轮起以方案B为默认：helper 一次性四步、可选桌面快捷方式、方案A兜底、端口被占/重启失败/v20 加密锁库排障表）；SKILL 新增「B站字幕与登录态」专节；daily-loop 参考新增健壮性契约；data-and-templates 目录树补 `logs/`、断点与失败清单、专用档说明。
- **测试**：新增 `test_bili_cc.py`（CC 优先/AI 降级/无字幕/ASR 钩子/prefer=ai/脱敏/无登录模式/WS 帧编解码/检测提示；第2轮增主端口优先/兜底门槛/降级可见/check 提示 9 例）与 `test_run_daily.py`（全量产物/幂等重跑/跨天去重不重抓/失败隔离与重试/预算用尽续跑/只补缺失/doctor 与迁移与 status 字段；第2轮增降级待办可见与迁移默认 9222）；新增 `test_edge_helper.py`（无端口分支/假端点可用/干跑/确认门/安全守卫，绝不真重启 Edge）；`test_reminder.py` 增端口探测与降级文案 3 例；公开页守卫新增版本一致性断言与全仓库 cookie 值扫描（模式运行时拼接，守卫自身不留字面量）。
- **边界不变**：禁改需求草稿、不删历史交付物；只本地提交，不 push、不发布（公开推送需使用者明确同意）。

## 未发布（v0.2.3 · 面向人的提示语与示例改写）

- **每日投喂提示改为一行话**：「破万卷：这是今天的聊天记录」＋当天 zip。SKILL、包内/仓库 README、安装与启动、预览页、`windows-reminder.ps1 -PrintPrompt`、虚构示例全部同步；删除旧的「出阅读卡片＋日摘」长提示与写死的 inbox/cards/daily 路径。
- **存放目录由使用者选定**：安装后在对话里指定一次，Agent 记住即可；可给建议但必须使用者选定后再用。脚本 `--root` 必填，提醒脚本不再回退到写死的用户主目录。
- **日摘模板删除旧字段**：不再含「与你何干」「地图未就绪」「与知识地图的关系」；`validate-daily` 只校验 ≤400 字，移除 `--require-sections` 与三要素强制。
- **移除知识地图概念**：删除三份 knowledge-map 参考文件，`init` 不再建立知识地图；SKILL/参考文档/公开边界同步改写。
- 预览页（index.html / 破万卷.html）日摘演示改为短而清楚的正文，安装步骤改为「选定存放目录并启动」，首次指令改为启动＋一行投喂。
- 自动测试同步：提醒提示词断言改为一行话＋zip 且不含路径/旧字段；初始化断言不建知识地图；日摘校验只校字数；技能扫描新增「知识地图/与你何干/地图未就绪」禁用。

## 未发布（v0.2.2 · 摄入与多模态流水线落地）

- 新增 `ingest-zip`：每日投喂 zip 归档到当天专用文件夹、安全解压（防 zip-slip）、文字原样落盘、按消息头/时间行/裸 URL 拆条生成 `state/items-<date>.jsonl`，按 zip SHA-256 跳过重复投喂；混合消息拆为链接＋随笔，未引用附件（书/嵌套 zip）登记为文件条目。
- 新增 `scripts/fetch_article.py`（标准库）：公众号/网页轻量抽取，提取标题、正文与图链，`--images` 下载图片供宿主识图；网络失败如实返回。
- SKILL 每日处理要点与本地工具节同步上述命令；自动测试增至 48 项（含 ingest-zip 归档/拆条/防越界/重复跳过/混合消息 6 项与 fetch_article 解析 2 项）。
- 真实端到端（两份只读材料复制后摄入）验证：批内＋跨天去重、图文识图、PDF/EPUB 范围抽取、日摘 ≤400 字校验通过；墙钟耗时与证据见内部里程碑目录（不进仓库）。

## 未发布（v0.2.1 · 去卡片与固定流水线返工）

- **从 Skill 中移除「阅读卡片」概念**：删除卡片模板，`init` 不再建立相应目录；单篇处理改为轻量抽取（机器可读文本＋证据＋状态），向用户只交付几句短结论。
- **中间产出收敛为四类**：原始投喂归档（每天 zip 的当天专用本地文件夹，永不进公开仓库）、逐条抽取结果（`memory/extracts/YYYY-MM-DD/<条目ID>.json`）、每日 400 字日摘、每周 1000 字周总结。面向人的输出只有日摘和周总结。
- **固定流水线**：先去重（批内＋跨天）→ 按载体分给 5–10 个并行子 Agent → 每条只做轻量抽取 → 合并一步写 ≤400 字日摘 → 校验通过即交付并立即结束。一天约 100 条硬指标 30–60 分钟。
- 每日循环契约写明旧流程三条慢因（同一会话串行逐条出交付物、每条长篇精修、交卷后空转到超时）及对应解法；不再保留「先挑少量深读再慢慢写」的步骤。
- 新增逐条抽取 JSON 契约（data-and-templates）；提醒提示词同步改为固定流水线表述。
- 自动测试从 38 项增加到 40 项：新增「技能内不得出现卡片概念」扫描与固定流水线/速度声明检查；初始化测试改为断言不建卡片目录。
- 旧试验目录中已存在的历史交付物不删除，只是从现在起不再生产。

## 未发布（v0.2.0 · 产品闭环脚手架）

- 产品主路径改为每日循环：明确说「启动每天破万卷」选择加入 → 每天 22:00 提醒投喂微信导出 zip → 硬性去重（批内＋跨天）→ 多模态消化（识图、视频号/Bilibili/其他视频字幕，5–10 个子 Agent 并行，目标 30–60 分钟）→ 人类只读 ≤400 字日摘。
- 三层落盘：完整消化知识写入 `memory/digest-YYYY-MM-DD.md`；原始产出归档到 `archive/`（子 Agent 报告、字幕、关键帧、OCR 文本）；阅读卡片与清单降为内部档案，不再逐条推送。
- 新增 `start-daily` / `stop-daily`：选择加入与退出只写本地配置，不创建系统任务、不删除数据；`status` 报告循环状态。
- `init` 增建 `archive/` 目录，`config.json` 新增 `feed_format` 与 `daily_loop` 字段；仍不覆盖已有文件。
- 周总结口径明确为约 1000 字（目标 900–1100）＋唯一亲读推荐，宁缺毋滥。
- 新增 `references/daily-loop.md`（每日循环操作契约）与包内 `README.md`；`carrier-workflows.md` 增加视频号与其他视频流程、Bilibili CC 字幕途径与识图证据落盘要求。
- Windows 提醒提示词改为 zip 投喂流程（含去重、记忆/档案路径与周总结）；默认时间仍为每天 22:00。
- 新增 `docs/安装与启动.md`、虚构示例 `examples/`（投喂 zip＋日摘，可复现生成）与打包脚本 `tools/build_skill_zip.py`。
- 自动测试从 29 项增加到 38 项：新增选择加入/退出、初始化档案目录、技能新主路径声明、每日循环契约、虚构示例存在性检查；术语扫描跳过字节码缓存。
- 公开页 `index.html` 本轮未改动，仍为 v0.1.0；未向远端推送任何改动。

## 未发布（v0.2 · 按载体阅读）

- 合入按载体阅读的新版流程：公众号纯文/图文/贴图、B站与 YouTube 视频、PDF/EPUB 书籍、个人随笔逐条出阅读卡片；一天的聊天记录可做一次“出卡＋日摘”的批量处理。
- 知识地图及其访谈改为可选步骤；没有地图时卡片和日摘写“地图未就绪”，不编造“与你何干”。
- `init` 现在建立一份“待确认”的空白知识地图和 `cards/` 目录，不覆盖已有文件。
- 新增 `dedupe-items`：按链接、文字或附件路径做条目级去重，默认只检查不写入。
- `validate-daily` 新增 `--require-sections`：校验日摘三要素，缺失时退出码为 3。
- Windows 提醒脚本新增 `-PrintPrompt`；弹窗复制的投喂提示词改为“出阅读卡片＋日摘”流程，默认时间仍为每天 22:00。
- 自动测试从 14 项增加到 28 项，新增技能树完整性、内部术语扫描和提醒提示词检查。
- 批量处理的对话交付补一条边界：对话里只展示 400 字内日摘正文和文件位置，卡片与清单只落盘、不逐张推送；用户点名要看某张卡片时再单独给出。
- 投喂提示词同步写明“卡片只落盘，在对话里不逐张推送”。
- 自动测试增加到 29 项，新增技能对对话交付边界的声明检查，提醒提示词检查加入“不逐张推送”。

## v0.1.0 · 2026-11-22

- 发布首个脱敏公开演示与完整 Skill 源码。
- 公开页明确标注虚构数据，不包含真实聊天、个人档案、评测集或知识库。
- 移除外部字体服务，页面可独立托管于 GitHub Pages。
- 增加 GitHub 源码入口、Skill 获取路径、首次使用指令和公开边界说明。
- 增加本地脚本与公开网站的自动化回归测试。
