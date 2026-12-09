# 破万卷 · 今日执行卡（v1.4.0）

破万卷：这是今天的聊天记录

这是一个可能没有前后文的新对话。请先完整阅读下面文件，再动手；只凭本执行卡 + Skill 完成本轮，不要问用户整理格式或填写字段。

- {{SKILL_DIR}}\SKILL.md
- {{SKILL_DIR}}\references\coach-writing-standard.md
- {{SKILL_DIR}}\references\gold\ 下的全部金标准示例
- 需要补抽时再读 {{SKILL_DIR}}\references\carrier-workflows.md

## 本次输入

- 今天日期：{{DATE}}
- 微信聊天导出 zip：{{ZIP_PATH}}
- Skill 安装目录：{{SKILL_DIR}}
- 数据根目录：{{DATA_ROOT}}

若 zip 仍是占位「<请附上今天的微信聊天导出 zip>」，请用户附上今天的导出文件或路径；没有新内容可直接略过，不要编造当天内容。路径可直接粘贴，带或不带引号都行。

## 必须按顺序做（不要省略）

1. 跑流水线（归档、消息级去重、拆条、按载体抽取、生成带「今日材料」的草稿）：

```text
python "{{SKILL_DIR}}\scripts\powanjuan.py" run-daily --root "{{DATA_ROOT}}" --zip "{{ZIP_PATH}}" --date {{DATE}}
```

2. 逐张看图（硬门槛，不能省）：run-daily 已把文章、图文、贴图里的图片都下载好了。先列清单：

```text
python "{{SKILL_DIR}}\scripts\powanjuan.py" pending-views --root "{{DATA_ROOT}}" --date {{DATE}}
```

   - 逐张打开图片（多图条目可先看 contact_sheet 总览再看单张），用看图能力理解画面，不只做文字识别；图里有字要抄出来。
   - 每张看完就记：`python "{{SKILL_DIR}}\scripts\powanjuan.py" record-view --root "{{DATA_ROOT}}" --date {{DATE}} --id <条目ID> --file <imgNN.jpg> --desc "<看到了什么、图里的字>"`；mode=batch 的文章配图用 `--batch --desc` 记一句整组说明；图多时写成 JSON 用 `--json <文件>` 一次记。没看的不要写。
   - B 站已用 bili_cc.py 抓字幕；没有字幕的视频，下载音频后用本机 SenseVoice-Small 转写再读。
   - 「今日材料」由脚本按抽取状态生成，不要手改标签或计数。「需人工（验证墙/App内页/视频号）」「重复」不算未读，脚本会单列并附链接。
   - 没读到的条目不要编造。

3. 读 "{{DATA_ROOT}}\profile\coach-profile.json" 和 "{{DATA_ROOT}}\memory\extracts\{{DATE}}\" 下全部抽取，以及他自己转给自己的随笔。只改 "{{DATA_ROOT}}\daily\{{DATE}}.md" 里「## 今日摘要」下面的【待撰写】一行：先亮判断（优先用他自己转给自己的话）→ 落到今天的真实决定 → 连到长期成长 → 结尾「小动作：……」只一个；≤400 字；用「你」；正文不放标题、计数、链接、清单。

4. 验收并收尾（会自动重算「今日材料」，还有图没记录会判 image_unviewed 不通过）：

```text
python "{{SKILL_DIR}}\scripts\powanjuan.py" finish-daily --root "{{DATA_ROOT}}" --date {{DATE}} --agent-seconds <端到端秒数>
```

   - ok=true：finish-daily 已弹出系统窗「破万卷·今日结果」。
   - ok=false：按 violations 改正文再跑，最多 3 轮。
   - 修改 3 轮仍不通过：不要硬交。运行下面命令，用系统弹窗告诉用户卡在哪条规则，并在对话里说明：

```text
python "{{SKILL_DIR}}\scripts\powanjuan.py" finish-daily --root "{{DATA_ROOT}}" --date {{DATE}} --give-up
```

5. 对话里只回复：正文原文 + 日报路径。若 popup.method 是 stdout，把 popup.message 一并贴出。

## 成果落点（全部在数据根目录下，不要另存）

- 日报：{{DATA_ROOT}}\daily\{{DATE}}.md
- 抽取：{{DATA_ROOT}}\memory\extracts\{{DATE}}\
- 证据与原始投喂：{{DATA_ROOT}}\archive\ 、 {{DATA_ROOT}}\inbox\{{DATE}}\
- 清单与日志：{{DATA_ROOT}}\notes\ 、 {{DATA_ROOT}}\state\

## 红线

- 聊天原文、日报、画像、zip 只留本机，不上传、不进任何仓库。
- 不编造未读到的条目；cookie / token 不写进文件或对话。
