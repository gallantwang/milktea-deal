"""过滤与去重模块：按城市、优惠关键词、有效期筛选结果。

时效规则（核心）：
- 只保留「有效期覆盖 今天 ~ 当月底」的优惠信息；
- 内容里的日期若全部早于今天（已过期）或全部晚于当月底，直接丢弃；
- 未标注任何日期的条目，归为「未标日期」单独归类（是否保留由配置决定）。

注意：日期是正则从标题/摘要里提取的，做不到 100% 准确，只能作为初筛。
"""
import re
from datetime import date

# 完整日期：2026年12月25日 / 2026-12-25 / 2026.12.25
FULL_DATE_RE = re.compile(r"(20\d{2})\s*[年.\-/]\s*(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*[日号]?")
# 年月（无日）：2025年3月 / 2025.3月
YEAR_MONTH_RE = re.compile(r"(20\d{2})\s*[年.\-/]\s*(\d{1,2})\s*月")
# 月日：12月25日 / 12.25 / 12-25 / 12/25
MONTH_DAY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*[日号]?(?!\d)")
# 仅月份：3月
MONTH_ONLY_RE = re.compile(r"(?<!\d)(\d{1,2})\s*月(?!\d)")
# 起始语义："12.23 10:00 起" / "12月23日起" / "8.7起"
START_RE = re.compile(
    r"(20\d{2}\s*[年.\-/]\s*\d{1,2}\s*[月.\-/]\s*\d{1,2}"
    r"|\d{1,2}\s*[月.\-/]\s*\d{1,2}"
    r"|\d{1,2}\s*月)"
    r"(?:\s*\d{1,2}\s*[:：]\s*\d{2})?"
    r"\s*[日起开始]+"
)
# "即日起" 无具体日期，也代表活动正在进行
ONGOING_RE = re.compile(r"即日起")
PUNCT_PATTERN = re.compile(r"[\s\-—_|，,。.、:：!！?？/\\（）()\[\]【】\"'“”]+")

# 有效期判定结果
IN_WINDOW = "in_window"   # 有效期覆盖 今天~月底
UNDATED = "undated"       # 未标注日期


def _norm(text):
    """归一化文本：去除空白与常见标点，用于去重。"""
    return PUNCT_PATTERN.sub("", text or "")


def _matched_word(text, words):
    """返回 text 中命中的关键词列表。"""
    return [w for w in words if w in text]


def _extract_dates(text, default_year):
    """从文本中提取日期，返回 (完整日期[(y,m,d)], 仅月份[(y,m)])。"""
    full_dates = []
    month_dates = []

    # 1) 完整日期：取出后从原文剔除，避免被后续正则重复匹配
    def _take_full(match):
        full_dates.append((int(match.group(1)), int(match.group(2)), int(match.group(3))))
        return " "

    remaining = FULL_DATE_RE.sub(_take_full, text)

    # 2) 年月（无日）
    def _take_year_month(match):
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            month_dates.append((year, month))
        return " "

    remaining = YEAR_MONTH_RE.sub(_take_year_month, remaining)

    # 3) 月日（默认当前年）
    def _take_month_day(match):
        month, day = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            full_dates.append((default_year, month, day))
        return " "

    remaining = MONTH_DAY_RE.sub(_take_month_day, remaining)

    # 4) 仅月份（默认当前年）
    for month_str in MONTH_ONLY_RE.findall(remaining):
        month = int(month_str)
        if 1 <= month <= 12:
            month_dates.append((default_year, month))

    return full_dates, month_dates


def _parse_one_date(text, default_year):
    """解析单个日期字符串，返回 (年, 月, 日) 或 None。"""
    text = text.strip()
    match = re.match(r"(20\d{2})\s*[年.\-/]\s*(\d{1,2})\s*[月.\-/]\s*(\d{1,2})", text)
    if match:
        return (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    match = re.match(r"(\d{1,2})\s*[月.\-/]\s*(\d{1,2})", text)
    if match:
        return (default_year, int(match.group(1)), int(match.group(2)))
    match = re.match(r"(\d{1,2})\s*月", text)
    if match:
        return (default_year, int(match.group(1)), 1)
    return None


def _extract_start_dates(text, default_year):
    """提取「X月X日起 / X.X起」这类起始日期。"""
    dates = []
    for match in START_RE.finditer(text):
        parsed = _parse_one_date(match.group(1), default_year)
        if parsed:
            dates.append(parsed)
    return dates


def month_end(today):
    """返回当月最后一天。"""
    if today.month == 12:
        return date(today.year, 12, 31)
    first_of_next = date(today.year, today.month + 1, 1)
    return date.fromordinal(first_of_next.toordinal() - 1)


def _validity(item, today, month_end_date):
    """判定条目有效期：IN_WINDOW 或 UNDATED（其余视为过期/超期，返回 None）。"""
    text = f"{item.get('title', '')} {item.get('snippet', '')}"
    full_dates, month_dates = _extract_dates(text, today.year)
    start_dates = _extract_start_dates(text, today.year)
    ongoing = bool(ONGOING_RE.search(text))

    if not full_dates and not month_dates and not start_dates and not ongoing:
        return UNDATED

    for year, month, day in full_dates:
        try:
            when = date(year, month, day)
        except ValueError:
            continue
        if today <= when <= month_end_date:
            return IN_WINDOW

    # 只有月份信息时：命中「当前年月」即视为有效期内
    if (today.year, today.month) in month_dates:
        return IN_WINDOW

    # 「X月X日起」：本月内已开始且未标结束 → 视为仍在进行
    for year, month, day in start_dates:
        try:
            started = date(year, month, day)
        except ValueError:
            continue
        if (year, month) == (today.year, today.month) and started <= today:
            return IN_WINDOW

    # 「即日起」等无日期但明确表示正在进行的表述
    if ongoing:
        return IN_WINDOW

    return None


def _is_noise(item, url_keywords, title_keywords):
    """判断是否为垂直结果噪声（地图/图片/百科/AI 聚合页等）。"""
    url = item.get("url", "") or ""
    title = item.get("title", "") or ""
    return any(k in url for k in url_keywords) or any(k in title for k in title_keywords)


def filter_items(raw_items, config):
    """按城市 + 优惠关键词 + 有效期筛选，并附加命中信息与有效期标记。"""
    city_words = config.get("city_keywords", [config.get("city", "深圳")])
    promo_words = config.get("promos", [])
    topic_words = config.get("topic_keywords", config.get("drinks", []))
    noise_urls = config.get("noise_url_keywords", [])
    noise_titles = config.get("noise_title_keywords", [])
    keep_undated = config.get("freshness", {}).get("keep_undated", True)

    today = date.today()
    month_end_date = month_end(today)

    kept = []
    for item in raw_items:
        if _is_noise(item, noise_urls, noise_titles):
            continue

        text = f"{item.get('title', '')} {item.get('snippet', '')}"

        cities = _matched_word(text, city_words)

        promos = _matched_word(text, promo_words)
        if not promos:
            continue

        # 必须命中饮品/品牌关键词，避免「软件优惠」这类无关结果
        topics = _matched_word(text, topic_words)
        if not topics:
            continue

        validity = _validity(item, today, month_end_date)
        if validity is None:
            continue
        if validity == UNDATED and not keep_undated:
            continue

        item["city_hits"] = cities
        item["is_local"] = bool(cities)
        item["promo_hits"] = promos
        item["validity"] = validity
        kept.append(item)
    return kept


def dedupe(items):
    """去重：优先按链接，其次按标题（归一化后）。"""
    seen_urls = set()
    seen_titles = set()
    unique = []
    for item in items:
        url = (item.get("url") or "").strip()
        title_key = _norm(item.get("title", ""))[:40]

        if url and url in seen_urls:
            continue
        if title_key and title_key in seen_titles:
            continue

        if url:
            seen_urls.add(url)
        if title_key:
            seen_titles.add(title_key)
        unique.append(item)
    return unique
