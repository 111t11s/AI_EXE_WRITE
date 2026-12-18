"""全书确定性体检：不调用模型，只做可复现的统计与比对。

移植自 chinese-novelist-skill 的审读引擎（`scripts/visual/analysis.mjs`），
裁成适合本项目的八项：章号连续性、引号配对、字数区间、节奏突变、对话占比、
人物断档、章末钩子形态、重复短语；另外补一项「事后摘要覆盖」。

所有函数都是纯函数，输入是数据库里已经取好的行，方便单测。
"""

import json
import re
from collections import Counter

from api.chapter_health import (HOOK_MAX_CHARS, HOOK_MAX_SENTENCES, cjk_count, ending_shape,
                                quote_balance, visible_length)

RHYTHM_HIGH = 1.45
RHYTHM_LOW = 0.62
DIALOGUE_MEDIAN_FLOOR = 0.12
PRESENCE_GAP = 4
PRESENCE_PRIOR = 3
REPEAT_FLOOR = 8
REPEAT_MIN_LEN, REPEAT_MAX_LEN = 4, 12
MIN_CHAPTER_CHARS = 600

CHECK_NAMES = [
    ("numbering", "章号连续性"), ("quote", "引号配对"), ("words", "字数区间"),
    ("rhythm", "节奏突变"), ("dialogue", "对话占比"), ("presence", "人物断档"),
    ("ending", "章末钩子"), ("repeats", "短语重复"), ("summary", "摘要覆盖"),
    ("numbers", "自报数字"), ("shape", "开篇与钩子"), ("fact", "事实矛盾"), ("voice", "人物声音"),
    ("consistency", "一致性核对"), ("self_check", "正文自校验"), ("review", "审读建议"),
    ("conformance", "章节符合度"), ("canon", "正典规则"),
]
LEVEL_ORDER = {"fix": 0, "advise": 1, "note": 2}

CHINESE_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
                  "六": 6, "七": 7, "八": 8, "九": 9}
NUMBER_WORDS = r"[0-9]+|[一二三四五六七八九十百千零两]+"
# 「明天见」只有三个字 / 八个字的「密旨内容」
SELF_REPORT_AFTER = re.compile(r"「([^」]{1,60})」[^。！？\n]{0,10}?(?:只有|共计|一共|总共|恰好)?\s*(" + NUMBER_WORDS + r")\s*个字")
SELF_REPORT_BEFORE = re.compile(r"(" + NUMBER_WORDS + r")\s*个字的[「“]([^」”]{1,60})[」”]")


def parse_number(text: str) -> int | None:
    """解析「八」「十二」「两」「20」这类计数；失败返回 None。"""
    text = (text or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total = section = number = 0
    for char in text:
        if char in CHINESE_DIGITS:
            number = CHINESE_DIGITS[char]
        elif char == "十":
            section += (number or 1) * 10
            number = 0
        elif char == "百":
            section += (number or 1) * 100
            number = 0
        elif char == "千":
            section += (number or 1) * 1000
            number = 0
        else:
            return None
    return total + section + number


def count_chars(text: str) -> int:
    """数引文里"看得见的字"：去掉标点与空白后按字符计。"""
    return len(re.sub(r"[\s。！？…，、；：,.!?;:\"'“”‘’「」『』—\-]", "", text or ""))


def self_reported_number_issues(chapter_number: int, content: str) -> list[dict]:
    """正文自己报出的字数要实地数一遍，避免「八个字」其实是六个字。"""
    findings = []
    text = content or ""
    for match in SELF_REPORT_AFTER.finditer(text):
        quote, declared = match.group(1), parse_number(match.group(2))
        if declared is None:
            continue
        actual = count_chars(quote)
        if actual != declared:
            findings.append({"level": "fix", "kind": "numbers", "chapter": chapter_number,
                             "title": f"第 {chapter_number} 章 自报数字",
                             "detail": f"正文说「{quote}」有 {declared} 个字，实际 {actual} 个字。"})
    for match in SELF_REPORT_BEFORE.finditer(text):
        declared, quote = parse_number(match.group(1)), match.group(2)
        if declared is None:
            continue
        actual = count_chars(quote)
        if actual != declared:
            findings.append({"level": "fix", "kind": "numbers", "chapter": chapter_number,
                             "title": f"第 {chapter_number} 章 自报数字",
                             "detail": f"正文说「{quote}」有 {declared} 个字，实际 {actual} 个字。"})
    return findings


def dialogue_ratio(text: str) -> float:
    total = cjk_count(text)
    if not total:
        return 0.0
    spoken = sum(cjk_count(run) for run in re.findall(r"「([^」]*)」", text or ""))
    return spoken / total


def repeated_phrases(texts, limit: int = 8) -> list[dict]:
    """反复出现的非标点片段（≥4 汉字、出现 ≥REPEAT_FLOOR 次），用于提醒母题收敛。"""
    runs = []
    for text in texts:
        runs.extend(run for run in re.split(r"[^一-鿿]+", text or "") if len(run) >= REPEAT_MIN_LEN)
    counts = Counter()
    for run in runs:
        for at in range(0, len(run) - REPEAT_MIN_LEN + 1):
            gram = run[at:at + REPEAT_MIN_LEN]
            counts[gram] += 1
    # 只保留仍高频的最长形态：长度不足 MIN 的窗口已被更长的计数覆盖
    frequent = {gram: count for gram, count in counts.items() if count >= REPEAT_FLOOR}
    longest = {}
    for gram, count in frequent.items():
        keep = True
        for other in list(longest):
            if gram in other:
                keep = False
                break
        if keep:
            for other in [key for key in longest if key in gram]:
                del longest[other]
            longest[gram] = count
    return sorted(({"phrase": gram, "count": count} for gram, count in longest.items()),
                  key=lambda row: (-row["count"], -len(row["phrase"])))[:limit]


def numbering_issues(numbers) -> list[str]:
    numbers = [int(value) for value in numbers if value is not None]
    if not numbers:
        return []
    seen = Counter(numbers)
    issues = []
    duplicates = sorted(number for number, count in seen.items() if count > 1)
    if duplicates:
        issues.append(f"章号重复：第 {('、'.join(str(value) for value in duplicates))} 章")
    missing = [value for value in range(1, max(numbers) + 1) if value not in seen]
    if missing:
        issues.append(f"章号断档：缺第 {('、'.join(str(value) for value in missing))} 章")
    return issues


def median_of(values):
    values = [value for value in values if value]
    if not values:
        return None
    return sorted(values)[len(values) // 2]


def rhythm_flags(rows, minimum: int | None = None) -> list[dict]:
    """字数与全书中位数偏离过多，或低于单章下限。"""
    words = [row["word_count"] for row in rows if row.get("word_count")]
    median = median_of(words)
    findings = []
    for row in rows:
        count = row.get("word_count") or 0
        if not count:
            continue
        if minimum and count < minimum:
            findings.append({"level": "fix", "kind": "words", "chapter": row["chapter_number"],
                             "title": f"第 {row['chapter_number']} 章 {row.get('title') or ''}".strip(),
                             "detail": f"本章 {count} 字，低于单章下限 {minimum} 字。"})
            continue
        if median and median >= 1000:
            drift = count / median
            if drift >= RHYTHM_HIGH or drift <= RHYTHM_LOW:
                relation = "明显长于" if drift > 1 else "明显短于"
                findings.append({"level": "advise", "kind": "rhythm", "chapter": row["chapter_number"],
                                 "title": f"第 {row['chapter_number']} 章 {row.get('title') or ''}".strip(),
                                 "detail": f"本章 {count} 字，{relation}全书节奏（中位约 {median} 字）；若非刻意安排，检查是否失衡。"})
    return findings


def presence_gaps(chapters, characters) -> list[dict]:
    """档案里有戏份的角色，连续 ≥4 章没露面（结尾消失不算断档，另有"后段缺席"语义留待扩展）。"""
    texts = [(row.get("content") or "") for row in chapters]
    numbers = [row["chapter_number"] for row in chapters]
    findings = []
    for character in characters:
        name = (character.get("name") or "").strip()
        if len(name) < 2 or not texts:
            continue
        labels = [name, *[str(item) for item in (character.get("aliases") or []) if str(item).strip()]]
        # 别名也算出场，避免只写「陈哥」的章节被误判为断档。
        counts = [sum(text.count(label) for label in labels) for text in texts]
        if sum(counts) < PRESENCE_PRIOR:
            continue
        index = seen = 0
        while index < len(counts):
            if counts[index]:
                seen += counts[index]
                index += 1
                continue
            start = index
            while index < len(counts) and not counts[index]:
                index += 1
            length = index - start
            if length >= PRESENCE_GAP and seen >= PRESENCE_PRIOR and index < len(counts):
                findings.append({
                    "level": "advise", "kind": "presence", "chapter": numbers[start],
                    "title": f"「{name}」断档",
                    "detail": f"第 {numbers[start]}–{numbers[index - 1]} 章连续 {length} 章未出场，"
                              f"此前已有戏份；若为刻意留白可忽略。"})
    return findings


def ending_flags(chapters) -> list[dict]:
    findings = []
    for row in chapters:
        content = row.get("content") or ""
        if not content.strip():
            continue
        shape = ending_shape(content)
        if shape["sentences"] > HOOK_MAX_SENTENCES or shape["chars"] > HOOK_MAX_CHARS:
            findings.append({"level": "note", "kind": "ending", "chapter": row["chapter_number"],
                             "title": f"第 {row['chapter_number']} 章 {row.get('title') or ''}".strip(),
                             "detail": f"章末段 {shape['sentences']} 句 / {shape['chars']} 字，"
                                       f"建议钩子独立成段、尽量一句。"})
    return findings


def shape_flags(chapters) -> list[dict]:
    """规划应给出开篇/钩子形态；缺标注时体检无法核对，给提示而不是错误。"""
    findings = []
    for row in chapters:
        if not (row.get("content") or "").strip():
            continue
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        if not (row.get("opening_type") or "").strip():
            findings.append({"level": "note", "kind": "shape", "chapter": number, "title": title,
                             "detail": "本章没有标注章首引子类型；重新规划时可补 opening_type，方便核对开篇是否成立。"})
        if not (row.get("hook_type") or "").strip():
            findings.append({"level": "note", "kind": "shape", "chapter": number, "title": title,
                             "detail": "本章没有标注章末钩子类型；重新规划时可补 hook_type，体检才能核对钩子形态。"})
    return findings

def fact_conflict_flags(chapters) -> list[dict]:
    """事后摘要登记的事实矛盾：数字/时间线/物品归属对不上，属于必须处理的硬伤。"""
    findings = []
    for row in chapters:
        conflicts = row.get("fact_conflicts") or []
        if isinstance(conflicts, str):
            try:
                conflicts = json.loads(conflicts)
            except (TypeError, ValueError):
                continue
        if not isinstance(conflicts, list):
            continue
        if not conflicts:
            continue
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        for item in conflicts[:5]:
            detail = f"与事实「{item.get('name', '')}」矛盾"
            if item.get("fact_value"):
                detail += f"（登记为 {item['fact_value']}）"
            if item.get("conflict"):
                detail += f"：{item['conflict']}"
            findings.append({"level": "fix", "kind": "fact", "chapter": number, "title": title,
                             "detail": detail})
    return findings

VOICE_MIN_OCCURRENCES = 15


def char_catchphrases(speech_style: str) -> list[str]:
    """从人物的说话方式里取「」内的口头禅，和审读引擎用的是同一套启发式。"""
    phrases = []
    for quoted in re.findall(r"「([^」]{1,14})」", speech_style or ""):
        phrase = re.sub(r"[。！？…，、；：\s]", "", quoted)
        if 1 <= len(phrase) <= 14 and phrase not in phrases:
            phrases.append(phrase)
    return phrases


def voice_flags(chapters, characters) -> list[dict]:
    """人物声音：登记了口头禅却全书 0 次，或出现得过多变成机械复读。"""
    findings = []
    texts = [(row.get("content") or "") for row in chapters]
    written = [(row["chapter_number"], text) for row, text in zip(chapters, texts) if text.strip()]
    if not written:
        return findings
    for character in characters:
        phrases = char_catchphrases(character.get("speech_style") or "")
        if not phrases:
            continue
        for phrase in phrases:
            total = sum(text.count(phrase) for _, text in written)
            name = character.get("name") or "未命名角色"
            if total == 0:
                findings.append({"level": "note", "kind": "voice", "chapter": written[0][0],
                                 "title": f"「{name}」口头禅未见落实",
                                 "detail": f"档案里登记了口头禅「{phrase}」，但正文里一次都没出现；"
                                           "若人物已出场，检查是否把所有人都写成了同一种口语。"})
            elif total >= VOICE_MIN_OCCURRENCES:
                findings.append({"level": "note", "kind": "voice", "chapter": None,
                                 "title": f"「{name}」口头禅偏密",
                                 "detail": f"口头禅「{phrase}」全书出现 {total} 次，注意是否沦为机械复读。"})
    return findings

CONSISTENCY_LEVEL = {"major": "fix", "minor": "advise"}


def consistency_findings(consistency) -> list[dict]:
    """把最近一次一致性核对的问题并进体检，让体检成为全书健康总览。"""
    issues = (consistency or {}).get("issues") or []
    findings = []
    for issue in issues[:20]:
        evidence = issue.get("evidence") or []
        chapter = None
        if evidence:
            chapter = evidence[0].get("chapter_number")
        title = issue.get("title") or "一致性问题"
        explanation = issue.get("explanation") or ""
        findings.append({
            "level": CONSISTENCY_LEVEL.get(str(issue.get("severity")), "advise"),
            "kind": "consistency",
            "chapter": chapter,
            "title": f"一致性 · {title}",
            "detail": f"[{issue.get('category') or 'other'}] {explanation[:240]}",
        })
    return findings


def consistency_coverage_findings(consistency) -> list[dict]:
    """书级核对后正文又发生变化时，提醒重新核对，而不是继续沿用旧结论。"""
    if (consistency or {}).get("scope") != "book":
        return []
    coverage = consistency.get("coverage") or {}
    findings = []
    stale = coverage.get("stale_chapter_numbers") or []
    never = coverage.get("never_chapter_numbers") or []
    if stale:
        numbers = "、".join(str(number) for number in stale[:20])
        findings.append({"level": "fix", "kind": "consistency", "chapter": None,
                         "title": "全书一致性核对已过期",
                         "detail": f"第 {numbers} 章在书级核对后发生变化，需重新运行全书一致性核对。"})
    if never:
        numbers = "、".join(str(number) for number in never[:20])
        findings.append({"level": "fix", "kind": "consistency", "chapter": None,
                         "title": "章节尚未纳入书级核对",
                         "detail": f"第 {numbers} 章没有出现在最近一次书级核对中。"})
    return findings

def _clip(text, limit=200) -> str:
    return str(text or "").strip()[:limit]


def self_check_flags(chapters) -> list[dict]:
    """把正文保存后自校验的差异并入体检，避免只留在任务 warning 里。"""
    findings = []
    for row in chapters:
        state = row.get("check_state") if isinstance(row.get("check_state"), dict) else {}
        notes = (state.get("self_check") or {}).get("notes") or []
        if not isinstance(notes, list):
            continue
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        for note in notes:
            text = _clip(note)
            if text:
                findings.append({"level": "advise", "kind": "self_check", "chapter": number,
                                 "title": title, "detail": f"自校验差异：{text}"})
    return findings


def review_flags(chapters) -> list[dict]:
    """把已保存的审读报告建议并入体检。"""
    findings = []
    for row in chapters:
        state = row.get("check_state") if isinstance(row.get("check_state"), dict) else {}
        report = (state.get("review") or {}).get("report")
        if not isinstance(report, dict):
            continue
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        issues = report.get("issues") if isinstance(report.get("issues"), list) else []
        for issue in issues[:12]:
            if not isinstance(issue, dict):
                continue
            level = "fix" if issue.get("severity") == "major" else "advise"
            detail = (f"依据：{_clip(issue.get('evidence'), 90)}；"
                      f"建议：{_clip(issue.get('suggestion'), 110)}")
            findings.append({"level": level, "kind": "review", "chapter": number,
                             "title": f"{title} 审读建议", "detail": detail})
        if not issues and report.get("verdict") == "revise":
            findings.append({"level": "advise", "kind": "review", "chapter": number,
                             "title": f"{title} 审读建议",
                             "detail": f"审读判定建议修改：{_clip(report.get('summary'))}"})
    return findings


def conformance_flags(chapters) -> list[dict]:
    """把已保存的章节符合度报告并入体检。"""
    findings = []
    for row in chapters:
        state = row.get("check_state") if isinstance(row.get("check_state"), dict) else {}
        report = (state.get("conformance") or {}).get("report")
        if not isinstance(report, dict):
            continue
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        issues = report.get("issues") if isinstance(report.get("issues"), list) else []
        for issue in issues[:12]:
            if not isinstance(issue, dict):
                continue
            level = "fix" if issue.get("severity") == "major" else "advise"
            detail = (f"[{issue.get('category') or 'other'}] {_clip(issue.get('title'), 60)}："
                      f"{_clip(issue.get('evidence'), 90)}；建议：{_clip(issue.get('suggestion'), 110)}")
            findings.append({"level": level, "kind": "conformance", "chapter": number,
                             "title": f"{title} 符合度", "detail": detail})
        if not issues and report.get("verdict") in {"partial", "off_track"}:
            findings.append({"level": "advise", "kind": "conformance", "chapter": number,
                             "title": f"{title} 符合度",
                             "detail": f"符合度判定：{report.get('verdict')}；{_clip(report.get('summary'))}"})
    return findings


def build_health_report(chapters, characters, minimum: int | None = None, consistency=None, canon=None) -> dict:
    """chapters 需含 chapter_number/title/content/word_count/actual_summary/status，按章号升序。"""
    chapters = sorted(chapters, key=lambda row: row["chapter_number"])
    written = [row for row in chapters if (row.get("content") or "").strip()]
    findings = []

    for detail in numbering_issues(row["chapter_number"] for row in chapters):
        findings.append({"level": "fix", "kind": "numbering", "chapter": None, "title": "章号连续性", "detail": detail})

    for row in written:
        content = row["content"]
        number = row["chapter_number"]
        title = f"第 {number} 章 {row.get('title') or ''}".strip()
        balance = quote_balance(content)
        if not balance["balanced"]:
            findings.append({"level": "fix", "kind": "quote", "chapter": number, "title": title,
                             "detail": f"引号不配对（{('、'.join(balance['broken']))} 数量不等），对话排版需要修。"})
        count = visible_length(content)
        if count < MIN_CHAPTER_CHARS:
            findings.append({"level": "fix", "kind": "words", "chapter": number, "title": title,
                             "detail": f"本章 {count} 字，低于单章最低 {MIN_CHAPTER_CHARS} 字。"})
        word_range = row.get("word_range")
        if isinstance(word_range, dict) and word_range.get("min") and word_range.get("max"):
            low, high = int(word_range["min"]), int(word_range["max"])
            if not low <= count <= high:
                findings.append({"level": "advise", "kind": "words", "chapter": number, "title": title,
                                 "detail": f"本章 {count} 字，不在生成时使用的 {low}—{high} 字区间内。"})
        if not (row.get("actual_summary") or "").strip():
            findings.append({"level": "note", "kind": "summary", "chapter": number, "title": title,
                             "detail": "本章已有正文但没有事后摘要，下一章只能沿用计划摘要；可点「生成事后摘要」补上。"})

    findings.extend(fact_conflict_flags(chapters))
    findings.extend(self_check_flags(chapters))
    findings.extend(review_flags(chapters))
    findings.extend(conformance_flags(chapters))
    findings.extend(voice_flags(chapters, characters))
    findings.extend(consistency_findings(consistency))
    findings.extend(consistency_coverage_findings(consistency))
    for item in (canon or {}).get("findings") or []:
        findings.append({"level": item.get("level") or "note", "kind": "canon",
                         "chapter": item.get("chapter"), "title": item.get("title") or "正典规则",
                         "detail": item.get("detail") or "", "rule_id": item.get("rule_id"),
                         "assertion_ids": item.get("assertion_ids") or []})
    findings.extend(shape_flags(chapters))
    findings.extend(rhythm_flags(chapters, minimum))
    findings.extend(ending_flags(chapters))
    findings.extend(presence_gaps(chapters, characters))
    for row in written:
        findings.extend(self_reported_number_issues(row["chapter_number"], row["content"]))

    ratios = [(row["chapter_number"], dialogue_ratio(row["content"])) for row in written]
    median_ratio = median_of([ratio for _, ratio in ratios if ratio])
    if median_ratio and median_ratio >= DIALOGUE_MEDIAN_FLOOR:
        for number, ratio in ratios:
            if ratio and ratio < median_ratio * 0.4:
                findings.append({"level": "advise", "kind": "dialogue", "chapter": number,
                                 "title": f"第 {number} 章", "detail":
                                 f"对话仅占 {round(ratio * 100)}%，远低于全书中位 {round(median_ratio * 100)}%；"
                                 "若非刻意静场，检查是否叙述过载。"})

    repeats = repeated_phrases([row["content"] for row in written])
    if repeats and repeats[0]["count"] >= REPEAT_FLOOR:
        findings.append({"level": "note", "kind": "repeats", "chapter": None, "title": "高频重复短语",
                         "detail": f"最高频「{repeats[0]['phrase']}」出现 {repeats[0]['count']} 次；"
                                   "若没有递进新义，按文风基准应收敛。"})

    # 给每条结论补上章节 ID，前端「跳到本章」才能直接定位。
    chapter_ids = {row["chapter_number"]: row.get("id") for row in chapters if row.get("id") is not None}
    for finding in findings:
        number = finding.get("chapter")
        if number is not None:
            finding["chapter_id"] = chapter_ids.get(number)
    findings.sort(key=lambda row: (LEVEL_ORDER[row["level"]], row["chapter"] or 10 ** 9))
    checks = []
    for key, name in CHECK_NAMES:
        hits = [row for row in findings if row["kind"] == key]
        level = min((row["level"] for row in hits), key=LEVEL_ORDER.get) if hits else "pass"
        checks.append({"key": key, "name": name, "level": level, "count": len(hits)})

    words = [visible_length(row["content"]) for row in written]
    return {
        "stats": {"chapters": len(chapters), "written": len(written), "words": sum(words),
                  "median": median_of(words) or 0, "dialogue": round((median_ratio or 0) * 100),
                  "consistency_checked_at": (consistency or {}).get("checked_at")},
        "consistency": {key: value for key, value in (consistency or {}).items() if key != "issues"},
        "canon": {key: value for key, value in (canon or {}).items() if key != "findings"},
        "checks": checks,
        "findings": findings,
        "repeats": repeats,
        "presence": [{"name": character.get("name"), "chapters": [
            row["chapter_number"] for row in written if character.get("name") in (row.get("content") or "")]
        } for character in characters[:40]],
    }
