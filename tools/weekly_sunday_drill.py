#!/usr/bin/env python3
"""v2.2.0 端到端合成演练：平日与周日各走一遍。全部虚构数据，输出写到指定目录。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / "po-wan-juan" / "scripts" / "powanjuan.py"
REMINDER = REPO / "po-wan-juan" / "scripts" / "windows-reminder.ps1"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else str(REPO / "acceptance-weekly-sunday"))
PWSH = shutil.which("pwsh")
if OUT.exists():
    shutil.rmtree(OUT)
project = OUT / "虚构成果"
root = project / "数据"
archive = project / "三激好留档"
archive.mkdir(parents=True)
log: list[str] = []
checks: list[tuple[str, bool]] = []


def run(cmd):
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
    return done.returncode, done.stdout, done.stderr


def cli(*args):
    return run([sys.executable, str(CLI), *args])


def reminder(day, flag):
    if not PWSH:
        return None
    return run([PWSH, "-NoProfile", "-File", str(REMINDER), flag, "-Date", day, "-DataRoot", str(root)])[1]


def check(name, ok):
    checks.append((name, bool(ok)))
    log.append(("[通过] " if ok else "[失败] ") + name)


def finish(day):
    cli("ensure-empty-day", "--root", str(root), "--date", day)
    code, out, err = cli("finish-daily", "--root", str(root), "--date", day, "--no-popup")
    return code, json.loads(out) if out.strip().startswith("{") else {"raw": out, "err": err}


cli("init", "--root", str(root))

# ---------- 平日：周三 2026-12-30 ----------
wd = "2026-12-30"
log.append("=== 平日 " + wd + "（周三）===")
card = cli("print-daily-prompt", "--root", str(root), "--date", wd, "--no-auto-zip")[1]
(OUT / "平日-执行卡.md").write_text(card, encoding="utf-8")
check("平日执行卡只索取当天聊天记录，不含三记好/周总结", "这是今天的聊天记录" in card and "三记好" not in card and "周总结" not in card)
msg = reminder(wd, "-PrintMessage")
if msg is not None:
    (OUT / "平日-提醒弹窗文案.txt").write_text(msg, encoding="utf-8")
    check("平日提醒弹窗不含周日提示", "【周日】" not in msg and "三记好" not in msg)
code, res = finish(wd)
(OUT / "平日-finish-daily.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
check("平日 finish-daily 成功且 after_daily=end", code == 0 and res.get("after_daily") == "end")
check("平日不生成周总结文件", not (root / "weekly").exists() or not any((root / "weekly").glob("*.md")))

# ---------- 周日：2027-01-03（2026-W53，周一 12-28 至周日 01-03） ----------
sd = "2027-01-03"
log.append("")
log.append("=== 周日 " + sd + "（2026-W53）===")
# 虚构本机留档：12-28 三件、12-29 一件、12-31 三件、01-01 一件；12-30、01-02 缺失；01-03 由周日当场提供
(archive / "虚构三记好汇总.txt").write_text(
    "12月28日\n1. 虚构：早睡一小时\n2. 虚构：跑完三公里\n3. 虚构：读完一章书\n\n"
    "12-29\n1. 虚构：午饭吃得香\n\n"
    "12.31\n1. 虚构：和朋友通了电话\n2. 虚构：整理了书桌\n3. 虚构：看了日落\n", encoding="utf-8")
(archive / "1月1日-虚构.txt").write_text("虚构：新年第一天散步\n", encoding="utf-8")

card = cli("print-daily-prompt", "--root", str(root), "--date", sd, "--no-auto-zip")[1]
(OUT / "周日-执行卡.md").write_text(card, encoding="utf-8")
check("周日执行卡合并索取周六 22:00 后至周日 22:00 前聊天记录", "1月2日（周六）22:00 后到今天 22:00 前" in card)
check("周日执行卡列出本机已有日期", "已有 12月28日、12月29日、12月31日、1月1日" in card)
check("周日执行卡只补要缺失日期", "请补充这些日期的三记好：12月30日、1月2日、1月3日" in card)
check("周日执行卡要求日报后继续周总结", "finish-daily 交付后不要结束" in card)
check("执行卡不带出三记好正文", "虚构：早睡" not in card)
rmsg = reminder(sd, "-PrintMessage")
if rmsg is not None:
    (OUT / "周日-提醒弹窗文案.txt").write_text(rmsg, encoding="utf-8")
    rcard = reminder(sd, "-PrintPrompt")
    (OUT / "周日-提醒复制的执行卡.md").write_text(rcard, encoding="utf-8")
    check("周日提醒弹窗含【周日】合并索取提示", "【周日】" in rmsg)
    check("周日提醒复制的执行卡与 print-daily-prompt 一致含周总结段", "请补充这些日期的三记好：12月30日、1月2日、1月3日" in rcard)

# 周日收到补充：01-03 一件；12-30、01-02 他说没记
code, res = finish(sd)
(OUT / "周日-finish-daily.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
check("周日 finish-daily 成功且 after_daily=weekly-summary", code == 0 and res.get("after_daily") == "weekly-summary")

status = json.loads(cli("weekly-status", "--root", str(root), "--date", sd)[1])
(OUT / "周日-weekly-status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")

weekly = Path(status["weekly_path"])
weekly.parent.mkdir(parents=True, exist_ok=True)
weekly.write_text("""# 2026-W53 · 本周亲读

## 本周认知变化（正文约1000字，写人话、有见地）
虚构周总结正文：这一周把「休息也是准备」这个常见认知又加深了一层。（此处为合成演练占位，不含任何真实记录。）

## 本周三记好（三激好，按日期）
- 2026-12-28（周一）：虚构：早睡一小时；虚构：跑完三公里；虚构：读完一章书
- 2026-12-29（周二）：虚构：午饭吃得香
- 2026-12-30（周三）：尚未收到
- 2026-12-31（周四）：虚构：和朋友通了电话；虚构：整理了书桌；虚构：看了日落
- 2027-01-01（周五）：虚构：新年第一天散步
- 2027-01-02（周六）：尚未收到
- 2027-01-03（周日）：虚构：周日补记一件小事

## 本周唯一推荐（为什么对你此刻重要）
- 标题与作者：虚构推荐文章（合成演练用）
- 原始链接：https://example.com/fiction-weekly-reading
- 为什么是你、为什么是本周：合成演练占位
- 预计阅读时间：10 分钟
""", encoding="utf-8")
code, out, _ = cli("validate-weekly", "--root", str(root), "--date", sd)
(OUT / "周日-validate-weekly.json").write_text(out, encoding="utf-8")
text = weekly.read_text(encoding="utf-8")
check("周总结通过 validate-weekly", code == 0)
check("周总结含按日期的本周三记好，覆盖 3 件、1 件与缺失日", "## 本周三记好" in text and "早睡一小时；虚构：跑完三公里；虚构：读完一章书" in text and "午饭吃得香" in text and text.count("尚未收到") == 2)
check("周总结含 1 篇带原始链接的推荐文章", "## 本周唯一推荐" in text and "https://example.com/fiction-weekly-reading" in text)
shutil.copy(weekly, OUT / "周日-周总结-虚构.md")

log.append("")
log.append(f"合计 {sum(ok for _, ok in checks)}/{len(checks)} 项通过")
(OUT / "演练结果.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
print("\n".join(log))
sys.exit(0 if all(ok for _, ok in checks) else 1)
