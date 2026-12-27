"""主流程入口：抓取 -> 过滤去重 -> 生成清单 -> 发邮件 -> 存档。

配置优先级：环境变量 > local_secrets.json（本地私密配置，已 gitignore）> config.json
这样既能本地调试，也能直接在 GitHub Actions 里用 Secrets 注入。
"""
import json
import os
from datetime import datetime
from pathlib import Path

from filters import dedupe, filter_items, month_end
from notifier import send_feishu
from sources import fetch_all
from xhs_source import fetch_xiaohongshu

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
LOCAL_SECRETS_PATH = BASE_DIR / "local_secrets.json"
OUTPUT_DIR = BASE_DIR / "output"

# 每个饮品搭配的查询后缀，用于自动生成关键词
QUERY_SUFFIXES = ["买一送一", "第二杯半价", "优惠活动"]


def load_config():
    """加载配置，合并本地私密配置与环境变量。"""
    with open(CONFIG_PATH, "r", encoding="utf-8") as fp:
        config = json.load(fp)

    email_cfg = config.setdefault("email", {})
    feishu_cfg = config.setdefault("feishu", {})
    xhs_cfg = config.setdefault("xhs", {})

    # 本地私密配置（可选，用于本地调试，不进仓库）
    if LOCAL_SECRETS_PATH.exists():
        with open(LOCAL_SECRETS_PATH, "r", encoding="utf-8") as fp:
            secrets = json.load(fp)
        email_cfg.update(secrets.get("email", {}))
        feishu_cfg.update(secrets.get("feishu", {}))
        xhs_cfg.update(secrets.get("xhs", {}))

    # 环境变量优先级最高（GitHub Actions 用）
    email_cfg["sender"] = os.environ.get("MAIL_SENDER", email_cfg.get("sender", ""))
    email_cfg["auth_code"] = os.environ.get("MAIL_AUTH_CODE", email_cfg.get("auth_code", ""))
    email_cfg["receiver"] = os.environ.get("MAIL_RECEIVER", email_cfg.get("receiver", ""))
    feishu_cfg["webhook"] = os.environ.get("FEISHU_WEBHOOK", feishu_cfg.get("webhook", ""))
    feishu_cfg["secret"] = os.environ.get("FEISHU_SECRET", feishu_cfg.get("secret", ""))
    xhs_cfg["cookie"] = os.environ.get("XHS_COOKIE", xhs_cfg.get("cookie", ""))

    return config


def build_queries(config):
    """生成查询关键词：显式配置优先，否则按 品类 / 品牌 / 时间锚点 多维组合。"""
    queries = list(config.get("queries") or [])
    if not queries:
        city = config.get("city", "深圳")
        now = datetime.now()
        month_anchor = f"{now.year}年{now.month}月"

        # 1) 高价值且易被截断的查询：时间锚点 / 本地聚合源 / 小红书定向
        queries.append(f"{city} 奶茶 优惠 {month_anchor}")
        queries.append(f"本地宝 {city} 奶茶 优惠")
        queries.append(f"{city} 奶茶 买一送一 小红书")
        queries.append(f"site:xiaohongshu.com {city} 奶茶 买一送一")

        # 2) 品类 × 优惠词
        for drink in config.get("drinks", ["奶茶"]):
            for suffix in QUERY_SUFFIXES:
                queries.append(f"{city} {drink} {suffix}")

        # 3) 品牌 × 优惠（提升有效活动命中率）
        for brand in config.get("brands", [])[:6]:
            queries.append(f"{city} {brand} 优惠")

    # 去重并截断
    seen, ordered = set(), []
    for q in queries:
        if q not in seen:
            seen.add(q)
            ordered.append(q)
    return ordered[: int(config.get("max_queries", 24))]


def build_xhs_keywords(config):
    """生成小红书直连搜索词（自然语序更易命中笔记）。"""
    city = config.get("city", "深圳")
    keywords = []
    for drink in config.get("drinks", ["奶茶"])[:2]:
        keywords.append(f"{city}{drink}买一送一")
        keywords.append(f"{city}{drink}优惠")
    return keywords


def render_text(items, config):
    """把结果渲染成纯文本清单，分为「有效期内」与「未标日期」两段。"""
    city = config.get("city", "深圳")
    now = datetime.now()
    end = month_end(now.date())

    in_window = [i for i in items if i.get("validity") == "in_window"]
    undated = [i for i in items if i.get("validity") != "in_window"]

    lines = [
        f"{city}地区饮品优惠情报（{now:%Y-%m-%d %H:%M}）",
        f"口径：仅展示有效期覆盖 今天 ~ {end:%m-%d} 的优惠，已过期的已剔除",
        f"有效期内 {len(in_window)} 条 | 未标日期 {len(undated)} 条",
        "=" * 40,
    ]

    def _render_block(title, group):
        lines.append("")
        lines.append(f"【{title}】")
        if not group:
            lines.append("  （无）")
            return
        # 本地活动优先，其次按品牌命中数、城市命中数
        ordered = sorted(
            group,
            key=lambda x: (not x.get("is_local"), -len(x.get("brand_hits", [])), -len(x.get("city_hits", []))),
        )
        for idx, item in enumerate(ordered, start=1):
            promo = "/".join(item.get("promo_hits", []))
            brand = "/".join(item.get("brand_hits", [])) or "-"
            scope = "本地" if item.get("is_local") else "全国/未标"
            lines.append(f"{idx}. {item.get('title', '(无标题)')}")
            if item.get("snippet"):
                lines.append(f"   摘要：{item['snippet'][:120]}")
            lines.append(f"   命中：{promo}   品牌：{brand}   范围：{scope}   来源：{item.get('source', '-')}")
            lines.append(f"   链接：{item.get('url', '-')}")
            lines.append("")

    _render_block(f"有效期内（今天 ~ {end:%m-%d}）", in_window)
    _render_block("未标日期（需自行确认）", undated)

    lines.append("-" * 40)
    lines.append(f"说明：由脚本自动聚合 {city} 相关搜索结果，日期为自动提取，请点链接确认。")
    return "\n".join(lines)


def save_archive(text):
    """把本次结果存档到 output/ 目录。"""
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / f"{datetime.now().strftime('%Y-%m-%d')}.txt"
    path.write_text(text, encoding="utf-8")
    print(f"[ok] 结果已存档: {path}")


def run():
    config = load_config()
    queries = build_queries(config)
    print(f"[1/5] 生成查询词 {len(queries)} 个: {queries}")

    raw_items = fetch_all(queries, tuple(config.get("request_delay", (1.0, 2.5))))
    print(f"[2/5] 原始结果 {len(raw_items)} 条")

    # 小红书直连（需配置 Cookie；未配置则跳过）
    xhs_cookie = config.get("xhs", {}).get("cookie", "")
    if xhs_cookie:
        xhs_keywords = build_xhs_keywords(config)
        print(f"[小红书] 直连查询 {len(xhs_keywords)} 个: {xhs_keywords}")
        raw_items.extend(fetch_xiaohongshu(xhs_keywords, xhs_cookie))
    else:
        print("[warn] 未配置小红书 Cookie（XHS_COOKIE / local_secrets.json），跳过直连")

    filtered = filter_items(raw_items, config)
    print(f"[3/5] 过滤后 {len(filtered)} 条")

    items = dedupe(filtered)
    print(f"[4/5] 去重后 {len(items)} 条")

    body = render_text(items, config)
    save_archive(body)

    send_feishu(config, body)
    print("[5/5] 完成")


if __name__ == "__main__":
    run()
