# 破万卷 · po-wan-juan

一个可安装的个人阅读分身 Skill：每天把你投喂的微信聊天导出 zip 消化掉——**先去重（批内＋跨天）→ 按载体分给 5–10 个并行子 Agent 做轻量抽取（正文/字幕/OCR）→ 合并一步写出不超过 400 字的日摘**，一天约 100 条在 30–60 分钟内完成。完整抽取与消化知识进 Agent 记忆，原始投喂与证据落盘本地档案。每周另给约 1000 字周总结，并推荐一篇值得你亲自读的文章。面向你的输出只有日摘和周总结。

**公开演示 v0.2.3**：https://zhoujinq.github.io/po-wan-juan/  
**Skill 目录**：[`po-wan-juan/`](po-wan-juan/) · **安装与启动**：[`docs/安装与启动.md`](docs/安装与启动.md)

> 公开网站只是介绍与虚构演示，不处理真实记录。你的聊天、档案、评测集和知识库只保存在仓库之外的本地数据目录，不应上传到这个仓库。预览页为 v0.2.3 每日循环形态（一行投喂、≤400 字日摘、每周亲读）。

## 它做什么

- **选择加入**：装上不会自动跑。你明确说「启动每天破万卷」才进入每日循环；说「停止每天破万卷」即退出，数据不删除。
- **每天 22:00 提醒投喂**：提醒你把当天的微信聊天导出 zip 交给 Agent，并说一句「破万卷：这是今天的聊天记录」（提醒须你确认后安装）。
- **硬性去重**：同一链接、同一段文字、同一附件只算一条；跨天重复同样跳过，去重清单可核验。
- **固定流水线**：先去重 → 按载体分给 5–10 个并行子 Agent → 每条只做轻量抽取（公众号纯文/图文/纯图与贴图识图 OCR/视觉；视频号、Bilibili CC 字幕或等价途径、其他视频拉字幕看关键帧）→ 合并一步写日摘。一天约 100 条硬指标 30–60 分钟，不串行精修、交卷后不空转。
- **中间产出只有四类**：原始投喂归档（每天 zip 的当天专用本地文件夹，永不进公开仓库）、逐条机器可读抽取（`memory/extracts/`）、每日 400 字日摘、每周 1000 字周总结。人类可见层只有日摘与周总结；抽取与证据进 `memory/`、`inbox/`、`archive/`、`notes/`，供你查阅，不主动推送。
- **不假装读过**：无法访问、没有字幕、没有画面都如实标注；没有值得打断你的内容就直说没有。
- **存放目录由你选定**：安装后在对话里指定一次本地存放目录，Agent 记住即可；可给建议，但由你选定后再用，不写死任何本机默认路径。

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
python po-wan-juan/scripts/powanjuan.py validate-daily --file "<数据目录>/daily/2026-11-28.md"
python po-wan-juan/scripts/powanjuan.py status --root "<数据目录>" --date 2026-11-28
python po-wan-juan/scripts/powanjuan.py stop-daily --root "<数据目录>"
```

- `start-daily` / `stop-daily`：记录选择加入与退出，只写本地配置，不创建系统任务、不删除数据。
- `dedupe-items`：条目清单是 JSONL（每行含 `id` 以及 `url`、`text`、`path` 之一）；默认只检查不写入，加 `--root` 与历史批次（跨天）比对，`--commit` 才记录。
- `validate-daily`：校验第一个独立 `---` 前非空白字符 ≤400；只校字数，不强制固定小节。

Windows 提醒脚本位于 `po-wan-juan/scripts/windows-reminder.ps1`。只有使用者明确确认后才安装；`-ShowReminder` 预览弹窗，`-PrintPrompt` 只打印投喂提示词，`-Uninstall` 移除提醒且不删除个人数据。

## 虚构示例

[`examples/`](examples/) 提供虚构的每日投喂 zip（12 条消息含 2 条重复）与虚构日摘，用于演示输入输出格式和去重、字数校验；全部内容为虚构，不对应任何真实聊天。

## 运行测试

```bash
python -m unittest discover -s tests -v
```

测试只使用临时目录和虚构记录，不读取真实个人数据。覆盖初始化不覆盖、归档去重、条目级与跨天去重、日摘字数校验、选择加入与退出、ISO 周计算、公开页锚点、隐私标识与内部术语扫描、技能文件完整性、虚构示例存在性，以及提醒脚本的一行 zip 投喂提示词（仅 Windows）。

## 项目结构

```text
.
├── index.html                 # GitHub Pages 公开入口（v0.2.3）；无后端、无外部运行依赖
├── 破万卷.html                # 初始介绍页原稿，保留作历史记录
├── po-wan-juan/               # 可安装的完整 Skill
│   ├── SKILL.md               # 产品主路径：选择加入 → zip 投喂 → 去重 → 消化 → 日摘/记忆/档案
│   ├── README.md              # 包内安装与启动速览
│   ├── references/            # 每日循环契约、分载体轻量抽取流程、数据与抽取模板、评分方法
│   └── scripts/               # 本地数据工具与 Windows 提醒脚本
├── examples/                  # 虚构投喂 zip 与虚构日摘（可复现生成）
├── tools/                     # Skill 安装 zip 打包脚本
├── docs/                      # 安装与启动、需求依赖矩阵、公开边界、验收记录
└── tests/                     # Python 标准库自动测试
```

## 隐私与边界

详见 [`docs/公开边界.md`](docs/公开边界.md)。核心原则：公开方法和虚构演示，不公开真实个人数据。原始记录默认保存在使用者选择的本地目录；除读取公开来源所必需外，不上传私人内容。

灵感来源为页面列出的公开课程实验；本项目不是官方课程作品。