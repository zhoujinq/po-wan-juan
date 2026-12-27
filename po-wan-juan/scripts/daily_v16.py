#!/usr/bin/env python3
"""破万卷 v1.6：三层日报（今日摘要 / 今日收获 / 分类档案）的结构校验、覆盖率门控、
反例回归规则、逐篇阅读笔记（阶段一）与独立评审（LLM-as-Judge）协议。

只用标准库。所有 violations 只给规则名、提示和字符序号（或条目 ID），绝不回显正文原文。
画像（profile/coach-profile.json）只在本机读取，内容不写进任何返回值以外的文件；
评审提示词文件落在数据目录 state/ 下（本机私有目录），不进仓库。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from datetime import date
from pathlib import Path


_SIBLING_CACHE: dict = {}


def _load_v2_sibling(name: str):
    if name not in _SIBLING_CACHE:
        path = Path(__file__).resolve().parent / f"{name}.py"
        spec = importlib.util.spec_from_file_location(f"pwj_v2_{name}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _SIBLING_CACHE[name] = mod
    return _SIBLING_CACHE[name]

LAYER_SUMMARY = "今日摘要"
LAYER_GAINS = "今日收获"
LAYER_ARCHIVE = "分类档案"
LAYERS = (LAYER_SUMMARY, LAYER_GAINS, LAYER_ARCHIVE)
CATEGORIES = ("课题", "点子", "新信息", "真知灼见", "时政热点", "技术突破")
NOT_KEPT = "读过但不留"
SUMMARY_LIMIT = 450  # v2.0.1：仅拦截极端超长（>450）；偏好 350–400 字作轻量软提示
GAINS_MIN, GAINS_MAX, GAINS_LIMIT = 8, 15, 1000
NOT_KEPT_REASON_MIN = 6

SOURCE_REF_RE = re.compile(r"〔\s*(\d{3}(?:\s*[、,，/]\s*\d{3})*)\s*〕")
ITEM_LINE_RE = re.compile(r"^\s*(?:\d+\s*[.、)）]|[-*•])\s*")
H2_RE = re.compile(r"^##\s+(.+?)\s*$")
H3_RE = re.compile(r"^###\s+(.+?)\s*$")
_v2_judge = _load_v2_sibling("v2_judge")
SENTENCE_SPLIT_RE = _v2_judge.SENTENCE_SPLIT_RE

# 阶段一：逐篇笔记字段（豆包工作 CLI 并行产出，按条目 ID 落盘 memory/notes/<日期>/<ID>.json）
NOTE_FIELDS = ("id", "read", "gist", "points", "category", "keep", "use_for_you", "not_keep_reason")
NOTE_CATEGORIES = CATEGORIES + (NOT_KEPT,)

JUDGE_DIMENSIONS = {
    "logic": "逻辑：每一步推理是否成立，有没有断层、跳跃、强行拔高（把一件小事升华成人生道理）",
    "specific": "具体：是否只对他、只对今天的材料成立；换个人、换一天也成立的空话套话判不合格",
    "attribution": "归因：有没有揣测他的情绪、动机、潜意识；归因是否与画像 facts 记录的事实一致；有没有把引用（破折号之后/转发文章）当成他的原话",
    "faithful": "忠实：每条知识/判断能否在对应来源笔记里找到依据；有没有编造、夸大、张冠李戴",
    "value": "质量增量：读完是否比看原文更有收获；有没有把当天材料消化成可复用的判断、框架或决策依据。复述、凑字数、正确废话、硬凑工作关联，判低分",
}
JUDGE_ISSUES = {
    "logic": "逻辑断层/强行拔高",
    "generic": "空话套话（换个人也成立）",
    "speculation": "揣测他的情绪或动机",
    "misattribution": "归因错误（与画像事实不符，或把引用当本人原话）",
    "unfaithful": "与来源不符或编造",
    "banned": "出现禁用写法/不分段/空泛建议",
    "restatement": "只描述不判断的复述（换个人也写得出来，一票否决）",
    "low_value": "没有信息增量（复述、凑字数、正确废话）",
    "coaching": "教练式纠错、挑刺、降级他的原话或派任务（v2.1.0 第一红线，一票否决）",
    "scattered": "摘要多线拼盘、硬串无关材料或副线只抄原话无判断（v2.1.0 单主线硬门，一票否决）",
    "platitude": "安慰性常识/换一天仍成立的伪洞见（v2.1.0 不可替代性硬门，一票否决）",
}
JUDGE_PASS_SCORE = 4
JUDGE_GATES = ("has_insight", "reusable")
JUDGE_GATE_QUOTES = {"has_insight": "insight_quote", "reusable": "reusable_quote"}

BANNED_RULES = (
    ("banned_small_action", re.compile(r"小动作"),
     "v2.1.0 第一红线：禁用「小动作」与「行动：」句，不替他布置动作；他自己写下的计划只转述成他的决定。"),
    ("banned_fixed_lead", re.compile(r"今天最值得带走"),
     "v1.6 不要固定开头「今天最值得带走的……」，直接写结论。"),
)

# 反例回归（12-10 旧日报暴露的错误类型，规则写成通用模式，不含任何私人原文）
COUNTER_RULES = (
    ("loss_frame", re.compile(r"(?:哪个|哪边|两边|左右|怎么选|选哪个|选哪边|怎样都|都)\s*(?:都)?\s*不(?:会)?(?:亏|吃亏)"),
     "认知重构写反了：要写收益框架「选哪个都会赚」，不要写成损失规避「哪个都不亏」。"),
    ("forced_uplift", re.compile(
        r"从[^。！？\n]{0,24}小事[^。！？\n]{0,6}(?:里|中|上)?\s*(?:长|生|练|养)出"
        r"|小事[^。！？\n]{0,12}(?:证明|说明|长出|练出)[^。！？\n]{0,12}(?:底气|自由|人生|命运|格局)"
        r"|(?:底气|自由|格局)[^。！？\n]{0,8}(?:长|生)在小事"),
     "逻辑断层/强行拔高：一件小事推不出底气、自由这类大结论；要么补上中间的推理，要么删掉。"),
    ("contrived_action", re.compile(r"故意(?:不|别|少)(?:买|做|吃|去|用|花)"),
     "刻意造作的练习（故意不买本来要买的东西之类）对他没用：行动必须真有必要，否则不写。"),
    ("emotion_guess", re.compile(
        r"真正(?:让你)?(?:难受|痛苦|焦虑|害怕|在意)的(?:也许|可能|其实|恐怕)"
        r"|你(?:其实|内心|心里)(?:是在|是|在)?(?:害怕|恐惧|不甘|焦虑|渴望|自卑)"
        r"|你(?:的)?潜意识|你内心深处|你骨子里"),
     "揣测他的情绪或动机：只写材料里他自己说出的事实，不替他判断「真正难受的是什么」。"),
)

DEFAULT_ATTRIBUTION_TRIGGERS = ("内耗", "消耗", "被耗", "耗着", "耗尽", "心累")

# v1.7：今日摘要必须是判断，不是复述（规则写成通用模式，不含任何私人原文）
SUMMARY_LEAD_RE = re.compile(
    r"^(?:今天|今日)?(?:的)?(?:外部)?(?:材料|内容|转发|文章|消息|信息)(?:里|中)?(?:有|主要|一共|共|讲了|集中在)"
    r"|有[一二两三四五六七八九十\d]+\s*(?:条|个)(?:线|主线|主题|方向)(?:最|比较)?(?:清楚|明显|值得|突出)"
    r"|^(?:今天|今日)你?(?:看|读|转|收藏)了")
SUMMARY_SPLIT_RE = re.compile(
    r"(?m)^\s*(?:另外[，,]?\s*|而\s*)?你(?:自己)?的(?:记录|随笔|笔记|消息|原话|自述)(?:里|中|方面|这边)")


def summary_insight_violations(body: str) -> list[dict]:
    """v1.7：摘要第一句必须是判断；禁止「外部材料一段、你自己的记录一段」的并列复述。"""
    raw = parse_layers(body).get(LAYER_SUMMARY, "")
    summary = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#")).strip()
    if not summary:
        return []
    out: list[dict] = []
    first = next((s.strip() for s in SENTENCE_SPLIT_RE.split(summary.replace("\n", " ")) if s.strip()), "")
    if SUMMARY_LEAD_RE.search(first):
        out.append(_v("summary_lead_not_judgment",
                      "今日摘要第一句必须是一句判断，把今天的外部材料和他自己的话串起来；"
                      "不要用「今天材料里有几条线」这种报目录式开头。"))
    match = SUMMARY_SPLIT_RE.search(summary)
    if match:
        out.append(_v("summary_parallel_restatement",
                      "今日摘要不要写成「外部材料一段、你自己的记录一段」的并列复述："
                      "用判断把两边串成一条线，每一句都回答这对他意味着什么。", match.start()))
    return out


def compact_len(text: str) -> int:
    return len(re.sub(r"\s+", "", text or ""))


def body_sha(body: str) -> str:
    norm = "\n".join(line.rstrip() for line in (body or "").strip().splitlines())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def short_id(item_id: str) -> str:
    return re.sub(r"^\d{8}-", "", str(item_id or ""))


def parse_layers(body: str) -> dict:
    """把「## 今日摘要」到 --- 之间的正文切成三层。body 不含「## 今日摘要」标题本身。

    返回 {"今日摘要": str, "今日收获": str, "分类档案": str, "order": [...], "archive": {分类: str}}。
    """
    out: dict = {LAYER_SUMMARY: [], "order": [LAYER_SUMMARY]}
    current = LAYER_SUMMARY
    for line in (body or "").splitlines():
        match = H2_RE.match(line.strip())
        if match:
            current = match.group(1).strip()
            out["order"].append(current)
            out.setdefault(current, [])
            continue
        out.setdefault(current, []).append(line)
    for key in list(out):
        if key != "order":
            out[key] = "\n".join(out[key]).strip()
    archive: dict[str, str] = {}
    cur = None
    for line in str(out.get(LAYER_ARCHIVE, "")).splitlines():
        match = H3_RE.match(line.strip())
        if match:
            cur = match.group(1).strip()
            archive.setdefault(cur, "")
            continue
        if cur is not None:
            archive[cur] = (archive[cur] + "\n" + line).strip("\n")
    out["archive"] = archive
    return out


def refs_in(text: str) -> list[str]:
    ids: list[str] = []
    for match in SOURCE_REF_RE.finditer(text or ""):
        ids.extend(re.findall(r"\d{3}", match.group(1)))
    return ids


def gain_items(gains: str) -> list[str]:
    items: list[str] = []
    for line in (gains or "").splitlines():
        if ITEM_LINE_RE.match(line):
            items.append(ITEM_LINE_RE.sub("", line, count=1).strip())
        elif line.strip() and items:
            items[-1] += line.strip()
    return items


def archive_lines(section: str) -> list[str]:
    return [ITEM_LINE_RE.sub("", l, count=1).strip() for l in (section or "").splitlines() if ITEM_LINE_RE.match(l)]


def is_v16_body(body: str) -> bool:
    order = parse_layers(body)["order"]
    return LAYER_GAINS in order or LAYER_ARCHIVE in order


def load_profile(root: Path | None) -> dict:
    if not root:
        return {}
    path = Path(root) / "profile" / "coach-profile.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _v(rule: str, hint: str, position: int = 0, **extra) -> dict:
    return {"rule": rule, "hint": hint, "position": position, **extra}



# ---------------- v2.1.0：第一红线（教练式纠错/派任务）与内部编号外露 ----------------

V210_BODY_RULES = (
    ("coach_action_label", re.compile(r"(?:^|[\n。！？!?；;])\s*(?:\*\*)?\s*(?:行动|小动作)\s*(?:\*\*)?\s*[：:]", re.M),
     "v2.1.0 第一红线：不给他派任务、不布置作业，删掉「行动：」「小动作：」句；他自己写下的计划只如实转述成他的决定。"),
    ("coach_downgrade", re.compile(r"降级成待验证|降级为待验证|先降级成|只是断言"),
     "v2.1.0 第一红线：不评判、不降级他的原话；他的话和外部数据不一致时只并排呈现，不下裁判结论。"),
    ("coach_probe", re.compile(r"你只留下一句|只留下一句[^。！？\n]{0,40}没说"),
     "v2.1.0 第一红线：不挑他原话的刺（「你只留下一句……没说是……」）；直接写他这句话和当天材料的关系。"),
    ("coach_next_step", re.compile(r"你的下一步\s*[：:]|下一步\s*[：:]\s*把"),
     "v2.1.0 第一红线：不用「你的下一步：」给他布置动作。"),
)
V210_BARE_ID_RE = re.compile(r"(?<![〔\dA-Za-z.\-])\d{3}(?![〕\dA-Za-z%．.])\s*(?:里|说|中|那个)")
V210_LINK_RE = re.compile(r"同一个判断|同一处|同一个答案|指向同一|同指一处|同一个动作|同一条线|同一个信号|同一个结论|同一件事|同一种|同一个")
V210_LINK_MAX = 1


def v210_violations(body: str) -> list[dict]:
    """v2.1.0 机械硬门：只拦截明显极端（派任务/降级/挑刺）与摘要内部编号外露。"""
    layers = parse_layers(body)
    summary = layers.get(LAYER_SUMMARY, "") or ""
    gains = layers.get(LAYER_GAINS, "") or ""
    front = summary + "\n" + gains
    out: list[dict] = []
    for rule, pattern, hint in V210_BODY_RULES:
        match = pattern.search(front)
        if match:
            out.append(_v(rule, hint, match.start()))
    match = V210_BARE_ID_RE.search(summary)
    if match:
        out.append(_v("summary_bare_internal_id",
                      "v2.1.0：今日摘要不外露 009、018 这类内部编号；直接写出那条材料说了什么。", match.start()))
    return out


V210_TIME_OPENING_RE = re.compile(
    r"^(?:今天)?(?:凌晨|早上|上午|中午|下午|晚上|昨晚|昨夜|\d{1,2}[:：]\d{2}|\d{1,2}点)"
)
V210_MAINLINE_CANDIDATE_RE = re.compile(r"(?:^|\n)\s*(?:#+\s*|[-*]\s*)?(?:候选\s*[1-9一二三四五]|\d+[.、)）]\s*\*{0,2}候选)", re.M)
V210_MAINLINE_PRESET_EXT_RE = re.compile(
    r"支撑主线的外部材料|写进摘要第[一二三23]段|预选[^\n]{0,12}外部材料|硬塞[^\n]{0,12}外部材料"
)


def v210_advisories(body: str) -> list[dict]:
    """v2.1.0 软提示：串线套话超 1 次、或摘要首句以时间事件复述开头时提示复核，不硬拦截。"""
    summary = parse_layers(body).get(LAYER_SUMMARY, "") or ""
    out: list[dict] = []
    hits = V210_LINK_RE.findall(summary)
    if len(hits) > V210_LINK_MAX:
        out.append(_v("summary_link_words_advisory",
                      f"v2.1.0 单主线提示：「同一个判断」「指向同一处」这类串线说法摘要里建议不超过 {V210_LINK_MAX} 次，当前 {len(hits)} 次（仅提示）。"))
    paras = [p.strip() for p in summary.splitlines() if p.strip() and not p.strip().startswith("#")]
    if paras:
        first_sent = SENTENCE_SPLIT_RE.split(paras[0])[0].strip()
        if V210_TIME_OPENING_RE.match(first_sent):
            out.append(_v("summary_opening_time_advisory",
                          "v2.1.0 首句提示：今日摘要第一句以时间点/时段开头，请确认是在直接下不可替代判断，而非按时间复述事件经过（仅提示）。"))
    return out


def check_mainline_artifact(root: Path, day: date, body: str = "") -> dict:
    """v2.1.0-r2：轻量核查动笔前 state/mainline-<日期>.md（3 个候选判断对比 + 不预设外部材料）。"""
    path = root / "state" / f"mainline-{day.isoformat()}.md"
    advisories: list[dict] = []
    if not path.is_file():
        advisories.append(_v(
            "mainline_file_missing",
            f"v2.1.0 动笔前提示：未找到 state/mainline-{day.isoformat()}.md，建议动笔前先做 3 个候选判断对比再定单主线（仅提示）。",
        ))
        return {"exists": False, "path": str(path), "candidates_count": 0,
                "has_self_checks": False, "has_preset_external": False, "advisories": advisories}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return {"exists": False, "path": str(path), "candidates_count": 0,
                "has_self_checks": False, "has_preset_external": False, "advisories": advisories}
    candidates = V210_MAINLINE_CANDIDATE_RE.findall(text)
    has_irrep = bool(re.search(r"换一天|换个人|不可替代", text))
    has_delta = bool(re.search(r"多说清|比他[^\n]{0,8}原话|增量", text))
    has_self_checks = has_irrep and has_delta
    has_preset_external = bool(V210_MAINLINE_PRESET_EXT_RE.search(text))
    if len(candidates) < 3:
        advisories.append(_v(
            "mainline_candidates_incomplete",
            f"v2.1.0 动笔前提示：state/mainline-{day.isoformat()}.md 仅识别到 {len(candidates)} 个候选判断（建议列 3 个候选对比后再择优，仅提示）。",
        ))
    if not has_self_checks:
        advisories.append(_v(
            "mainline_self_check_missing",
            f"v2.1.0 动笔前提示：state/mainline-{day.isoformat()}.md 缺少两条自检（「换一天/换个人是否成立」与「比他原话多说清了什么」，仅提示）。",
        ))
    if has_preset_external:
        advisories.append(_v(
            "mainline_preset_external_material",
            f"v2.1.0 动笔前提示：state/mainline-{day.isoformat()}.md 提前预设了要写进摘要的外部材料，容易导致硬串拼盘；外部材料应只在自然补全理由时入场（仅提示）。",
        ))
    return {
        "exists": True,
        "path": str(path),
        "candidates_count": len(candidates),
        "has_self_checks": has_self_checks,
        "has_preset_external": has_preset_external,
        "advisories": advisories,
    }


def counter_violations(body: str, profile: dict | None = None) -> list[dict]:
    """反例回归规则（通用模式）＋画像驱动的归因校验。旧格式正文同样适用。"""
    out: list[dict] = []
    for rule, pattern, hint in BANNED_RULES + COUNTER_RULES:
        match = pattern.search(body or "")
        if match:
            out.append(_v(rule, hint, match.start()))
    out.extend(attribution_violations(body, profile or {}))
    out.extend(v210_violations(body))
    return out


def attribution_violations(body: str, profile: dict) -> list[dict]:
    """画像 facts 里登记的「真实原因 vs 常见误归因」：同一句里出现触发词和误归因词即判不合格。
    提示只引用 facts 的 topic，不回显正文，也不回显画像里的事实原文。"""
    out: list[dict] = []
    facts = profile.get("facts") if isinstance(profile, dict) else None
    if not isinstance(facts, list):
        return out
    offset = 0
    sentences = []
    for sentence in re.split(r"(?<=[。！？!?\n])", body or ""):
        sentences.append((offset, sentence))
        offset += len(sentence)
    for index, fact in enumerate(facts):
        if not isinstance(fact, dict):
            continue
        wrong = [w for w in fact.get("wrong_attributions") or [] if isinstance(w, str) and w.strip()]
        triggers = [t for t in fact.get("triggers") or DEFAULT_ATTRIBUTION_TRIGGERS if isinstance(t, str) and t.strip()]
        if not wrong:
            continue
        for pos, sentence in sentences:
            if any(t in sentence for t in triggers) and any(_affirmed(sentence, w) for w in wrong):
                topic = str(fact.get("topic") or f"facts[{index}]")
                out.append(_v("misattribution",
                              f"归因与画像事实不符（画像 facts：{topic}）：真实原因以画像记录为准，不要归到其他原因上。",
                              pos))
                break
    return out


NEGATION_RE = re.compile(r"(?:不是|并非|而非|不在|无关|不因为|不怪)[^，。；！？\n]{0,6}$")


def _affirmed(sentence: str, word: str) -> bool:
    """误归因词在句中至少有一处没有被「不是/并非/而非…」否定，才算归因。"""
    start = 0
    while True:
        index = sentence.find(word, start)
        if index < 0:
            return False
        if not NEGATION_RE.search(sentence[max(0, index - 10):index]):
            return True
        start = index + len(word)


def read_ok(entry: dict, read_ok_prefixes: tuple, pending_fn) -> bool:
    status = str(entry.get("status") or "")
    return status.startswith(read_ok_prefixes) and not pending_fn(entry)


def structure_violations(body: str) -> list[dict]:
    layers = parse_layers(body)
    out: list[dict] = []
    order = [name for name in layers["order"] if name in LAYERS]
    if order != list(LAYERS):
        return [_v("v16_structure",
                   "v1.6 正文必须依次是三层：## 今日摘要 → ## 今日收获 → ## 分类档案（再接 --- 与今日材料）。")]
    extra = [name for name in layers["order"] if name not in LAYERS]
    if extra:
        out.append(_v("v16_extra_heading", "三层之外不要再加二级标题；分类用「### 分类名」放在分类档案下。"))
    summary = layers[LAYER_SUMMARY]
    count = compact_len(summary)
    if count == 0:
        out.append(_v("summary_empty", "今日摘要不能为空：写结论。"))
    elif count > SUMMARY_LIMIT:
        out.append(_v("summary_too_long", f"今日摘要 {count} 字，超过 {SUMMARY_LIMIT} 字：只留结论。"))
    if SOURCE_REF_RE.search(summary) or re.search(r"\[\d{8}-\d{3}\]|第\s*\d+\s*条|来源", summary):
        out.append(_v("summary_has_source", "今日摘要不标内部编号（来源编号放在今日收获每条末尾）。"))
    if re.search(r"https?://|www\.", summary, re.IGNORECASE):
        out.append(_v("summary_has_title_or_link", "今日摘要不放链接。"))
    if len(re.findall(r"行动[：:]", summary)) > 1:
        out.append(_v("too_many_actions", "v2.1.0 第一红线：不写「行动：」句，不替他布置动作；他自己写下的计划只转述成他的决定。"))
    items = gain_items(layers[LAYER_GAINS])
    if not (GAINS_MIN <= len(items) <= GAINS_MAX):
        out.append(_v("gains_count", f"今日收获要 {GAINS_MIN}–{GAINS_MAX} 条（编号列表），现在 {len(items)} 条。"))
    gains_len = compact_len(layers[LAYER_GAINS])
    if gains_len > GAINS_LIMIT:
        out.append(_v("gains_too_long", f"今日收获合计 {gains_len} 字，超过 {GAINS_LIMIT} 字。"))
    for number, item in enumerate(items, 1):
        if "对你" not in item:
            out.append(_v("gain_missing_use", f"今日收获第 {number} 条缺「对你有什么用」那一句。", item=number))
        stripped = item.rstrip("。.；; ")
        if not SOURCE_REF_RE.search(stripped) or not SOURCE_REF_RE.search(stripped[-24:]):
            out.append(_v("gain_missing_source", f"今日收获第 {number} 条末尾要标来源编号，如〔006〕。", item=number))
    archive = layers["archive"]
    missing = [c for c in CATEGORIES if c not in archive]
    if missing:
        out.append(_v("archive_missing_category",
                      "分类档案要有六个分类（没有内容写「无」）：缺 " + "、".join(missing) + "。"))
    if NOT_KEPT not in archive:
        out.append(_v("archive_missing_not_kept", f"分类档案最后要有「### {NOT_KEPT}」：读过但不留的每条一句理由（没有写「无」）。"))
    for line in archive_lines(archive.get(NOT_KEPT, "")):
        reason = SOURCE_REF_RE.sub("", line).strip(" ：:。")
        if not refs_in(line):
            out.append(_v("not_kept_no_source", "「读过但不留」每条要带来源编号。"))
        elif compact_len(reason) < NOT_KEPT_REASON_MIN:
            out.append(_v("not_kept_no_reason",
                          f"「读过但不留」每条要有一句具体的不留理由（证明读过），{','.join(refs_in(line))} 太短。"))
    for category in CATEGORIES:
        for line in archive_lines(archive.get(category, "")):
            if not refs_in(line):
                out.append(_v("archive_missing_source", f"分类档案「{category}」每条要带来源编号。"))
                break
    return out


def coverage_report(body: str, extracts: list[dict], read_ok_prefixes: tuple, pending_fn) -> dict:
    """覆盖率门控：每条读到全文的条目都要在今日收获或分类档案（含读过但不留）出现；
    引用没读到的条目＝编造，直接判不合格。"""
    layers = parse_layers(body)
    by_sid = {short_id(e.get("id")): e for e in extracts}
    ok_ids = sorted(sid for sid, e in by_sid.items() if read_ok(e, read_ok_prefixes, pending_fn))
    cited_gains = set(refs_in(layers.get(LAYER_GAINS, "")))
    cited_archive = set(refs_in(layers.get(LAYER_ARCHIVE, "")))
    cited = cited_gains | cited_archive
    missing = [sid for sid in ok_ids if sid not in cited]
    unknown = sorted(sid for sid in cited if sid not in by_sid)
    unread = sorted(sid for sid in cited if sid in by_sid and sid not in ok_ids)
    kept_out = set(refs_in(layers["archive"].get(NOT_KEPT, "")))
    return {
        "read_ok": len(ok_ids),
        "covered": len(ok_ids) - len(missing),
        "coverage": round((len(ok_ids) - len(missing)) / len(ok_ids), 4) if ok_ids else 1.0,
        "missing": missing,
        "cited_unknown": unknown,
        "cited_unread": unread,
        "in_gains": sorted(cited_gains & set(ok_ids)),
        "not_kept": sorted(kept_out & set(ok_ids)),
        "category_counts": {c: len(archive_lines(layers["archive"].get(c, ""))) for c in CATEGORIES + (NOT_KEPT,)},
    }


def coverage_violations(report: dict) -> list[dict]:
    out = []
    if report["missing"]:
        out.append(_v("coverage_missing",
                      "这些读到全文的条目在今日收获和分类档案里都没出现，也没写不留理由：" + "、".join(report["missing"]) + "。",
                      ids=report["missing"]))
    if report["cited_unknown"]:
        out.append(_v("cited_unknown", "引用了今天不存在的条目编号：" + "、".join(report["cited_unknown"]) + "。",
                      ids=report["cited_unknown"]))
    if report["cited_unread"]:
        out.append(_v("cited_unread",
                      "引用了没读到的条目（需人工/未读/视频未解析等），等于编造内容：" + "、".join(report["cited_unread"])
                      + "。没读到的只在今日材料里如实标注。", ids=report["cited_unread"]))
    return out


# ---------------- 阶段一：逐篇阅读笔记 ----------------

def notes_dir(root: Path, day: date) -> Path:
    return Path(root) / "memory" / "notes" / day.isoformat()


def validate_note(note: dict, sid: str | None = None, extract: dict | None = None) -> list[str]:
    problems = []
    if not isinstance(note, dict):
        return ["不是 JSON 对象"]
    for field in ("id", "gist", "category"):
        if not str(note.get(field) or "").strip():
            problems.append(f"缺 {field}")
    if sid and short_id(note.get("id")) != sid:
        problems.append("id 与文件名不一致")
    if note.get("category") and note.get("category") not in NOTE_CATEGORIES:
        problems.append("category 不在六类＋读过但不留之内")
    if note.get("category") == NOT_KEPT or note.get("keep") is False:
        if compact_len(str(note.get("not_keep_reason") or "")) < NOT_KEPT_REASON_MIN:
            problems.append("不留但没写理由")
    if note.get("read") is False:
        problems.append("笔记自称没读全文")
    problems.extend(_load_v2_sibling("v2_attribution").validate_note_attribution(note, extract))
    return problems


def notes_status(root: Path, day: date, extracts: list[dict], read_ok_prefixes: tuple, pending_fn) -> dict:
    folder = notes_dir(root, day)
    ok_entries = {short_id(e.get("id")): e for e in extracts if read_ok(e, read_ok_prefixes, pending_fn)}
    ok_ids = sorted(ok_entries)
    missing, invalid = [], {}
    for sid in ok_ids:
        path = next(iter(sorted(folder.glob(f"*{sid}.json"))), None) if folder.is_dir() else None
        if not path:
            missing.append(sid)
            continue
        try:
            note = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            invalid[sid] = ["JSON 解析失败"]
            continue
        problems = validate_note(note, sid, extract=ok_entries.get(sid))
        if problems:
            invalid[sid] = problems
    return {"dir": str(folder), "expected": len(ok_ids), "missing": missing, "invalid": invalid,
            "ok": not missing and not invalid}


def notes_violations(status: dict) -> list[dict]:
    out = []
    if status["missing"]:
        out.append(_v("notes_missing", "阶段一逐篇笔记缺：" + "、".join(status["missing"])
                      + "。先跑 notes-plan 派豆包并行读全文，再 notes-collect。", ids=status["missing"]))
    if status["invalid"]:
        out.append(_v("notes_invalid", "这些笔记字段不合格：" + "；".join(f"{k}（{'/'.join(v)}）" for k, v in status["invalid"].items()),
                      ids=sorted(status["invalid"])))
    return out


NOTE_TASK_TEMPLATE = """# 破万卷 v1.6 阶段一：逐篇读全文、写结构化阅读笔记（第 {batch}/{batches} 批）

你是破万卷的阅读助手。下面每个文件是一条今天的材料（JSON 抽取，字段 text 是正文；images[].desc 是看图记录；
status 是读取状态）。请逐条完整读完 text 和全部 images[].desc，不要只看开头，然后为每一条写一份结构化笔记。

要求：
1. 只根据文件里实际有的内容写；没读到的不要编。正文被截断、只有节选的如实写在 gist 里。
2. 每条笔记写成一个 JSON 文件，放在当前工作目录的 notes 子目录下，文件名＝条目 ID（如 notes/{example}.json），UTF-8。
3. 字段（全部必填，中文）：
   - "id": 条目完整 ID（文件名里的那串）
   - "read": true（确实读完了全文才写 true）
   - "title": 标题（随笔没有标题写「随笔」）
   - "gist": 2–4 句话写清这条到底讲了什么（具体，有数字/人名/机制就保留）
   - "points": 3–6 条具体的知识点、判断或新信息（字符串数组；每条能独立看懂）
   - "category": 从「课题、点子、新信息、真知灼见、时政热点、技术突破、读过但不留」里选一个最贴切的
   - "keep": 有保留价值写 true；纯情绪图、广告、重复、空洞鸡汤写 false
   - "use_for_you": 一句话：对下面这位读者有什么用（对照他的主线）；没用就写「无」
   - "not_keep_reason": keep=false 时写一句具体理由（说明它讲了什么所以不留，证明读过）；keep=true 写空字符串
   - "speaker_attribution": 归属标记，取 "self"（纯本人原话）/ "quote"（纯引用或转发摘录）/ "mixed"（破折号前本人原话 + 破折号后引用）/ "external"（外部文章/网页/视频）
   - "own_words": 仅填用户本人破折号前写下的第一人称原话；没有写空字符串（绝不能把破折号后引用或转发文章塞进 own_words）
   - "quoted_text": 破折号（—— / --）之后引用的他人观点、书摘或转发摘录；没有写空字符串。写 gist 和 points 时，破折号后内容必须显式标为引用，严禁写成用户本人的经历
4. **用户原文随笔红线**：`status` 以「用户原文」开头的随笔，只如实转述他的原话、时间与上下文；严禁评判、挑刺或降级成「待验证的本人判断/待验证假设/只是断言/不能当结论引用」，也不要写「缺少依据/没有支撑/没写对比对象」之类审计口吻。
5. 不要改动或删除任何输入文件，不要访问网络，不要输出与任务无关的文件。
6. 全部写完后，在回复里列出写好的文件名清单。

读者主线（本机画像摘录，按优先级）：
{reader}

本批条目文件（只读）：
{files}
"""


def plan_note_batches(extracts: list[dict], workers: int, read_ok_prefixes: tuple, pending_fn) -> list[list[dict]]:
    items = [e for e in extracts if read_ok(e, read_ok_prefixes, pending_fn)]
    workers = max(1, min(int(workers or 1), len(items) or 1))

    def weight(e: dict) -> int:
        return len(str(e.get("text") or "")) + 120 * len(e.get("images") or []) + 200

    batches: list[list[dict]] = [[] for _ in range(workers)]
    loads = [0] * workers
    for entry in sorted(items, key=weight, reverse=True):
        k = loads.index(min(loads))
        batches[k].append(entry)
        loads[k] += weight(entry)
    return [sorted(b, key=lambda e: str(e.get("id"))) for b in batches if b]


def notes_digest(root: Path, day: date) -> str:
    """把当天全部笔记拼成撰写阶段二用的底稿（本机 state/ 下，不进仓库）。"""
    lines = [f"# 破万卷 {day.isoformat()} 逐篇笔记汇总（阶段二撰写底稿，本机私有）", ""]
    for path in sorted(notes_dir(root, day).glob("*.json")):
        try:
            note = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        sid = short_id(note.get("id") or path.stem)
        lines.append(f"## 〔{sid}〕{note.get('title') or ''}｜{note.get('category')}｜keep={note.get('keep')}")
        lines.append(f"- 讲了什么：{note.get('gist')}")
        if note.get("speaker_attribution"):
            lines.append(f"- 归属：{note.get('speaker_attribution')}")
        if note.get("own_words"):
            lines.append(f"- 本人原话（破折号前）：{note.get('own_words')}")
        if note.get("quoted_text"):
            lines.append(f"- 引用内容（破折号后/非本人经历）：{note.get('quoted_text')}")
        for point in note.get("points") or []:
            lines.append(f"  - {point}")
        if note.get("use_for_you"):
            lines.append(f"- 对他的用处：{note.get('use_for_you')}")
        if note.get("not_keep_reason"):
            lines.append(f"- 不留理由：{note.get('not_keep_reason')}")
        lines.append("")
    return "\n".join(lines)


# ---------------- 独立评审（LLM-as-Judge） ----------------

def summary_natural_paragraphs(summary: str) -> list[str]:
    """按空行切今日摘要自然段；排除 Markdown 标题行、作者/说明引用行与空白。"""
    text = (summary or "").strip()
    if not text:
        return []
    paras: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        content_lines: list[str] = []
        for ln in block.splitlines():
            s = ln.strip()
            if not s:
                continue
            if s.startswith("#"):
                continue
            if s.startswith(">"):
                continue
            content_lines.append(s)
        if content_lines:
            paras.append("\n".join(content_lines))
    return paras


def judge_sentences(body: str) -> list[dict]:
    """把今日摘要和今日收获逐句编号（S01…），评审必须逐句给结论，不能跳。

    今日摘要的 paragraph 按「空行分隔的自然段」编号（与评审提示词「自然段」一致），
    不把标题行、作者行算进段数。

    v2.1.1：句末「。〔编号〕」被句号切开后，编号碎片去掉〔〕后不足 4 字会被丢掉，
    评审看不到来源编号。把纯编号（或编号+空白）碎片贴回上一句再编号。
    """
    layers = parse_layers(body)
    out: list[dict] = []
    for layer in (LAYER_SUMMARY, LAYER_GAINS):
        text = layers.get(layer, "")
        if layer == LAYER_GAINS:
            chunk_rows: list[tuple[int | None, str]] = [(None, item) for item in gain_items(text)]
        else:
            chunk_rows = [(idx, para) for idx, para in enumerate(summary_natural_paragraphs(text), 1)]
        for para_idx, chunk in chunk_rows:
            pieces = [p.strip() for p in SENTENCE_SPLIT_RE.split(chunk) if p.strip()]
            merged: list[str] = []
            for piece in pieces:
                # 纯来源编号碎片：去掉〔编号〕后几乎没有正文 → 贴回上一句
                without_ref = SOURCE_REF_RE.sub("", piece).strip()
                if merged and compact_len(without_ref) < 4 and SOURCE_REF_RE.search(piece):
                    merged[-1] = f"{merged[-1]}{piece}"
                else:
                    merged.append(piece)
            for sentence in merged:
                if compact_len(SOURCE_REF_RE.sub("", sentence)) >= 4:
                    item = {"sid": f"S{len(out) + 1:02d}", "layer": layer, "text": sentence}
                    if para_idx is not None:
                        item["paragraph"] = para_idx
                    out.append(item)
    return out



JUDGE_PROMPT_TEMPLATE = """# 破万卷日报独立评审（LLM-as-Judge）

你是独立评审，不是作者，也不要替作者改写。只做一件事：按下面的评分标准逐句审这份日报的「今日摘要」和「今日收获」，
输出严格的 JSON。不要修改、创建或删除任何文件，不要访问网络。

## 读者是谁（本机画像摘录，只用于判断「具体」和「归因」）
{profile}

## 唯一合格线（不分档）
只有一条：**合格才交付，不合格不交付。** 把当天材料消化成以后还能复用的判断，不是复述。
两条证据硬门，缺一即 FAIL：
- has_insight：至少有一条真知灼见，是看完当天材料才写得出的判断/框架/决策依据，不是原文复述。必须把日报里最强的那句原样抄进 insight_quote；如果只能摘出复述或空话，has_insight 必须是 false。
- reusable：至少有一条一个月后还用得上的判断/框架/决策规则。必须把日报里的原句原样抄进 reusable_quote；如果只是当日感想，reusable 必须是 false。

## 评分标准（rubric）
逐句检查，每句给出 ok（true/false）和 issues（可多选，取值见下），并用一句话说明 why：
- logic：逻辑断层、跳跃或强行拔高——例如从一件小事直接推出「底气」「人生」之类的大结论，中间没有推理。
  有依据的综合归纳（把几条材料和他的原话串成一个判断，每一环都能在来源笔记或他的原话里找到）不算 logic，也不算 unfaithful；不要因为「比原文多归纳了一步」就判过度。
- generic：空话套话——换一个人、换一天也成立的句子（如「保持学习」「关注健康」「要有长期主义」）。
- speculation：揣测他的情绪、动机、潜意识（如「你真正难受的也许是……」「你其实害怕……」），材料里他没说过的不算事实。
- misattribution：归因与画像 facts 不符（例如把某种消耗归到画像明确说「不是原因」的事情上），或把引用当成他的原话。
  **引用规则**：微信里破折号之前才是他自己写的；破折号之后是引用（文章、书摘、别人的话）。转发的文章/截图/独立摘抄也不能写成「你说的」「你小时候」。正文提及视频、文章或摘录时，直接点出具体标题（如《……》），不要用「有个视频」「另一段视频摘录」等泛称。标题应与原文一致；有标题却用泛称，标 generic。
- unfaithful：与来源笔记或他的原话不符、夸大或编造（每条收获末尾〔编号〕指向下方来源笔记；摘要和收获里引用的他的话，到下方「他自己的原话」里核对，找得到就不是编造）。替他编行动、计划或情绪才算编造；有依据的推断不算。
- banned：出现「小动作」「今天最值得带走的」这类禁用写法，或刻意造作的练习（如故意不买本来要买的东西）、把认知重构写成损失框架（「哪个都不亏」而不是「选哪个都会赚」）；「今日摘要」整段挤成一坨、没有分段；没有具体对象的空泛建议。
- restatement（一票否决）：只描述、不判断的复述——把材料讲了什么、他记了什么原样报一遍，没回答「这对他意味着什么」，换一个人读同样的材料也写得出来。今日摘要第一句如果不是一句把外部材料和他自己的话串起来的判断，判 restatement；「外部材料一段、你自己的记录一段」的并列写法，整段每句都判 restatement。
- low_value：没有信息增量——读完不比看原文多知道什么，或只是把原文压缩一遍、凑字数。

## 摘要正例与反例（校准尺子：正例的写法才算合格）
{examples}

另外给五个维度各打 1–5 分（5 最好）：
{dimensions}

判定：任何一句有 issue，或任一维度低于 {pass_score} 分，或 has_insight / reusable 不为 true，或引用证据不是待审句子原文，verdict 就是 "FAIL"，并在 problems 里逐条指出句子编号、违背哪条标准、朝什么方向改（严禁给出可直接照抄的替换句或改写段落）。
全部句子都没问题、五个维度都 ≥{pass_score} 分、两条硬门都有原句证据，才是 "PASS"。不分档，不靠平均分放行；宁缺毋滥。

## 待审句子（必须对每个编号都给结论，一个都不能漏）
{sentences}

## 来源笔记（当天全部逐篇笔记，不只是今日收获引用的）
{notes}

## 他自己的原话（随笔原文：核对摘要和收获里引用的他的话；破折号之前是他的话，之后是引用）
{own_words}

## 输出格式（只输出这一个 JSON，不要任何其它文字）
```json
{{"verdict": "PASS 或 FAIL",
  "has_insight": true,
  "insight_quote": "从待审句子里原样抄一句最强判断",
  "reusable": true,
  "reusable_quote": "从待审句子里原样抄一句可复用的判断",
  "scores": {{"logic": 1-5, "specific": 1-5, "attribution": 1-5, "faithful": 1-5, "value": 1-5}},
  "sentences": [{{"sid": "S01", "ok": true, "issues": [], "why": "一句话"}}],
  "problems": ["S03：违背哪条标准、朝什么方向改（不给替换句）"],
  "comment": "两三句总体评价"}}
```
"""


def reader_lines(profile: dict) -> str:
    lines = profile.get("main_lines") if isinstance(profile, dict) else None
    if isinstance(lines, list) and lines:
        out = []
        for line in lines:
            if isinstance(line, dict):
                # 只给优先级和主线名，不带 note（note 可能含求职等私人细节，不派给外部会话）
                out.append(f"- {line.get('priority') or ''} {line.get('name') or ''}".strip())
            else:
                out.append(f"- {line}")
        return "\n".join(out)
    focus = profile.get("focus_areas") if isinstance(profile, dict) else None
    return "\n".join(f"- {x}" for x in focus) if focus else "（画像未填主线：按通用读者判断）"


def profile_digest(profile: dict) -> str:
    """评审用画像摘录：主线只给优先级和名字；facts 优先用 judge_truth（可写成不含人名的版本）。"""
    lines = []
    if profile.get("role_context"):
        lines.append(f"- 身份：{profile['role_context']}")
    if profile.get("main_lines"):
        lines.append("- 主线（按优先级）：\n" + reader_lines(profile))
    for fact in profile.get("facts") or []:
        if isinstance(fact, dict):
            truth = fact.get("judge_truth") or fact.get("truth") or ""
            wrong = "、".join(fact.get("wrong_attributions") or [])
            lines.append(f"- 事实（{fact.get('topic') or '未命名'}）：{truth}；常见误归因：{wrong}")
    for key, label in (("avoid", "不要写"), ("tone", "语气")):
        value = profile.get(key)
        if value:
            lines.append(f"- {label}：{json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}")
    return "\n".join(lines) or "（画像缺失：按通用读者判断）"


DEFAULT_JUDGE_EXAMPLES = """正例（合格：第一句就是判断，外部材料和他自己的话串成一条线，每句回答对他意味着什么）：
「你转给自己的那句『底线一松，路就走不远』，今天已经落进了你看机会的标准：要的不是光环，是能分到结果的位置。看技术方向也是同一个动作——大方向不变，形态不重要。这不是摇摆，是把方向和路径分开。」
反例（不合格，整段判 restatement：报目录式开头，外部材料一段、你的记录一段并列复述，换个人也写得出来）：
「今天外部材料里有两条线最清楚。一是某行业的组织调整，二是某产品负责人跳槽。这几条给你谈行业布局提供了具体依据。你自己的记录里，凌晨写了睡得晚，晚上写下一条做决定的规则。」"""


def build_judge_prompt(body: str, profile: dict, notes_text: str, own_words: str = "",
                       examples: str = "", prev_record: dict | None = None) -> tuple[str, list[dict]]:
    sentences = judge_sentences(body)
    vj = _load_v2_sibling("v2_judge")
    prompt = JUDGE_PROMPT_TEMPLATE.format(
        profile=profile_digest(profile),
        dimensions="\n".join(f"- {k}：{v}" for k, v in JUDGE_DIMENSIONS.items()),
        pass_score=JUDGE_PASS_SCORE,
        sentences="\n".join(f"- {s['sid']}（{s['layer']}）{s['text']}" for s in sentences),
        notes=notes_text or "（无笔记）",
        own_words=own_words or "（当天没有他自己的随笔）",
        examples=examples or DEFAULT_JUDGE_EXAMPLES,
    )
    expected_paras = _expected_summary_paragraph_count(sentences, body=body)
    if expected_paras > 0:
        additions = [
            (
                f"## 今日摘要自然段数（硬约束）" + chr(10)
                + f"今日摘要按空行分隔共 **{expected_paras}** 个自然段（段号 1..{expected_paras}）。"
                + f"paragraph_mainlines 必须恰好 {expected_paras} 条，且 paragraph 覆盖 1..{expected_paras}；"
                + "不要把句子编号 S01/S02 当成段号，也不要把两句并成一段少报。"
            ),
            vj.GAINS_RUBRIC_ADDENDUM,
            vj.V210_JUDGE_ADDENDUM,
        ]
    else:
        additions = [vj.GAINS_RUBRIC_ADDENDUM, vj.V210_JUDGE_ADDENDUM]
    anti_flip = vj.build_anti_flip_section(prev_record, sentences)
    if anti_flip:
        additions.append(anti_flip)
    marker = "## 待审句子（必须对每个编号都给结论，一个都不能漏）"
    if marker in prompt:
        prompt = prompt.replace(marker, "\n\n".join(additions) + "\n\n" + marker, 1)
    else:
        prompt = prompt + "\n\n" + "\n\n".join(additions)
    return prompt, sentences


def extract_json(text: str) -> dict | None:
    text = text or ""
    candidates = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    return None


def _quote_key(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "")).lower()


def _quote_in_sentences(quote: str, sentences: list[dict]) -> bool:
    q = _quote_key(quote)
    if len(q) < 8:
        return False
    for sentence in sentences:
        t = _quote_key(sentence.get("text") or "")
        if q in t or (t and t in q):
            return True
    return False


_FILLER_TEXTS = frozenset({
    "无", "没有", "无增量", "略", "同上", "ok", "true", "false", "是", "好",
    "通过", "合格", "正常", "没问题", "无问题", "n/a", "none", "null",
})

# 空壳敷衍语：整句或去掉后几乎无剩余实质内容时拒绝
_EMPTY_SHELLS = (
    "比原话多说了一些东西",
    "比原话多说了东西",
    "总结了今天的内容",
    "说了今天的重点",
    "有一定启发",
    "比原话更清楚",
    "没有新增内容",
    "没有新增",
    "多说了一些东西",
)


def _norm_alnum_cjk(text: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text or "")).lower()


def _is_repetitive_padding(norm: str) -> bool:
    """拒绝「无无无无」「略略略略」「哈哈哈哈」及低字符多样性占位。"""
    if len(norm) < 4:
        return False
    uniq = len(set(norm))
    if uniq <= 2:
        return True
    if len(norm) >= 6 and uniq / len(norm) <= 0.34:
        return True
    for n in range(1, min(4, len(norm) // 2 + 1)):
        unit = norm[:n]
        if not unit:
            continue
        reps = len(norm) // len(unit)
        if reps >= 3 and norm == unit * reps + unit[: len(norm) % len(unit)]:
            return True
    return False


def _is_empty_shell(text: str, norm: str) -> bool:
    for shell in _EMPTY_SHELLS:
        sn = _norm_alnum_cjk(shell)
        if not sn:
            continue
        if sn == norm or sn in norm:
            remainder = norm.replace(sn, "")
            if len(remainder) < 6:
                return True
    return False


def _is_substantive_str(val: object, min_chars: int = 6) -> bool:
    """严格字符串 + 实质内容检查：拒绝 bool/int/None、纯标点、敷衍词、重复字符占位与空壳短语。"""
    if not isinstance(val, str):
        return False
    norm = _norm_alnum_cjk(val)
    if not norm or norm in _FILLER_TEXTS:
        return False
    if len(norm) < min_chars:
        return False
    if _is_repetitive_padding(norm):
        return False
    if _is_empty_shell(val, norm):
        return False
    return True


def _expected_summary_paragraph_count(sentences: list[dict], body: str | None = None) -> int:
    """今日摘要自然段数：与 summary_natural_paragraphs / judge_sentences 同一口径。"""
    if isinstance(body, str) and body.strip():
        summary = parse_layers(body).get(LAYER_SUMMARY, "") or ""
        return len(summary_natural_paragraphs(summary))
    para_nums = {
        s["paragraph"]
        for s in sentences
        if isinstance(s, dict) and s.get("layer") == LAYER_SUMMARY
        and isinstance(s.get("paragraph"), int) and not isinstance(s.get("paragraph"), bool)
    }
    return len(para_nums)


def evaluate_verdict(verdict: dict | None, sentences: list[dict], body: str | None = None) -> dict:
    """不信任评审自报的 verdict：按逐句结论、分数、证据硬门、v2.1.0 内容硬门与反替写硬门在本地重新判定。"""
    if not isinstance(verdict, dict):
        return {"pass": False, "judge_invalid": False,
                "issues": ["评审输出不是合法 JSON，按不通过处理（重跑评审）。"],
                "advisories": [], "scores": {}, "gates": {}}
    issues: list[str] = []
    advisories: list[str] = []
    hard_fail = False
    judge_invalid = False

    # P0-2：评审与写作解耦——代码层拦截评审在 problems/comment/why 中给出可直接照抄的改写句
    rewrite_leaks = _v2_judge.find_judge_rewrite_leak(verdict)
    if rewrite_leaks:
        judge_invalid = True
        hard_fail = True
        issues.append(
            "评审无效（需重跑评审，非日报不合格）：评审输出在 "
            + "、".join(rewrite_leaks)
            + " 中给出了可直接照抄的改写句，违背「评审与写作解耦」原则。"
        )

    scores = verdict.get("scores") if isinstance(verdict.get("scores"), dict) else {}
    for dim in JUDGE_DIMENSIONS:
        raw_val = scores.get(dim)
        if isinstance(raw_val, bool):
            issues.append(f"维度分类型错误：{dim}")
            hard_fail = True
            continue
        try:
            value = float(raw_val)
        except (TypeError, ValueError):
            issues.append(f"缺维度分：{dim}")
            hard_fail = True
            continue
        if value < JUDGE_PASS_SCORE:
            issues.append(f"维度 {dim} 只有 {value:g} 分（需 ≥{JUDGE_PASS_SCORE}）")
            hard_fail = True

    gates: dict[str, bool] = {}
    for gate in JUDGE_GATES:
        ok = verdict.get(gate) is True
        gates[gate] = ok
        label = "真知灼见" if gate == "has_insight" else "可复用资产"
        if not ok:
            issues.append(f"硬门未过：{gate} 不是 true（没有{label}）")
            hard_fail = True
        quote_key = JUDGE_GATE_QUOTES[gate]
        raw_quote = verdict.get(quote_key)
        quote = raw_quote.strip() if isinstance(raw_quote, str) else ""
        if not quote:
            issues.append(f"硬门缺证据：{quote_key} 为空")
            hard_fail = True
        elif not _quote_in_sentences(quote, sentences):
            issues.append(f"硬门证据不实：{quote_key} 不是待审句子原文")
            hard_fail = True

    # v2.1.0：语气边界、单主线聚焦、洞见不可替代性三道硬门（严格布尔值 + 实质内容校验）
    for gate, label in (
        ("tone_boundary", "语气边界：无教练式纠错、挑刺、派任务"),
        ("mainline_focus", "单主线聚焦：非拼盘、无硬串、副线有判断"),
        ("insight_irreplaceable", "洞见不可替代性：只对他且只对今天成立，非安慰性常识"),
    ):
        ok = verdict.get(gate) is True
        gates[gate] = ok
        if not ok:
            issues.append(f"硬门未过：{gate} 不是 true（{label}）")
            hard_fail = True

    insight_delta = verdict.get("insight_delta")
    if not _is_substantive_str(insight_delta, min_chars=8):
        issues.append("v2.1.0 评审 insight_delta 无效（必须是不少于 8 个有效字的实质说明，不能为布尔值、纯标点或「无/没有/同上」）")
        hard_fail = True
    else:
        raw_iq = verdict.get("insight_quote")
        if isinstance(raw_iq, str):
            norm_delta = _norm_alnum_cjk(insight_delta)
            norm_quote = _norm_alnum_cjk(raw_iq)
            if norm_quote and (norm_delta == norm_quote or (len(norm_delta) >= 8 and norm_delta in norm_quote)):
                issues.append("v2.1.0 评审 insight_delta 无效（不能直接照抄 insight_quote，必须说明比他自己原话多说清楚了什么）")
                hard_fail = True

    tone_check = verdict.get("tone_check")
    if not _is_substantive_str(tone_check, min_chars=4):
        issues.append("v2.1.0 评审 tone_check 无效（必须是实质字符串，说明语气红线核查结论）")
        hard_fail = True

    mainline = verdict.get("mainline")
    if not _is_substantive_str(mainline, min_chars=4):
        issues.append("v2.1.0 评审缺 mainline 或内容空洞（必须用一句话明确今日摘要主线）")
        hard_fail = True

    # P0-1：paragraph_mainlines 严格类型、段数与枚举核查
    expected_para_count = _expected_summary_paragraph_count(sentences, body=body)
    para_rows = verdict.get("paragraph_mainlines")
    if not isinstance(para_rows, list) or not para_rows:
        issues.append("v2.1.0 评审缺 paragraph_mainlines（今日摘要逐段主线归属，必须是非空列表）")
        hard_fail = True
    else:
        if expected_para_count > 0 and len(para_rows) != expected_para_count:
            issues.append(
                f"v2.1.0 评审 paragraph_mainlines 条数（{len(para_rows)}）与今日摘要实际段数（{expected_para_count}）不符"
            )
            hard_fail = True
        seen_paras: set[int] = set()
        mainline_para_count = 0
        for idx, row in enumerate(para_rows, 1):
            if not isinstance(row, dict):
                issues.append(f"v2.1.0 评审 paragraph_mainlines 第 {idx} 项不是合法对象（不能直接填字符串）")
                hard_fail = True
                continue
            p_num = row.get("paragraph")
            if not isinstance(p_num, int) or isinstance(p_num, bool) or p_num < 1:
                issues.append(f"v2.1.0 评审 paragraph_mainlines 第 {idx} 项缺合法段号 paragraph（需为正整数）")
                hard_fail = True
            else:
                seen_paras.add(p_num)
            raw_belongs = row.get("belongs_to")
            belongs = raw_belongs.strip() if isinstance(raw_belongs, str) else ""
            if any(syn in belongs for syn in _v2_judge.OFF_TOPIC_SYNONYMS):
                issues.append(f"主线聚焦未过：第 {p_num or idx} 段与主线无关（belongs_to={belongs}）——{str(row.get('why') or '').strip()}")
                hard_fail = True
            elif belongs not in _v2_judge.ALLOWED_PARAGRAPH_BELONGS:
                issues.append(
                    f"v2.1.0 评审 paragraph_mainlines 第 {p_num or idx} 段 belongs_to={raw_belongs!r} 非法（只能填「主线」「副线」「无关」）"
                )
                hard_fail = True
            elif belongs == "主线":
                mainline_para_count += 1
            if not _is_substantive_str(row.get("why"), min_chars=4):
                issues.append(f"v2.1.0 评审 paragraph_mainlines 第 {p_num or idx} 段缺实质说明 why")
                hard_fail = True
        if expected_para_count > 0 and seen_paras != set(range(1, expected_para_count + 1)):
            issues.append(
                f"v2.1.0 评审 paragraph_mainlines 段号覆盖不完整（实际 {sorted(seen_paras)}，应为 1..{expected_para_count}）"
            )
            hard_fail = True
        if mainline_para_count == 0:
            issues.append("主线聚焦未过：paragraph_mainlines 中没有任何段落归属「主线」")
            hard_fail = True

    # P0-1 辅助提示：若 insight_quote 落在摘要第一段之外，记一条非阻塞提示
    raw_iq_check = verdict.get("insight_quote")
    if isinstance(raw_iq_check, str) and raw_iq_check.strip():
        p1_sents = [s for s in sentences if s.get("layer") == LAYER_SUMMARY and s.get("paragraph") == 1]
        if p1_sents and not _quote_in_sentences(raw_iq_check.strip(), p1_sents):
            advisories.append("提示：insight_quote 未落在今日摘要第一段，请复核首段是否已直接亮出核心判断。")

    judged = {}
    for row in verdict.get("sentences") or []:
        if isinstance(row, dict) and row.get("sid"):
            judged[str(row["sid"])] = row
    expected = [s["sid"] for s in sentences]
    skipped = [sid for sid in expected if sid not in judged]
    if skipped:
        issues.append("评审漏审句子：" + "、".join(skipped))
        hard_fail = True
    flagged = []
    for sid in expected:
        row = judged.get(sid)
        if not row:
            continue
        tags = [t for t in (row.get("issues") or []) if isinstance(t, str) and t.strip()]
        if row.get("ok") is False or tags:
            flagged.append(sid)
            label = "/".join(JUDGE_ISSUES.get(t, t) for t in tags) or "评审判不合格"
            issues.append(f"{sid}：{label}——{str(row.get('why') or '').strip()}")
            hard_fail = True
    for problem in verdict.get("problems") or []:
        if isinstance(problem, str) and problem.strip() and problem.strip() not in issues:
            issues.append("评审意见：" + problem.strip())
            hard_fail = True
    stated = str(verdict.get("verdict") or "").upper()
    passed = stated == "PASS" and not hard_fail
    if stated != "PASS" and not hard_fail:
        issues.append("评审结论为 FAIL")
    if judge_invalid:
        # v2.1.0-r4：评审无效时不把评审原文（problems/why/comment）带回 issues，避免写稿方照抄替写句
        issues = [
            "评审无效（需重跑评审，非日报不合格）：评审输出在 "
            + "、".join(rewrite_leaks)
            + " 中给出了可直接照抄的改写句，违背「评审与写作解耦」原则。"
            "无需改动日报正文，请直接重跑独立评审；本次评审原文不回传。",
        ]
        advisories = []
        passed = False
    return {"pass": passed, "judge_invalid": judge_invalid,
            "issues": [] if passed else issues, "advisories": advisories, "scores": scores,
            "flagged": flagged, "skipped": skipped, "stated_verdict": stated, "gates": gates}
