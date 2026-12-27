"""小红书直连抓取：用登录 Cookie + X-s 签名请求官方搜索接口。

- 依赖 xhshow 生成 x-s / x-s-common / x-rap-param 等签名头；
- Cookie 由用户在浏览器登录后复制，含 a1 / web_session 等；
- 无 Cookie 或签名库缺失时静默跳过（返回空列表），不影响其他源。
"""
import random
import time

import requests

try:
    from xhshow import Xhshow
except ImportError:  # 未安装签名库时不阻塞主流程
    Xhshow = None

HEADERS_BASE = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Content-Type": "application/json;charset=UTF-8",
    "Origin": "https://www.xiaohongshu.com",
    "Referer": "https://www.xiaohongshu.com/",
}

SEARCH_URI = "/api/sns/web/v1/search/notes"
SEARCH_URL = "https://edith.xiaohongshu.com" + SEARCH_URI


def search_xiaohongshu(keyword, cookie, count=20):
    """按关键词搜索小红书笔记，返回与 sources 其它源一致的 item 结构。"""
    results = []
    if Xhshow is None:
        print("[warn] 未安装 xhshow，跳过小红书直连（pip install xhshow）")
        return results
    if not cookie:
        return results
    # 防御：在 GitHub Secret / 本地配置里粘贴 Cookie 时容易带入换行，
    # 请求头含换行会被 requests 直接拒绝（Invalid leading whitespace...），
    # 同时保证签名用的 Cookie 与请求头一致。
    cookie = cookie.replace("\r", "").replace("\n", "").strip()
    if not cookie:
        return results

    client = Xhshow()
    payload = {
        "keyword": keyword,
        "page": 1,
        "page_size": count,
        "search_id": client.get_search_id(),
        "sort": "general",
        "note_type": 0,
    }

    try:
        # 搜索接口需要 x-rap-param 头
        sign_headers = client.sign_headers_post(SEARCH_URI, cookie, payload=payload, x_rap=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 小红书签名失败: {exc}")
        return results

    headers = dict(HEADERS_BASE)
    headers.update(sign_headers)
    headers["Cookie"] = cookie

    try:
        resp = requests.post(SEARCH_URL, json=payload, headers=headers, timeout=15)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 小红书请求失败: {exc}")
        return results

    if resp.status_code != 200:
        print(f"[warn] 小红书返回状态码 {resp.status_code}（Cookie 可能已失效）")
        return results

    try:
        data = resp.json()
    except ValueError:
        print("[warn] 小红书返回非 JSON（可能触发风控）")
        return results

    if data.get("code") not in (0, None):
        print(f"[warn] 小红书接口报错: {data.get('code')} {data.get('msg')}")
        return results

    items = (data.get("data") or {}).get("items") or []
    for it in items:
        card = it.get("note_card")
        if not card:  # 过滤热门词/推荐位等非笔记项
            continue
        note_id = it.get("id") or card.get("note_id") or ""
        title = (card.get("display_title") or "").strip()
        desc = (card.get("desc") or "").strip()
        results.append({
            "title": title or desc[:40] or "(无标题)",
            "snippet": desc or title,
            "url": f"https://www.xiaohongshu.com/explore/{note_id}" if note_id else "https://www.xiaohongshu.com",
            "source": "小红书",
        })
    return results


def fetch_xiaohongshu(keywords, cookie, delay_range=(2.0, 4.0)):
    """遍历小红书关键词抓取，返回聚合结果。"""
    all_items = []
    for kw in keywords:
        items = search_xiaohongshu(kw, cookie)
        print(f"[小红书] {kw} -> {len(items)} 条")
        all_items.extend(items)
        time.sleep(random.uniform(*delay_range))
    return all_items
