"""路线图前瞻信号源 — 关键词命中 + 计划事件日历窗口"""
import os
from datetime import datetime, timedelta

for k in list(os.environ.keys()):
    if "proxy" in k.lower():
        os.environ.pop(k, None)

from event_parser import (
    fetch_sina_tech, fetch_eastmoney_news, fetch_akshare_stock_news,
)

ROADMAP_KEYWORDS = {
    "cpo": ["CPO", "硅光", "1.6T", "co-packaged", "1.6t光模块"],
    "hbm": ["HBM4", "HBM3E", "先进封装", "TSV", "混合键合"],
    "cooling": ["液冷", "GB200", "GB300", "浸没", "CDU", "数据中心散热"],
    "compute": ["昇腾910C", "昇腾950", "升腾384", "信创采购", "Atlas 900"],
    "power": ["800V HVDC", "SST", "数据中心电源"],
    "robotics": ["Optimus", "人形机器人放量", "灵巧手", "执行器"],
    "edge": ["AI眼镜", "Ray-Ban", "Meta眼镜", "AIPC", "AI手机"],
}

SCHEDULED_EVENTS = [
    {"name": "NVIDIA GTC Taipei + COMPUTEX 2026", "date": "2026-06-02", "segment": "cpo", "importance": 5,
     "source": "https://www.nvidia.com/en-tw/gtc/taipei/computex/"},
    {"name": "华为开发者大会 HDC 2026 (HarmonyOS 7)", "date": "2026-06-12", "segment": "edge", "importance": 5,
     "source": "https://developer.huawei.com/consumer/cn/hdc/2026"},
    {"name": "WAIC 2026 世界人工智能大会(上海)", "date": "2026-07-03", "segment": "compute", "importance": 5,
     "source": "https://www.worldaic.com.cn/profile"},
    {"name": "台积电 2026 Q2 法说会", "date": "2026-07-16", "segment": "hbm", "importance": 5,
     "source": "https://investor.tsmc.com/english/financial-calendar"},
    {"name": "SIGGRAPH 2026 (Los Angeles)", "date": "2026-07-19", "segment": "compute", "importance": 4,
     "source": "https://s2026.siggraph.org/"},
    {"name": "寒武纪 2026 半年报窗口", "month": 8, "segment": "compute", "importance": 4,
     "source": "https://www.cambricon.com/index.php?m=content&c=index&a=lists&catid=326"},
    {"name": "海光信息 2026 半年报窗口", "month": 8, "segment": "compute", "importance": 4,
     "source": "https://m.lejucaijing.com/company/123011.html"},
    {"name": "Hot Chips 2026 (Stanford)", "date": "2026-08-23", "segment": "compute", "importance": 5,
     "source": "https://hotchips.org/"},
    {"name": "SEMICON Taiwan 2026 (先进封装)", "date": "2026-09-02", "segment": "hbm", "importance": 5,
     "source": "https://semicontaiwan.org/"},
    {"name": "Apple iPhone 18 Pro 发布会", "date": "2026-09-09", "segment": "edge", "importance": 5,
     "source": "https://9to5mac.com/2026/04/17/iphone-18-release-date-when-apples-new-flagship-is-coming/"},
    {"name": "华为全联接大会 HC 2026 (历史窗口)", "date": "2026-09-18", "segment": "compute", "importance": 5,
     "source": "https://www.huawei.com/cn/events/huaweiconnect"},
    {"name": "OpenAI DevDay 2026", "date": "2026-09-29", "segment": "compute", "importance": 4,
     "source": "https://openai.com/index/devday-2026/"},
    {"name": "OCP Global Summit 2026 (CPO/液冷)", "date": "2026-10-12", "segment": "cooling", "importance": 5,
     "source": "https://www.opencompute.org/summit/global-summit"},
    {"name": "台积电 2026 Q3 法说会", "date": "2026-10-16", "segment": "hbm", "importance": 5,
     "source": "https://investor.tsmc.com/english/financial-calendar"},
    {"name": "NVIDIA GTC Berlin 2026", "date": "2026-10-20", "segment": "cpo", "importance": 4,
     "source": "https://www.nvidia.com/gtc/events/"},
    {"name": "NVIDIA GTC Washington DC 2026 (历史窗口)", "date": "2026-10-27", "segment": "cpo", "importance": 5,
     "source": "https://www.nvidia.com/gtc/dc/"},
    {"name": "A股 2026 三季报披露窗口 (寒武纪/海光/澜起)", "month": 10, "segment": "compute", "importance": 4,
     "source": "https://www.sse.com.cn/"},
    {"name": "Tesla Cybercab/Optimus 量产里程碑 (年末)", "date": "2026-12-15", "segment": "robotics", "importance": 4,
     "source": "https://www.webpronews.com/teslas-pivotal-2026-robotaxis-optimus-and-ai-milestones-ahead/"},
    {"name": "CES 2027 (Las Vegas)", "date": "2027-01-06", "segment": "edge", "importance": 5,
     "source": "https://www.ces.tech/"},
]

WINDOW_DAYS = 14


def _match_segment(text):
    text_lower = text.lower()
    hits = []
    for seg, keywords in ROADMAP_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in text_lower:
                hits.append((seg, kw))
                break
    return hits


def fetch_roadmap_events(days_back=7):
    raw = []
    raw.extend(fetch_sina_tech(days_back))
    raw.extend(fetch_eastmoney_news(days_back))
    raw.extend(fetch_akshare_stock_news(days_back))

    roadmap = []
    seen = set()
    for ev in raw:
        title = ev.get("title", "")
        hits = _match_segment(title)
        if not hits:
            continue
        key = title[:30]
        if key in seen:
            continue
        seen.add(key)
        for seg, kw in hits:
            roadmap.append({
                "date": ev.get("date", ""),
                "title": title,
                "segment": seg,
                "matched_keyword": kw,
                "importance": ev.get("importance", 3),
                "source": ev.get("source", ""),
            })
    return roadmap


def _anchors_of(event, ref_year):
    anchors = []
    if "date" in event:
        anchors.append(datetime.strptime(event["date"], "%Y-%m-%d"))
    elif "months" in event:
        for m in event["months"]:
            anchors.append(datetime(ref_year, m, 15))
    elif "month" in event:
        anchors.append(datetime(ref_year, event["month"], 15))
    return anchors


def detect_scheduled_window(now=None, window_days=WINDOW_DAYS):
    now = now or datetime.now()
    active = []
    for ev in SCHEDULED_EVENTS:
        for anchor in _anchors_of(ev, now.year):
            delta_days = (anchor - now).days
            if abs(delta_days) <= window_days:
                active.append({
                    "name": ev["name"],
                    "segment": ev["segment"],
                    "anchor_date": anchor.strftime("%Y-%m-%d"),
                    "days_to_anchor": delta_days,
                    "importance": ev.get("importance", 4),
                    "source": ev.get("source", ""),
                })
                break
    return active


def upcoming_events(now=None, days_ahead=30):
    now = now or datetime.now()
    upcoming = []
    for ev in SCHEDULED_EVENTS:
        for anchor in _anchors_of(ev, now.year):
            delta_days = (anchor - now).days
            if -WINDOW_DAYS <= delta_days <= days_ahead:
                upcoming.append({
                    "name": ev["name"],
                    "segment": ev["segment"],
                    "anchor_date": anchor.strftime("%Y-%m-%d"),
                    "days_to_anchor": delta_days,
                    "importance": ev.get("importance", 4),
                    "source": ev.get("source", ""),
                })
                break
    upcoming.sort(key=lambda x: x["days_to_anchor"])
    return upcoming


if __name__ == "__main__":
    now = datetime.now()
    print("=" * 70)
    print(f"今天 {now.strftime('%Y-%m-%d')} — 当前 ±{WINDOW_DAYS} 天日历窗口")
    print("=" * 70)
    windows = detect_scheduled_window(now)
    if windows:
        for w in windows:
            sign = "+" if w["days_to_anchor"] >= 0 else ""
            print(f"  [{w['anchor_date']}] imp={w['importance']} {w['segment']:8s} "
                  f"{sign}{w['days_to_anchor']:+4d}d  {w['name']}")
    else:
        print("  当前无计划事件窗口")

    print("\n" + "=" * 70)
    print("未来 30 天预警窗口")
    print("=" * 70)
    upcoming = upcoming_events(now, days_ahead=30)
    if upcoming:
        for u in upcoming:
            print(f"  [{u['anchor_date']}] imp={u['importance']} {u['segment']:8s} "
                  f"{u['days_to_anchor']:+4d}d  {u['name']}")
    else:
        print("  未来 30 天无计划事件")

    print("\n" + "=" * 70)
    print("全部 SCHEDULED_EVENTS")
    print("=" * 70)
    for ev in SCHEDULED_EVENTS:
        anchors = _anchors_of(ev, now.year)
        anchor_str = ",".join(a.strftime("%Y-%m-%d") for a in anchors)
        print(f"  [{anchor_str}] imp={ev.get('importance', 4)} "
              f"{ev['segment']:8s} {ev['name']}")
    print(f"\n  共 {len(SCHEDULED_EVENTS)} 条")
