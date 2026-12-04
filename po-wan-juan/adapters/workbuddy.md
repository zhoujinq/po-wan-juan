# 破万卷 · Workbuddy 接入（尽力适配）

Workbuddy 没有公开的 Skill 安装规范，这里按“自定义指令 + 本地文件 + 能跑命令”的通用方式接入。不要在自定义指令里维护一份与 Skill 脱节的长交接词。

1. 把 `po-wan-juan/` 文件夹解压到本机固定位置（例如“文档/破万卷技能”），数据目录另选一个文件夹。
2. 在 Workbuddy 的自定义指令 / 系统提示词 / 智能体设定里写明：当用户要求破万卷或贴来「今日执行卡」时，先读 `SKILL.md`，再按执行卡做完。生成执行卡：`python <SKILL目录>/scripts/powanjuan.py print-daily-prompt --root "<数据目录>"`。
3. 每天：把 22:00 弹窗复制的完整执行卡贴进去，或发「破万卷：这是今天的聊天记录」＋当天微信聊天导出 zip。

如果 Workbuddy 当前环境不能执行本地命令：
- 让它照 `references/coach-writing-standard.md` 和 `references/gold/` 写日报；
- 写好后由你在本机双击运行一次：`python <SKILL目录>\scripts\powanjuan.py finish-daily --root "<数据目录>" --date <日期>`，校验并弹窗。
这样质量门槛仍是同一个校验器。
