"""实时筛选 - 事件触发 + 板块放量确认 + 供应链卡位排序"""
import os
import pandas as pd
from config import ALL_BOARDS, BOARD_VOLUME_RATIO
from ranking import load_supply_chain_map, rank_supply_chain

for k in list(os.environ.keys()):
    if "proxy" in k.lower():
        os.environ.pop(k, None)


def _session():
    import requests
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    return s


def get_recent_events(days_back=3):
    from event_parser import fetch_today_events
    return fetch_today_events(days_back)


def check_board_momentum():
    """板块动量: 优先 board_quote 成分股聚合(腾讯/新浪), 东财作最后 fallback"""
    print("\n检查板块动量...")
    from board_quote import get_board_realtime_with_fallback
    quotes = get_board_realtime_with_fallback(ALL_BOARDS)
    if not quotes:
        print("获取板块行情失败 (腾讯/新浪/东财均不可用)")
        return pd.DataFrame()

    results = []
    for board_name in ALL_BOARDS:
        q = quotes.get(board_name)
        if not q:
            continue
        results.append({
            "board": board_name,
            "change_pct": q.get("change_pct", 0),
            "amount": q.get("amount", 0),
            "momentum_5d": q.get("momentum_5d", 0),
            "volume_ratio": q.get("volume_ratio", 0),
        })

    return pd.DataFrame(results)


def _build_board_signals(board_momentum):
    signals = {}
    for _, bm in board_momentum.iterrows():
        signals[bm["board"]] = {
            "volume_ratio": bm.get("volume_ratio", 0) or 0,
            "momentum_5d": bm.get("momentum_5d", 0) or 0,
            "change_pct": bm.get("change_pct", 0) or 0,
        }
    return signals


def _filter_confirmed_boards(board_signals, vr_threshold):
    return {
        name: sig for name, sig in board_signals.items()
        if (sig.get("volume_ratio", 0) or 0) >= vr_threshold
    }


def select_stocks(event, board_signals, top_n=10, stock_map=None):
    """按 ranking.rank_supply_chain 为单一事件选股"""
    ev = event.to_dict() if hasattr(event, "to_dict") else dict(event)
    ranked = rank_supply_chain(ev, board_signals, top_n=top_n, stock_map=stock_map)
    out = []
    for code, name, score, bd in ranked:
        out.append({
            "code": code,
            "name": name,
            "score": score,
            "segment": bd["segment"],
            "sub_link": bd["sub_link"],
            "board": bd["board"],
            "board_vr": bd["board_vr"],
            "cs": bd["cs"],
            "rev_w": bd["rev_w"],
            "ai_revenue_estimate": bd["ai_revenue_estimate"],
        })
    return out


def scan(days_back=14):
    print("=" * 60)
    print(f"AI事件驱动策略 - 机会扫描 (近{days_back}天)")
    print("=" * 60)

    print("\nStep 1: 检查近期AI事件...")
    events = get_recent_events(days_back)
    if events.empty:
        print("无活跃事件")
        return []

    high_imp = events[events["importance"] >= 5]
    print(f"活跃事件 {len(events)} 个 (importance=5: {len(high_imp)} 个):")
    for _, ev in events.iterrows():
        d = ev["date"].strftime("%m-%d") if hasattr(ev["date"], "strftime") else str(ev["date"])
        print(f"  [{d}] ★{ev['importance']} {ev['category']:12s} {ev['title'][:50]}")

    if high_imp.empty:
        print("\n无 importance=5 事件，停止扫描")
        return []

    print("\nStep 2: 板块动量检查...")
    board_momentum = check_board_momentum()
    if board_momentum.empty:
        print("无法获取板块数据")
        return []

    board_signals = _build_board_signals(board_momentum)
    confirmed = _filter_confirmed_boards(board_signals, BOARD_VOLUME_RATIO)

    for _, bm in board_momentum.iterrows():
        b = bm["board"]
        vr = bm.get("volume_ratio", 0) or 0
        mom = bm.get("momentum_5d", 0) or 0
        sig = "✓" if vr >= BOARD_VOLUME_RATIO else " "
        print(f"  {sig} {b:16s} 今日{bm.get('change_pct', 0):+.2f}% "
              f"5日动量{mom:+.1f}% 量比{vr:.2f}x")

    if not confirmed:
        print(f"\n无板块量比 >= {BOARD_VOLUME_RATIO}，停止扫描")
        return []
    print(f"\n通过放量确认: {len(confirmed)} 个板块")

    print(f"\nStep 3: 供应链卡位排序 (CS>=4, importance=5 事件)...")
    stock_map = load_supply_chain_map()
    all_candidates = []
    seen = set()

    for _, ev in high_imp.iterrows():
        ranked = select_stocks(ev, confirmed, top_n=10, stock_map=stock_map)
        if not ranked:
            continue
        for r in ranked:
            if r["code"] in seen:
                continue
            seen.add(r["code"])
            r["event_title"] = ev["title"][:30]
            r["event_category"] = ev["category"]
            r["importance"] = int(ev["importance"])
            all_candidates.append(r)

    all_candidates.sort(key=lambda x: -x["score"])

    print(f"\n{'=' * 70}")
    print(f"候选股票 ({len(all_candidates)}只 - 按 ranking.score 排序)")
    print(f"{'=' * 70}")
    print(f"{'代码':>8s} {'名称':10s} {'CS':>3s} {'量比':>6s} {'score':>7s} "
          f"{'板块':14s} 事件")
    print("-" * 90)
    for c in all_candidates[:20]:
        print(f"{c['code']:>8s} {c['name']:10s} {int(c['cs']):3d} "
              f"{c['board_vr']:5.2f}x {c['score']:7.3f} "
              f"{c['segment'][:14]:14s} {c['event_title'][:25]}")

    return all_candidates


if __name__ == "__main__":
    scan()
