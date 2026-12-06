"""TXT 小说导入：解析网络 txt 里的书籍详情与章节。

支持的形态（国内网文下载站最常见）：
    书名
    作者: xxx
    简介:
    （一堆点击/收藏统计行）
    👻  简介：
    正文简介段落……
    第一章 天黑别出门
    　　正文……
    第二卷 风云  /  卷三 …（可选）

解析规则尽量宽松：标题行允许全角空格、序号后接空格/顿号/冒号，章号支持中文数字与阿拉伯数字；
缺号、空章、重复号都保留原样并在 warnings 里提示，不擅自重排。
"""

import re

SPACE = "\u3000\u00a0 \t"

# 简介区里需要丢弃的统计/推广行（下载站常混在简介和正文之间）。
NOISE_PREFIXES = (
    "周点击", "月点击", "总点击", "推荐", "下载", "评论", "总收藏", "更新时间",
    "书友群", "QQ群", "微信群", "声明", "内容简介", "最新章节", "txt下载",
)
NOISE_MARKS = ("☁", "👻", "🔥", "⭐", "📖", "【", "】")

CHAPTER_RE = re.compile(
    r"^[\s\u3000]*(第[\s\u3000]*[0-9０-９零〇一二三四五六七八九十百千两]{1,8}[\s\u3000]*[章回节])"
    r"[\s\u3000]*[、.．·:：,，]?[\s\u3000]*(.*)$")
VOLUME_RE = re.compile(
    r"^[\s\u3000]*(第[\s\u3000]*[0-9０-９零〇一二三四五六七八九十百千两]{1,8}[\s\u3000]*卷"
    r"|卷[\s\u3000]*[0-9零〇一二三四五六七八九十]{1,4})[\s\u3000]*[、.．·:：,，]?[\s\u3000]*(.*)$")
CHAPTER_EN_RE = re.compile(r"^[\s\u3000]*chapter[\s\u3000]*(\d{1,5})[\s\u3000]*[:：.]?[\s\u3000]*(.*)$",
                           re.IGNORECASE)
AUTHOR_RE = re.compile(r"^[\s\u3000]*作[\s\u3000]*者[\s\u3000]*[:：][\s\u3000]*(.+)$")
INTRO_RE = re.compile(r"^[\s\u3000]*简[\s\u3000]*介[\s\u3000]*[:：]?[\s\u3000]*(.*)$")

DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
          "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
UNITS = {"十": 10, "百": 100, "千": 1000}


def decode_text(raw: bytes) -> tuple[str, str]:
    """按常见编码依次尝试，返回 (文本, 编码名)。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk", "utf-16"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(替换损坏字节)"


def chinese_number(text: str) -> int | None:
    """把「十二」「二十三」「一百零五」这类章号转成整数；解析不了返回 None。"""
    text = re.sub(r"[\s\u3000]", "", text or "")
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total, section, digit = 0, 0, None
    for char in text:
        if char in DIGITS:
            digit = DIGITS[char]
        elif char in UNITS:
            unit = UNITS[char]
            section += (digit if digit is not None else 1) * unit
            digit = None
        else:
            return None
    return total + section + (digit or 0)


def heading_chapter(line: str) -> tuple[int | None, str] | None:
    match = CHAPTER_RE.match(line)
    if match:
        head, title = match.group(1), match.group(2)
        number = chinese_number(re.sub(r"[第章回节\s\u3000]", "", head))
        return (number, clean_text(title))
    match = CHAPTER_EN_RE.match(line)
    if match:
        return (int(match.group(1)), clean_text(match.group(2)))
    return None


def heading_volume(line: str) -> tuple[int | None, str] | None:
    match = VOLUME_RE.match(line)
    if not match:
        return None
    head, title = match.group(1), match.group(2)
    number = chinese_number(re.sub(r"[第卷\s\u3000]", "", head))
    return (number, clean_text(title))


def clean_text(value: str) -> str:
    return (value or "").replace("\u3000", " ").strip()


def is_noise(line: str) -> bool:
    stripped = clean_text(line)
    if not stripped:
        return False
    if any(stripped.startswith(prefix) for prefix in NOISE_PREFIXES):
        return True
    if any(mark in stripped for mark in NOISE_MARKS) and len(stripped) <= 60:
        return True
    if re.fullmatch(r"[\d\s:：/\-年月日.]+", stripped):
        return True
    return False


def clean_body(lines: list[str]) -> str:
    cleaned = []
    for line in lines:
        text = line.rstrip()
        text = text.lstrip(SPACE)
        if not text.strip():
            if cleaned and cleaned[-1] != "":
                cleaned.append("")
            continue
        cleaned.append(text)
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    while cleaned and cleaned[0] == "":
        cleaned.pop(0)
    return "\n".join(cleaned)


CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: str) -> str:
    """去掉 NUL 等控制字符：它们在 MySQL utf8mb4 里会直接让整批写入失败。"""
    return CONTROL_CHARS.sub("", (value or "").replace("\ufffd", ""))

def text_length(text: str) -> int:
    """与正文保存一致：非空白字符数。"""
    return sum(not character.isspace() for character in text or "")


def parse_title_and_author(lines: list[str], filename: str) -> tuple[str, str]:
    title = ""
    author = ""
    for index, line in enumerate(lines[:60]):
        stripped = clean_text(line)
        if not stripped:
            continue
        if not author:
            match = AUTHOR_RE.match(stripped)
            if match:
                author = clean_text(match.group(1))[:120]
                continue
        if not title and index < 6 and "作者" not in stripped and not INTRO_RE.match(stripped):
            if len(stripped) <= 40 and not is_noise(stripped) and not heading_chapter(stripped):
                title = stripped
    if not title:
        title = re.sub(r"\s*作者[：:].*$", "", filename or "").strip()
        title = re.sub(r"[(（]\d+[)）]$", "", title).strip() or "未命名小说"
    return title[:200], author


def parse_novel(text: str, filename: str = "") -> dict:
    """解析整本书：返回书籍详情 + 分卷章节（含正文）。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    lines = text.split("\n")
    title, author = parse_title_and_author(lines, filename)
    intro_lines, warnings = [], []
    volumes = []
    current_volume = None
    current_chapter = None
    body: list[str] = []
    intro_mode = False
    chapter_started = False

    def close_chapter():
        nonlocal current_chapter, body
        if current_chapter is None:
            return
        content = clean_body(body)
        current_chapter["content"] = content
        current_chapter["chars"] = text_length(content)
        if not content:
            warnings.append(f"第 {current_chapter['chapter_number']} 章「{current_chapter['title']}」没有正文")
        body = []
        current_chapter = None

    def close_volume():
        nonlocal current_volume
        if current_volume is None:
            return
        if not current_volume["chapters"]:
            volumes.remove(current_volume)
        current_volume = None

    for line in lines:
        stripped = clean_text(line)
        chapter = heading_chapter(line)
        volume = None if chapter else heading_volume(line)
        if chapter is not None:
            close_chapter()
            intro_mode = False
            if current_volume is None:
                current_volume = {"volume_number": len(volumes) + 1, "title": "第一卷", "chapters": []}
                volumes.append(current_volume)
            chapter_started = True
            number, heading_title = chapter
            if number is None:
                number = (current_volume["chapters"][-1]["chapter_number"] + 1
                          if current_volume["chapters"] else 1)
            current_chapter = {"chapter_number": number, "title": heading_title or f"第 {number} 章",
                               "content": "", "chars": 0}
            current_volume["chapters"].append(current_chapter)
            continue
        if volume is not None:
            close_chapter()
            close_volume()
            intro_mode = False
            number, heading_title = volume
            current_volume = {"volume_number": number or len(volumes) + 1,
                              "title": heading_title or f"第 {number or len(volumes) + 1} 卷", "chapters": []}
            volumes.append(current_volume)
            continue
        if not chapter_started and not intro_mode:
            match = INTRO_RE.match(stripped)
            if match:
                intro_mode = True
                tail = clean_text(match.group(1))
                if tail and not is_noise(tail):
                    intro_lines.append(tail)
                continue
        if not chapter_started:
            if intro_mode and stripped and not is_noise(stripped):
                intro_lines.append(stripped)
            continue
        if current_chapter is None:
            continue
        body.append(line)

    close_chapter()
    close_volume()

    if not volumes:
        raise ValueError("没有识别到任何「第 X 章」标题，请确认这是小说 txt 文本")

    chapters = [row for volume in volumes for row in volume["chapters"]]
    numbers = [row["chapter_number"] for row in chapters]
    expected = list(range(min(numbers), max(numbers) + 1))
    missing = [number for number in expected if number not in numbers]
    if missing:
        preview = "、".join(str(number) for number in missing[:8])
        warnings.append(f"章号不连续：缺 {len(missing)} 章（{preview}{'…' if len(missing) > 8 else ''}）")
    duplicates = sorted({number for number in numbers if numbers.count(number) > 1})
    if duplicates:
        warnings.append("章号重复：" + "、".join(str(number) for number in duplicates[:8]) +
                        ("…" if len(duplicates) > 8 else ""))
    normalized = normalize_numbering(volumes)
    if normalized:
        warnings.append(normalized)
    return {
        "title": title,
        "author": author,
        "intro": "\n".join(intro_lines)[:4000],
        "volumes": volumes,
        "chapter_count": len(chapters),
        "total_chars": sum(row["chars"] for row in chapters),
        "warnings": warnings,
    }


def normalize_numbering(volumes) -> str:
    """把章号修成严格递增的正整数（第 0 章、重复号、倒序都只影响自己之后的章号）。

    返回一句提示；全都合法时返回空串。宁可按文件顺序重排，也不让一章因为
    「第 0 章」这种写法整本书导入失败。
    """
    last, changed = 0, 0
    for volume in volumes:
        for row in volume["chapters"]:
            number = row.get("chapter_number")
            if not isinstance(number, int) or number < 1 or number <= last:
                number = last + 1
                changed += 1
            row["chapter_number"] = number
            last = number
    if not changed:
        return ""
    return f"有 {changed} 章的章号不合法或重复，已按文件顺序重排（不影响先后顺序）"


def summarize(parsed: dict) -> dict:
    """给前端预览用的精简结构（不带正文）。"""
    # 提示最多 4 条、每条 160 字：整本书缺号几百个时不能把弹窗刷满。
    warnings = [str(item)[:160] for item in (parsed.get("warnings") or [])][:4]
    return {
        "title": parsed["title"],
        "author": parsed["author"],
        "intro": parsed["intro"],
        "chapter_count": parsed["chapter_count"],
        "total_chars": parsed["total_chars"],
        "volumes": [{"volume_number": volume["volume_number"], "title": volume["title"],
                     "chapters": [{"chapter_number": row["chapter_number"], "title": row["title"],
                                   "chars": row["chars"]} for row in volume["chapters"]]}
                    for volume in parsed["volumes"]],
        "warnings": warnings,
    }
