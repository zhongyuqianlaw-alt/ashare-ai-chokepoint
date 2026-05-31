"""微信推送 - AI事件驱动策略 (买卖建议形式, 不接入实盘)"""
import os
from datetime import datetime

import requests

from config import PUSHPLUS_TOKEN, STOP_LOSS, TAKE_PROFIT
from recommendation_tracker import (
    add_recommendations, evaluate_open_positions,
)


def _md_table(headers: list, rows: list) -> str:
    if not rows:
        return "_无_\n"
    out = ["| " + " | ".join(headers) + " |"]
    out.append("| " + " | ".join(["---"] * len(headers)) + " |")
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def _section_events(events) -> str:
    if events is None or len(events) == 0:
        return "_无 importance=5 事件_\n"
    high = events[events["importance"] >= 5] if "importance" in events.columns else events
    if high.empty:
        return "_无 importance=5 事件_\n"
    lines = []
    for _, ev in high.iterrows():
        d = ev["date"].strftime("%m-%d") if hasattr(ev["date"], "strftime") else str(ev["date"])[:10]
        cat = ev.get("category", "")
        seg = ev.get("segment", "") if "segment" in ev else ""
        lines.append(f"- [{d}] {ev['title'][:40]} - {cat}" + (f" - {seg}" if seg else ""))
    return "\n".join(lines)


def _section_buy(buys: list) -> str:
    if not buys:
        return "_今日无新买入信号_\n"
    rows = []
    for c in buys[:10]:
        rows.append([
            c["code"], c["name"], f"{c['score']:.2f}",
            int(c["cs"]), c.get("segment", "")[:14],
            c.get("event_title", "")[:20],
        ])
    return _md_table(["代码", "名称", "Score", "CS", "Segment", "触发事件"], rows)


def _section_holding(holding: list) -> str:
    if not holding:
        return "_无持仓_\n"
    rows = []
    for h in holding:
        ret = h.get("return_pct", 0)
        ret_str = f"{ret:+.2f}%" if isinstance(ret, (int, float)) else str(ret)
        note = h.get("note", "")
        rows.append([
            h["code"], h["name"], h["rec_date"],
            f"{h.get('days_held', 0)}d", ret_str + (f" ({note})" if note else ""),
        ])
    return _md_table(["代码", "名称", "入场日", "持有", "当前收益"], rows)


def _section_sell(sell: list) -> str:
    if not sell:
        return "_今日无卖出触发_\n"
    lines = []
    for s in sell:
        lines.append(
            f"- {s['code']} {s['name']} 触发: **{s['exit_reason']}** | "
            f"{s['entry_price']:.2f} → {s['exit_price']:.2f} "
            f"收益 {s['return_pct']:+.2f}% (持有 {s['days_held']}d)"
        )
    return "\n".join(lines)


def _section_boards(board_signals: dict, vr_threshold: float = 1.5) -> str:
    if not board_signals:
        return "_板块行情 API 不可用_\n"
    hot = []
    for name, sig in board_signals.items():
        vr = float(sig.get("volume_ratio", 0) or 0)
        if vr >= vr_threshold:
            hot.append((name, vr, float(sig.get("change_pct", 0) or 0)))
    if not hot:
        return f"_无板块量比 >= {vr_threshold}_\n"
    hot.sort(key=lambda x: -x[1])
    lines = [f"- {n} 量比 {vr:.2f}x 今日 {chg:+.2f}%" for n, vr, chg in hot]
    return "\n".join(lines)


def _section_roadmap(active_windows: list) -> str:
    if not active_windows:
        return "_未来 14 天无计划事件窗口_\n"
    lines = []
    for w in active_windows[:8]:
        sign = "+" if w["days_to_anchor"] >= 0 else ""
        lines.append(
            f"- [{w['anchor_date']}] ({sign}{w['days_to_anchor']}d) "
            f"{w['name']} → {w['segment']}"
        )
    return "\n".join(lines)


def build_message(candidates: list, events, board_signals: dict,
                  active_windows: list, today: datetime = None) -> tuple:
    """组装日报: 写入新推荐 → 评估老仓位 → 拼装 markdown"""
    today = today or datetime.now()
    date_str = today.strftime("%Y-%m-%d %H:%M")

    n_added = add_recommendations(candidates or [], today=today)
    eval_result = evaluate_open_positions(today=today)
    holding, sell = eval_result["holding"], eval_result["sell"]

    lines = [f"# AI事件驱动日报 {date_str}\n"]

    n_events = 0
    if events is not None and len(events) > 0 and "importance" in events.columns:
        n_events = int((events["importance"] >= 5).sum())
    lines.append(f"## 今日 importance=5 事件 ({n_events} 条)")
    lines.append(_section_events(events))
    lines.append("")

    lines.append(f"## 建议买入 (今日新增 {n_added} 只)")
    lines.append(_section_buy(candidates or []))
    lines.append("")

    lines.append(f"## 持仓观察 ({len(holding)} 只)")
    lines.append(_section_holding(holding))
    lines.append("")

    lines.append(f"## 建议卖出 ({len(sell)} 只)")
    lines.append(_section_sell(sell))
    lines.append("")

    lines.append("## 板块状态 (量比 >= 1.5)")
    lines.append(_section_boards(board_signals or {}))
    lines.append("")

    lines.append("## 路线图预警 (近 14 天)")
    lines.append(_section_roadmap(active_windows or []))
    lines.append("")

    lines.append("---")
    lines.append(f"**规则**: 止损 {STOP_LOSS:.0%} | 止盈 +{TAKE_PROFIT:.0%} | "
                 f"最长持 20 交易日 | 自动跟踪 recommendations_log.csv")

    title = (f"AI日报: 买入{n_added} 持仓{len(holding)} 卖出{len(sell)}"
             if (n_added or holding or sell) else "AI日报: 暂无信号")
    return title, "\n".join(lines)


def push_to_pushplus(title: str, content: str) -> bool:
    if os.environ.get("DRY_RUN"):
        print(f"\n[DRY_RUN] 跳过推送, 仅终端输出 title={title}\n")
        print(content)
        return True
    if not PUSHPLUS_TOKEN:
        print("\nPushPlus token 未配置, 仅终端输出:\n")
        print(content)
        return False
    s = requests.Session()
    s.trust_env = False
    try:
        resp = s.post("http://www.pushplus.plus/send", json={
            "token": PUSHPLUS_TOKEN,
            "title": title,
            "content": content,
            "template": "markdown",
        }, timeout=30)
        ok = resp.ok and resp.json().get("code") == 200
        if ok:
            print(f"推送成功: {title}")
        else:
            print(f"推送失败: {resp.text}")
            print(content)
        return ok
    except Exception as e:
        print(f"推送异常: {e}")
        print(content)
        return False


def notify_daily(candidates: list, events=None, board_signals: dict = None,
                 active_windows: list = None) -> bool:
    title, content = build_message(candidates, events, board_signals, active_windows)
    return push_to_pushplus(title, content)
