"""事件解析器 - 每日自主采集AI新闻（多源），不依赖Weekly_Report

信息源（每日自动采集）:
  1. 新浪财经科技滚动新闻
  2. 东方财富全球快讯
  3. akshare个股新闻（AI龙头股）
  4. A股AI概念板块异动检测
  5. Weekly_Report HTML（补充源）
  6. 历史手动事件（回测用）
"""
import os
import json
import re
import time
import pandas as pd
from datetime import datetime, timedelta
from config import (
    WEEKLY_REPORT_OUTPUT, EVENTS_FILE, BOARD_MAPPING,
    MIN_EVENT_IMPORTANCE, DATA_DIR, ALL_BOARDS,
)

# 清除代理
for k in list(os.environ.keys()):
    if "proxy" in k.lower():
        os.environ.pop(k, None)

AI_KEYWORDS = [
    "人工智能", "AI", "大模型", "ChatGPT", "DeepSeek", "算力",
    "机器人", "AIGC", "智能驾驶", "芯片", "GPU", "英伟达",
    "百度文心", "科大讯飞", "商汤", "寒武纪", "中科曙光",
    "Claude", "GPT", "Gemini", "OpenAI", "Anthropic", "智谱",
    "人形机器人", "自动驾驶", "具身智能", "Sora", "Llama",
    "NVIDIA", "量子计算", "脑机接口",
]


def _session():
    import requests
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    return s


def _classify_text(text):
    text_lower = text.lower()
    rules = [
        ("open_source", ["开源", "deepseek", "llama", "qwen", "通义"]),
        ("robotics", ["机器人", "人形", "具身智能", "optimus", "执行器"]),
        ("multimodal", ["多模态", "视觉", "图像生成", "视频生成", "sora", "文生"]),
        ("research", ["芯片", "算力", "gpu", "训练", "推理", "英伟达", "nvidia"]),
        ("product", ["应用", "产品", "手机", "眼镜", "pc", "汽车", "驾驶", "agent"]),
        ("policy", ["政策", "监管", "备案", "合规", "法规", "审查"]),
        ("llm", ["大模型", "gpt", "claude", "gemini", "语言模型", "chatgpt",
                  "百度", "文心", "讯飞", "星火", "商汤"]),
    ]
    for cat, keywords in rules:
        if any(kw in text_lower for kw in keywords):
            return cat
    return "industry"


def _classify_segment(text):
    try:
        from roadmap_signals import ROADMAP_KEYWORDS
    except Exception:
        return None
    text_lower = text.lower()
    for segment, keywords in ROADMAP_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in text_lower:
                return segment
    return None


def _score_importance(title, content=""):
    text = title + content
    score = 3
    high = ["发布", "突破", "首次", "里程碑", "重大", "涨停", "暴涨", "开源",
            "政策", "备案", "全球首", "革命", "颠覆", "超越", "世界纪录"]
    hits = sum(1 for kw in high if kw in text)
    if hits >= 2:
        score = 5
    elif hits >= 1:
        score = 4
    low = ["传闻", "或将", "计划中", "考虑"]
    if any(kw in text for kw in low):
        score = max(score - 1, 2)
    return score


def _is_ai_related(text):
    return any(kw in text for kw in AI_KEYWORDS)


# ============================================================
# 信息源1: 新浪财经科技滚动新闻
# ============================================================

def fetch_sina_tech(days_back=3):
    """新浪财经科技频道滚动新闻"""
    events = []
    session = _session()
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        # pageid=153 科技, lid=2509 滚动
        r = session.get(
            "https://feed.mix.sina.com.cn/api/roll/get",
            params={"pageid": "153", "lid": "2509", "num": "50", "page": "1"},
            timeout=15,
        )
        d = r.json()
        items = d.get("result", {}).get("data", [])

        for item in items:
            title = item.get("title", "")
            intro = item.get("intro", "") or ""
            full_text = title + intro

            if not _is_ai_related(full_text):
                continue

            ctime = item.get("ctime", "")
            pub_date = datetime.fromtimestamp(int(ctime)).strftime("%Y-%m-%d") if ctime.isdigit() else ""
            if pub_date < cutoff:
                continue

            importance = _score_importance(title, intro)
            if importance < MIN_EVENT_IMPORTANCE:
                continue

            events.append({
                "date": pub_date,
                "title": title[:60],
                "category": _classify_text(full_text),
                "importance": importance,
                "source": "sina_tech",
            })

        print(f"  新浪科技: 扫描{len(items)}条, AI高重要性{len(events)}条")
    except Exception as e:
        print(f"  新浪科技失败: {e}")
    return events


# ============================================================
# 信息源2: 东方财富全球快讯
# ============================================================

def fetch_eastmoney_news(days_back=3):
    """东方财富全球快讯（JSONP格式）"""
    events = []
    session = _session()
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        r = session.get(
            "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_50_1_.html",
            timeout=15,
        )
        # JSONP: var ajaxResult={...}
        m = re.search(r"ajaxResult=(\{.*\})", r.text, re.DOTALL)
        if not m:
            print("  东方财富: JSONP格式异常")
            return events

        d = json.loads(m.group(1))
        items = d.get("LivesList", [])

        for item in items:
            title = item.get("title", "")
            digest = item.get("digest", "") or ""
            full_text = title + digest

            if not _is_ai_related(full_text):
                continue

            pub_date = str(item.get("showtime", ""))[:10]
            if pub_date < cutoff:
                continue

            importance = _score_importance(title, digest)
            if importance < MIN_EVENT_IMPORTANCE:
                continue

            events.append({
                "date": pub_date,
                "title": title[:60],
                "category": _classify_text(full_text),
                "importance": importance,
                "source": "eastmoney",
            })

        print(f"  东方财富快讯: 扫描{len(items)}条, AI高重要性{len(events)}条")
    except Exception as e:
        print(f"  东方财富快讯失败: {e}")
    return events


# ============================================================
# 信息源3: akshare个股新闻（AI龙头股）
# ============================================================

# AI龙头股代码（覆盖各子赛道）
AI_LEADER_STOCKS = [
    "300496",  # 中科创达（AI应用）
    "002230",  # 科大讯飞（语音AI）
    "688256",  # 寒武纪（AI芯片）
    "603019",  # 中科曙光（算力）
    "300124",  # 汇川技术（机器人）
    "688041",  # 海光信息（AI芯片）
    "000977",  # 浪潮信息（AI服务器）
    "688111",  # 金山办公（AI应用）
]


def fetch_akshare_stock_news(days_back=3):
    """通过akshare获取AI龙头股的新闻"""
    import akshare as ak
    events = []
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    for code in AI_LEADER_STOCKS:
        try:
            df = ak.stock_news_em(symbol=code)
            if df is None or df.empty:
                continue
            for _, row in df.iterrows():
                title = str(row.get("新闻标题", ""))
                content = str(row.get("新闻内容", ""))[:200]
                pub_time = str(row.get("发布时间", ""))[:10]

                if pub_time < cutoff:
                    continue
                if not _is_ai_related(title + content):
                    continue

                importance = _score_importance(title, content)
                if importance < MIN_EVENT_IMPORTANCE:
                    continue

                events.append({
                    "date": pub_time,
                    "title": title[:60],
                    "category": _classify_text(title + content),
                    "importance": importance,
                    "source": "akshare_news",
                })
            time.sleep(0.5)
        except Exception:
            continue

    # 去重
    seen = set()
    unique = []
    for ev in events:
        key = ev["title"][:25]
        if key not in seen:
            seen.add(key)
            unique.append(ev)

    print(f"  akshare龙头股新闻: 扫描{len(AI_LEADER_STOCKS)}只, AI高重要性{len(unique)}条")
    return unique


# ============================================================
# 信息源4: A股AI概念板块异动
# ============================================================

def detect_board_anomalies():
    """检测AI概念板块当日异动（涨跌>3%）- 成分股聚合(腾讯/新浪), 东财作 fallback"""
    events = []
    try:
        from board_quote import get_board_realtime_with_fallback
        quotes = get_board_realtime_with_fallback(ALL_BOARDS)
        today = pd.Timestamp.now().strftime("%Y-%m-%d")

        for board_name in ALL_BOARDS:
            q = quotes.get(board_name)
            if not q:
                continue
            change = q.get("change_pct", 0)
            if abs(change) >= 3:
                importance = 5 if abs(change) >= 5 else 4
                direction = "大涨" if change > 0 else "大跌"
                events.append({
                    "date": today,
                    "title": f"{board_name}{direction}{change:+.1f}%",
                    "category": "industry",
                    "importance": importance,
                    "source": "board_anomaly",
                })
        print(f"  板块异动: {len(events)}个" if events else "  板块异动: 无")
    except Exception as e:
        print(f"  板块异动检测失败: {e}")
    return events


# ============================================================
# 信息源5: Weekly_Report HTML（补充）
# ============================================================

CAT_MAP = {
    "cat-llm": "llm", "cat-multimodal": "multimodal",
    "cat-product": "product", "cat-research": "research",
    "cat-industry": "industry", "cat-open_source": "open_source",
    "cat-open-source": "open_source", "cat-policy": "policy",
    "cat-other": "industry",
}


def parse_newsletter_html(html_path):
    from bs4 import BeautifulSoup
    events = []
    basename = os.path.basename(html_path)
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", basename)
    if not date_match:
        return events
    report_date = date_match.group(1)

    with open(html_path, encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    for card in soup.find_all("div", class_="article-card"):
        imp_tag = card.find("span", class_=re.compile(r"importance-\d"))
        importance = 3
        if imp_tag:
            for cls in imp_tag.get("class", []):
                m = re.match(r"importance-(\d)", cls)
                if m:
                    importance = int(m.group(1))
                    break
        if importance < MIN_EVENT_IMPORTANCE:
            continue

        title_tag = card.find(["h2", "h3", "h4"])
        title = title_tag.get_text(strip=True) if title_tag else ""

        category = "industry"
        cat_tag = card.find("span", class_=re.compile(r"cat-"))
        if cat_tag:
            for cls in cat_tag.get("class", []):
                if cls in CAT_MAP:
                    category = CAT_MAP[cls]
                    break

        article_date = report_date
        meta = card.find("div", class_="article-meta")
        if meta:
            d_match = re.search(r"(\d{4}-\d{2}-\d{2})", meta.get_text())
            if d_match:
                article_date = d_match.group(1)

        events.append({
            "date": article_date,
            "title": title[:60],
            "category": category,
            "importance": importance,
            "source": "weekly_report",
        })
    return events


def parse_weekly_reports(days_back=7):
    events = []
    if not os.path.isdir(WEEKLY_REPORT_OUTPUT):
        return events
    cutoff = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
    for fname in sorted(os.listdir(WEEKLY_REPORT_OUTPUT)):
        if fname.endswith(".html") and fname.startswith("newsletter_"):
            date_match = re.search(r"(\d{4}-\d{2}-\d{2})", fname)
            if date_match and date_match.group(1) >= cutoff:
                parsed = parse_newsletter_html(os.path.join(WEEKLY_REPORT_OUTPUT, fname))
                events.extend(parsed)
                if parsed:
                    print(f"  {fname}: {len(parsed)}条")
    print(f"  Weekly_Report: {len(events)}条") if events else print("  Weekly_Report: 0条")
    return events


# ============================================================
# 历史手动事件（回测用）
# ============================================================

HISTORICAL_EVENTS = [
    {"date": "2023-01-30", "title": "ChatGPT月活破亿", "category": "llm", "importance": 5, "source": "manual"},
    {"date": "2023-02-07", "title": "百度宣布文心一言即将发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2023-03-14", "title": "GPT-4发布，支持多模态", "category": "multimodal", "importance": 5, "source": "manual"},
    {"date": "2023-03-16", "title": "百度文心一言正式发布", "category": "llm", "importance": 5, "source": "manual"},
    {"date": "2023-04-10", "title": "阿里通义千问发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2023-05-06", "title": "科大讯飞星火大模型发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2023-07-06", "title": "Claude 2发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2023-08-31", "title": "国内首批8家大模型通过备案", "category": "policy", "importance": 5, "source": "manual"},
    {"date": "2023-11-06", "title": "GPTs和GPT-4 Turbo发布", "category": "product", "importance": 5, "source": "manual"},
    {"date": "2024-02-15", "title": "OpenAI Sora发布", "category": "multimodal", "importance": 5, "source": "manual"},
    {"date": "2024-03-04", "title": "Claude 3发布", "category": "llm", "importance": 5, "source": "manual"},
    {"date": "2024-05-13", "title": "GPT-4o发布", "category": "multimodal", "importance": 5, "source": "manual"},
    {"date": "2024-06-20", "title": "Claude 3.5 Sonnet发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2024-08-06", "title": "特斯拉Optimus机器人新进展", "category": "robotics", "importance": 4, "source": "manual"},
    {"date": "2024-09-12", "title": "OpenAI o1推理模型发布", "category": "research", "importance": 5, "source": "manual"},
    {"date": "2024-10-22", "title": "Claude Computer Use发布", "category": "product", "importance": 4, "source": "manual"},
    {"date": "2024-12-05", "title": "Google Gemini 2.0发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2024-12-20", "title": "OpenAI o3推理模型发布", "category": "research", "importance": 5, "source": "manual"},
    {"date": "2025-01-20", "title": "DeepSeek-R1发布并开源", "category": "open_source", "importance": 5, "source": "manual"},
    {"date": "2025-01-27", "title": "DeepSeek全球爆火", "category": "open_source", "importance": 5, "source": "manual"},
    {"date": "2025-02-04", "title": "DeepSeek概念板块暴涨14.73%", "category": "open_source", "importance": 5, "source": "manual"},
    {"date": "2025-03-04", "title": "Claude 3.7 Sonnet发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2025-04-14", "title": "Claude 4 Opus/Sonnet发布", "category": "llm", "importance": 5, "source": "manual"},
    {"date": "2025-06-10", "title": "Apple WWDC 2025 AI深度整合iOS", "category": "product", "importance": 5, "source": "manual"},
    {"date": "2025-09-22", "title": "OpenAI Orion大模型发布", "category": "llm", "importance": 5, "source": "manual"},
    {"date": "2026-01-05", "title": "14只AIGC概念股涨停", "category": "product", "importance": 5, "source": "manual"},
    {"date": "2026-01-24", "title": "Claude 4.5 Sonnet发布", "category": "llm", "importance": 4, "source": "manual"},
    {"date": "2026-03-10", "title": "Claude Opus 4.6发布", "category": "llm", "importance": 5, "source": "manual"},
]


# ============================================================
# 公共接口
# ============================================================

def map_events_to_boards(events_df):
    mapped_boards = []
    for _, row in events_df.iterrows():
        cat = row["category"]
        boards = BOARD_MAPPING.get(cat, BOARD_MAPPING.get("industry", ["人工智能"]))
        mapped_boards.append("|".join(boards))
    events_df["mapped_boards"] = mapped_boards
    return events_df


def map_events_to_segments(events_df):
    segments = []
    for _, row in events_df.iterrows():
        text = str(row.get("title", ""))
        seg = _classify_segment(text)
        segments.append(seg)
    events_df["segment"] = segments
    return events_df


def fetch_today_events(days_back=3):
    """每日自主采集：从多个实时源获取近N天AI事件（scan/notify用）"""
    print("=" * 60)
    print(f"自主采集AI事件（近{days_back}天）")
    print("=" * 60)

    all_events = []
    all_events.extend(fetch_sina_tech(days_back))
    all_events.extend(fetch_eastmoney_news(days_back))
    all_events.extend(fetch_akshare_stock_news(days_back))
    all_events.extend(detect_board_anomalies())
    all_events.extend(parse_weekly_reports(days_back))

    try:
        from roadmap_signals import fetch_roadmap_events
        roadmap_events = fetch_roadmap_events(days_back)
        all_events.extend(roadmap_events)
        print(f"  roadmap_signals: {len(roadmap_events)}条")
    except Exception as e:
        print(f"  roadmap_signals跳过: {e}")

    df = pd.DataFrame(all_events) if all_events else pd.DataFrame()
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df = df.dropna(subset=["date"])
        df = df.drop_duplicates(subset=["title"], keep="first")
        df = df.sort_values("date", ascending=False)
        df = map_events_to_boards(df)
        df = map_events_to_segments(df)

    print(f"\n汇总: {len(df)}条事件")
    if not df.empty:
        print(f"  来源: {df['source'].value_counts().to_dict()}")
    return df


def build_event_timeline():
    """构建完整事件时间线（含历史，用于回测和build命令）"""
    print("=" * 60)
    print("构建AI事件时间线（历史+实时）")
    print("=" * 60)

    all_events = list(HISTORICAL_EVENTS)
    print(f"[历史事件] {len(all_events)}条")

    print("\n[实时采集]")
    all_events.extend(fetch_sina_tech(days_back=7))
    all_events.extend(fetch_eastmoney_news(days_back=7))
    all_events.extend(fetch_akshare_stock_news(days_back=7))
    all_events.extend(detect_board_anomalies())
    print("\n[Weekly_Report]")
    all_events.extend(parse_weekly_reports(days_back=30))

    df = pd.DataFrame(all_events)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date"])
    df = df.sort_values("date").drop_duplicates(subset=["date", "title"], keep="first")
    df = map_events_to_boards(df)

    df.to_csv(EVENTS_FILE, index=False, encoding="utf-8-sig")
    print(f"\n事件时间线: {len(df)}条, 保存至 {EVENTS_FILE}")
    print(f"  来源: {df['source'].value_counts().to_dict()}")
    print(f"  重要性: {df['importance'].value_counts().sort_index().to_dict()}")
    return df


if __name__ == "__main__":
    build_event_timeline()
