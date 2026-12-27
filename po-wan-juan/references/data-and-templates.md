# 数据与输出模板

## 目录

```text
<数据目录>/
├── config.json                 # 时区、周规则、提醒配置、投喂格式、每日循环与档案确认状态
├── profile/
│   ├── coach-profile.json     # 第6轮：本地画像配置（init 建空白模板，已存在绝不覆盖；绝不进公开仓库）
│   ├── self.md                # 用户确认的角色、经历、现实约束
│   ├── goals.md               # 90天目标与长期主题
│   ├── preferences.md         # 已确认的输出与阅读偏好
│   ├── evaluation.jsonl       # 好坏反馈评测集，一行一个 JSON
│   └── revisions.jsonl        # 核心档案的修改与回滚记录
├── inbox/                     # 原始投喂归档（当天专用文件夹），不在这里写结论
│   ├── YYYY-MM-DD.md          # 解压后的文字记录（原样）
│   └── YYYY-MM-DD/            # 当天专用：投喂 zip 原件、解压件、附件；只留本机，永不进公开仓库
├── notes/                     # 每日完整清单、去重结果与耗时
├── daily/                     # 人类可见：每日400字内日摘与来源
├── weekly/                    # 人类可见：ISO周约1000字总结与唯一亲读推荐
├── memory/                    # Agent 记忆
│   ├── extracts/YYYY-MM-DD/   # 逐条抽取结果 <条目ID>.json（机器可读，供 Agent 使用）
│   ├── digest-YYYY-MM-DD.md   # 完整消化知识
│   └── candidates-YYYY-MM-DD.md # 成长候选
├── archive/                   # 原始产出档案
│   └── YYYY-MM-DD/
│       ├── agents/            # 各子 Agent 原始报告
│       └── evidence/          # 字幕稿、关键帧、OCR 文本；文件名含条目ID
├── state/                     # ingest-log.jsonl、item-log.jsonl、items-YYYY-MM-DD.jsonl；run-<date>.json 断点、failures-<date>.json 失败清单
├── logs/                      # run-daily 每次运行一份可读日志（步骤、耗时、每条结果；不含 cookie）
└── runtime/                   # Windows提醒脚本副本；bili-edge-profile 专用Edge档（浏览器自身加密存储，工具不导出）
```

边界：**人类可见层**只有 `daily/` 与 `weekly/`；**记忆层** `memory/` 供 Agent 后续使用；**档案层** `inbox/`、`notes/`、`archive/` 供人类回溯，不主动推送。中间产出只有四类：原始投喂归档、逐条抽取结果、每日 400 字日摘、每周 1000 字周总结。个人数据不得写回 Skill 安装目录。初始化脚本不得覆盖已有个人文件。

## 原始记录与索引

原文尽量原样保存。`notes/YYYY-MM-DD.md` 为每条记录建立索引：

| 字段 | 含义 |
|---|---|
| id | `YYYYMMDD-###`，同日稳定且唯一 |
| type | 文字、链接、图片、视频、用户感悟 |
| title | 原标题；无标题时写中性描述 |
| source | 原始 URL、附件相对路径或“用户输入” |
| read_status | 全文已读、仅摘要、无法访问、重复、略过、用户原文 |
| evidence | 支持结论的原文位置或简短引文 |
| relation | 与哪个90天目标、长期主题或历史记录相关 |
| decision | 完整抽取、留档、略过及一句理由 |

原始记录 ID 与外部 URL 都要保留。只有二手转述时，结论必须指向实际读到的来源，不得把未读原文列为证据。

## 条目清单与条目级去重

一次处理多条记录时，先为每个可提取条目分配唯一 ID，再写成 JSONL（一行一个 JSON 对象）交给 `dedupe-items`：

```json
{"id": "W-A01", "type": "article", "url": "https://example.com/article"}
{"id": "W-N01", "type": "note", "text": "用户本人写下的一段话"}
{"id": "W-I01", "type": "image", "path": "附件/2026-11-25/a.jpg"}
```

- 判重规则：同一 URL（忽略域名大小写与锚点）、去除空白后相同的文字、同一附件路径只算一条；三类内容都没有的条目保留，不参与去重。
- 默认只检查、不写入。加 `--root <数据目录>` 会读取 `state/item-log.jsonl` 与历史批次比对；再加 `--commit` 才把首次出现的条目写入日志。
- 重复条目保留索引并指向首次出现的 ID，不重复抽取。

## 逐条抽取契约 memory/extracts/YYYY-MM-DD/<条目ID>.json

每条唯一条目一个 JSON 对象，机器可读，供 Agent 记忆使用：

```json
{
  "id": "20261128-003",
  "date": "2026-11-28",
  "type": "article",
  "carrier": "公众号图文",
  "title": "原标题或中性描述",
  "source": "https://example.com/article",
  "message_time": "2026-11-28 09:15",
  "status": "全文已读",
  "tool": "实际使用的工具/命令/途径",
  "text": "抽取到的机器可读正文/字幕/OCR文本",
  "evidence": ["小节/页码/时间戳/图片序号 + 短引文或定位"],
  "evidence_files": ["archive/2026-11-28/evidence/20261128-003-img1.txt"],
  "limits": "未看画面/仅摘要等限制；无则空",
  "extracted_at": "ISO时间"
}
```

- `status` 只能如实取：全文已读 / 已看画面 / 仅摘要 / 未读全文 / 无法访问 / 重复 / 用户原文，可组合并附范围。
- `text` 是抽取到的原文文本，不是改写后的摘要；摘要与判断放 `memory/digest`。
- 不编造与用户目标、职业或处境的关联；没有依据就不写关联。

## config.json

```json
{
  "schema_version": 1,
  "display_name": "破万卷",
  "timezone": "Asia/Shanghai",
  "week_convention": "ISO-8601",
  "daily_reminder": "22:00",
  "weekly_review": "Sunday 22:15",
  "feed_format": "zip",
  "daily_loop": {
    "enabled": false,
    "started_at": null,
    "stopped_at": null,
    "reminder_time": "22:00",
    "reminder_channel": null
  },
  "profile_confirmed": false,
  "profile_confirmed_at": null,
  "archive_dir": null
}
```

时区应是用户真实 IANA 时区；不知道时使用 `local`，不要猜测。`daily_loop.enabled` 只由 `start-daily` / `stop-daily` 改写，代表用户明确的选择加入；`reminder_channel` 只是意向记录（host / windows-native / none），不代表提醒已安装。`archive_dir`（第3轮）是聊天落盘存档目录（仓库外）：`null`/缺失＝读每用户默认文件 `%LOCALAPPDATA%\PoWanJuan\archive-dir.txt`；`""` 或 `false`＝禁用落盘存档；`migrate-config` 会把默认文件里的目录补进来。B站用户导出兜底可另配 `bili.user_exports`（BV 号→导出文件路径映射）。

## 聊天落盘存档目录（第3轮，仓库外）

```text
<存档目录>/                     # config.archive_dir 或每用户默认文件指定；绝不进公开仓库
├── 原始zip/<原名>__<sha8>.zip  # 原件留底
├── 聊天记录/《YYYY-MM-DD HHMM~YYYY-MM-DD HHMM》.txt|.md
│                               # 智能重命名：实际消息最早～最晚时间；同范围异内容 -2/-3；
│                               # 未解析保留原名标「时间未解析」；缺年份按zip名推断并标注
├── 附件/                       # 内容 SHA-256 去重；重名不同内容加 __sha8
├── _消息键库.jsonl             # {k键哈希,t时间,n出现序号,z来源zip}；不含正文
├── _附件库.jsonl               # {h哈希,name,z,at}
├── _入档记录.jsonl             # 每次入档的计数/文件名/时间范围/哈希前缀
└── _存档索引.md                # 文件表＋合并覆盖/gap/overlap＋最近15条入档记录
```

消息级去重键＝发送者规范化＋时间戳（源最细精度）＋规范化内容（去零宽、统一全半角空白、附件尾序号规范化）＋同导出出现序号；同内容不同时间不算重复。重叠导出只写新消息（文件名只覆盖新消息范围）；全重复标 `all duplicate`；同 zip SHA-256 标「已存在，跳过」。源目录只读只复制。

## 投喂 zip 与档案层

每日投喂是一个微信聊天导出 zip。接收后：

```text
inbox/YYYY-MM-DD/               # 当天专用文件夹，只留本机
├── <原始导出>.zip              # 原件，记录 SHA-256
├── 解压/                      # 解压件（文字记录另原样归档到 inbox/YYYY-MM-DD.md）
└── 附件/                      # 图片、视频、文件
archive/YYYY-MM-DD/
├── agents/<角色>.md           # 各子 Agent 原始报告
└── evidence/                  # 字幕稿、关键帧、OCR 文本；文件名含条目ID
```

`notes/YYYY-MM-DD.md` 除条目索引外，还记录：去重结果（总数/唯一数/重复数/重复指向）、开始与结束墙钟时间、各切片完成状态。

## 个人档案写法

`self.md`、`goals.md`、`preferences.md` 使用短条目，每条保留：

```markdown
- 内容：90天内完成一个可公开展示的作品。
  类型：用户明确陈述
  来源：2026-11-19 初始化访谈
  最后确认：2026-11-19
  置信度：高
```

“Agent 假设”只能放入候选区，不与用户确认的事实混写。`preferences.md` 保存可观察规则，例如“先给结论，再给依据”，不要保存“理性、内向、认知高”等空泛标签。

## 评测集 evaluation.jsonl

每行一个 JSON 对象：

```json
{
  "id": "ev-20261119-001",
  "date": "2026-11-19",
  "context": "每日阅读输出",
  "input": "用户指出一条纠正前的原文或任务",
  "preferred": "先说与我90天目标的关系，再列证据",
  "rejected": "泛泛总结文章，没有说明为何值得我读",
  "scope": "每日洞察与每周推荐",
  "source": "用户明确纠正",
  "status": "active"
}
```

一次性要求必须写明具体任务范围。过期或撤回的样本将 `status` 改为 `retired`，不要删除历史。

## 记忆层 digest-YYYY-MM-DD.md

完整消化知识，供 Agent 后续回答使用；不设字数上限，但每条必须有证据定位与状态：

```markdown
# 2026-11-28 · 消化记忆

## 总览
- 输入X条；唯一X条；重复跳过X条（含跨天X条）；完整抽取X条；无法访问X条。
- 开始/结束时间与实际耗时。

## 条目知识
### [条目ID] 标题
- 载体与来源：URL / 附件路径 / 消息时间
- 阅读状态：全文已读 / 已看画面 / 仅摘要 / 未读全文 / 无法访问
- 结论与关键证据：段落/页码/时间戳/图片序号/关键帧路径
- 关联：与哪些历史条目、目标或候选相关
- 限制与反证：仍不能下的结论

## 成长候选
- 指向 memory/candidates-YYYY-MM-DD.md 的条目ID列表
```

记忆层不写回核心档案；候选经用户确认后才按「反馈蒸馏」升级。

## 每日日报 daily/YYYY-MM-DD.md（v1.6 三层）

写法以 `references/coach-writing-standard.md` 为准（第6轮「个人认知教练」写法已删除，「小动作」「今天最值得带走」为禁用写法）。撰写前先读 `profile/coach-profile.json`（主线 `main_lines`、事实纠偏 `facts`）和阶段一笔记汇总 `state/notes-digest-<日期>.md`。

结构固定：`# 破万卷日报 <日期>` → `## 今日摘要`（≤400 字结论，提及材料时写具体标题，不标内部编号）→ `## 今日收获`（8–15 条，合计≤1000 字，每条「对你有什么用」＋末尾〔来源编号〕）→ `## 分类档案`（六类＋读过但不留）→ 分隔线 `---` → `## 以下为非正文信息`＋脚本生成的「今日材料」。

```markdown
# 破万卷日报 2026-11-19

## 今日摘要

〔350–400 字左右结论；材料碰到主线时说清对他意味着什么；不写「行动：」句，不替他布置动作；他自己写下的计划只转述成他的决定〕

## 今日收获

1. 〔具体知识/判断/新信息〕。对你有什么用：〔一句〕。〔006〕
2. ……（8–15 条）

## 分类档案

### 课题
- 〔0xx〕……
### 点子
### 新信息
### 真知灼见
### 时政热点
### 技术突破
### 读过但不留
- 〔0xx〕〔一句具体的不留理由〕

---

## 以下为非正文信息

**今日材料**
- 今日 N 条：全文已读 a、用户原文 b、已看画面 c、无法访问 d、仅摘要 e。
- 未读：〔条目 ID 列表〕（〔一句话原因〕）；无则写“无”。
- 逐条抽取见 memory/extracts/YYYY-MM-DD/；原始聊天与证据见 inbox/ 与 archive/。
```

不要在正文罗列当天所有摘要。详细内容放 `memory/` 与 `notes/`。若当天信息不足，输出少量真话比凑满400字更好。不编造与用户目标、职业或处境的关系。交付前用 `validate-daily` 校验正文（≤400＋禁用语句）。无人值守时 `run-daily` 只生成【待撰写】占位草稿（材料在「今日材料」），Agent 撰写定稿并通过校验后才交付。

## 周总结 weekly/YYYY-Www.md（第6轮同「个人认知教练」定位）

周总结正文约 1000 字（目标 900–1100 字，不含来源链接与模板标题），写**这一周认知上的变化**，不是内容复述：修正/加深了什么常见认知、与使用者自己（工作、做 Agent 产品与工具、投资、生活状态）的关系、一两个值得持续追的问题；不堆标题、不堆数字。撰写前先读 `profile/coach-profile.json`；`week` 命令输出附 `writing_brief`（规则要点＋画像路径，不含画像内容）。外加唯一亲读推荐（说明为什么对他此刻重要，不是内容摘要）：

```markdown
# 2026-W47 · 本周亲读

## 本周认知变化（正文约1000字，写人话、有见地）
〔这一周修正或加深了哪个常见认知：先给判断，再给有证据的展开〕
〔与你自己（工作、做 Agent 产品与工具、投资、生活状态）的关系；来自你本人文字或确认的变化〕
〔仍不能下的结论，防止过度自信〕
〔一两个值得持续追的问题，不提前替用户回答〕

## 本周唯一推荐（为什么对你此刻重要）
- 标题与作者：
- 原始链接：
- 为什么是你、为什么是本周：[对应哪个目标或困惑；时机与不可替代性；不是内容摘要]
- 预计阅读时间：

## 读完只写三句
- 我赞同：
- 我反对：
- 我接下来：
```

推荐应留出原文中的关键论证让用户亲自读，不写“全文精讲”。没有合格文章时，把“本周唯一推荐”改为“本周宁缺毋滥”，说明原因。输入与抽取概况、缺口等统计放正文之后的附注，不进正文叙述。

## 本地画像配置 profile/coach-profile.json（第6轮）

数据目录里**唯一**的本地画像配置，供撰写日报/周报前读取，把判断与使用者本人联系起来：

| 字段 | 含义 |
|---|---|
| schema_version | 模板版本（当前 1） |
| role_context | 一般性身份/职业背景一句话 |
| focus_areas | 数组：工作 / Agent 产品与工具 / 投资 / 身心健康… |
| priorities | 数组：如优先守住身心健康 |
| tone | 如：写人话、有见地、不说教 |
| avoid | 数组：不希望被写进日报的内容（如具体公司名、职业变动细节） |
| notes | 其他说明 |

`init` 时若不存在则写入下面的**空白模板**，`migrate-config` 对旧目录补建；**已存在绝不覆盖**：

```json
{
  "schema_version": 1,
  "role_context": "",
  "focus_areas": [],
  "priorities": [],
  "tone": "",
  "avoid": [],
  "notes": ""
}
```

规则：撰写日报/周报前先读该文件；缺失或空白则按通用定位写并提示用户补全；`coach-profile --root R` 只报告路径与填写状态（不打印内容）；**该文件绝不进入公开仓库**（`.gitignore` 已加规则），仓库只放虚构示例 `examples/coach-profile-虚构示例.json`；画像内容不得写进运行输出 JSON、日志或对话复述。

## 成长候选与修订

候选记忆包含：候选内容、证据 ID、首次/最近出现日期、可能适用范围、相反证据、建议动作。不得直接并入核心档案。

`revisions.jsonl` 至少记录：日期、文件、旧内容、新内容、关联评测样本、用户确认、回滚指向。