"""多源抓取模块：从搜索引擎尽力抓取深圳地区的饮品优惠信息。

设计原则：
- 每个源独立 try/except，单个源失败不影响整体；
- 不同环境（境内/境外）可用的源不同：境内百度、360 较好，境外 Bing 较好；
  因此多个源都保留，谁抓到算谁，抓不到就跳过，不报错。
"""
import random
import re
import time

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

TIMEOUT = 15
BLANK_PATTERN = re.compile(r"\s+")


def _get(url, params=None, encoding=None):
    """发起一次 GET 请求，失败返回 None。

    encoding 为 None 时自动探测（百度常用 gbk），指定则强制使用（Bing/360 为 utf-8）。
    """
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        if resp.status_code == 200:
            resp.encoding = encoding or resp.apparent_encoding or "utf-8"
            return resp.text
        print(f"[warn] {url} 返回状态码 {resp.status_code}")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 请求 {url} 失败: {exc}")
    return None


def _clean_snippet(container, title, limit=180):
    """从结果容器提取摘要：整块文本去掉标题后截断。"""
    text = container.get_text(" ", strip=True)
    if title and text.startswith(title):
        text = text[len(title):]
    return BLANK_PATTERN.sub(" ", text).strip()[:limit]


def search_bing(query, count=15):
    """Bing 搜索（境外环境为主源）。"""
    results = []
    html = _get("https://www.bing.com/search", {"q": query, "count": count, "mkt": "zh-CN"}, encoding="utf-8")
    if not html:
        return results
    soup = BeautifulSoup(html, "html.parser")
    for li in soup.select("li.b_algo"):
        a = li.select_one("h2 a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        snip_el = li.select_one(".b_caption p")
        results.append({
            "title": title,
            "url": a.get("href", ""),
            "snippet": snip_el.get_text(" ", strip=True) if snip_el else _clean_snippet(li, title),
            "source": "Bing",
        })
    return results


def search_baidu(query, count=15):
    """百度搜索（境内环境为主源，境外可能被拦）。"""
    results = []
    html = _get("https://www.baidu.com/s", {"wd": query, "rn": count})
    if not html:
        return results
    soup = BeautifulSoup(html, "html.parser")
    for div in soup.select("div.result, div.c-container"):
        a = div.select_one("h3 a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        snip_el = div.select_one(".c-abstract")
        results.append({
            "title": title,
            "url": a.get("href", ""),
            "snippet": snip_el.get_text(" ", strip=True) if snip_el else _clean_snippet(div, title),
            "source": "百度",
        })
    return results


def search_360(query, count=15):
    """360 搜索（境内环境的补充源）。"""
    results = []
    html = _get("https://www.so.com/s", {"q": query}, encoding="utf-8")
    if not html:
        return results
    soup = BeautifulSoup(html, "html.parser")
    for li in soup.select("li.res-list"):
        a = li.select_one("h3.res-title a") or li.select_one("h3 a")
        if not a:
            continue
        title = a.get_text(" ", strip=True)
        desc_el = li.select_one("[class*=res-desc]")
        results.append({
            "title": title,
            "url": a.get("href", ""),
            "snippet": desc_el.get_text(" ", strip=True) if desc_el else _clean_snippet(li, title),
            "source": "360",
        })
    return results


# 抓取源清单，按优先级排列
# 注：搜狗（sogou.com）对脚本请求返回验证页（HTTP 200 但无结果），实测恒为 0 条，故移除。
SOURCES = [
    ("Bing", search_bing),
    ("百度", search_baidu),
    ("360", search_360),
]


def fetch_all(queries, delay_range=(1.5, 3.0)):
    """遍历所有关键词 × 所有源，返回原始结果列表。"""
    all_items = []
    for query in queries:
        for name, func in SOURCES:
            try:
                items = func(query)
            except Exception as exc:  # noqa: BLE001
                print(f"[warn] {name} 抓取异常: {exc}")
                items = []
            print(f"[{name}] {query} -> {len(items)} 条")
            all_items.extend(items)
            time.sleep(random.uniform(*delay_range))
    return all_items
