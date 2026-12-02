# 数据与输出模板

## 目录

```text
<数据目录>/
├── config.json                 # 时区、周规则、提醒配置、投喂格式、每日循环与档案确认状态
├── profile/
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

## 每日日摘 daily/YYYY-MM-DD.md

分隔线前所有非空白字符（含标题）不得超过400个。短而清楚，说今天最值得知道的几件事即可，**不强制固定小节**：

```markdown
# 2026-11-19 · 日摘

今天投喂的内容里，最值得知道的是〔一条最重要、证据充分的新信息；没有就直说没有〕。〔可再补一两句关键事实或一个需要用户判断的问题，全文控制在 400 字内。〕

---

## 来源
- [1] 记录 `20261119-003`；《标题》；原始 URL。
- [2] 记录 `20261119-017`；用户本人感悟。

## 处理说明
- 共收到X条；唯一X条；完整抽取X条；无法访问X条；耗时X分钟。
- [必要的“仅摘要/未读全文”限制。]
```

不要在正文罗列当天所有摘要。详细内容放 `memory/` 与 `notes/`。若当天信息不足，输出少量真话比凑满400字更好。不编造与用户目标、职业或处境的关系。交付前用 `validate-daily` 校验字数（≤400）。

## 周总结 weekly/YYYY-Www.md

周总结正文约 1000 字（目标 900–1100 字，不含来源链接与模板标题），外加唯一亲读推荐：

```markdown
# 2026-W47 · 本周亲读

## 本周回顾
- 输入与抽取概况：[数量、缺口]
- 反复出现的主题：[只归纳有证据的主题]
- 你的明确变化：[来自用户本人文字或确认]
- 仍不能下的结论：[防止过度自信]

## 本周唯一推荐
- 标题与作者：
- 原始链接：
- 为什么是你：[对应哪个目标或困惑]
- 为什么是本周：[时机与不可替代性]
- 预计阅读时间：

## 带着这三个问题去读
1. 
2. 
3. 

## 读完只写三句
- 我赞同：
- 我反对：
- 我接下来：
```

推荐应留出原文中的关键论证让用户亲自读，不写“全文精讲”。没有合格文章时，把“本周唯一推荐”改为“本周宁缺毋滥”，说明原因。

## 成长候选与修订

候选记忆包含：候选内容、证据 ID、首次/最近出现日期、可能适用范围、相反证据、建议动作。不得直接并入核心档案。

`revisions.jsonl` 至少记录：日期、文件、旧内容、新内容、关联评测样本、用户确认、回滚指向。