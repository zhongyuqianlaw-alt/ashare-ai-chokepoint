"""事件驱动回测引擎 - AI事件 → 板块反应 → 策略验证"""
import os
import json
import pandas as pd
import numpy as np
from config import (
    CLEAN_DATA_FILE, BOARD_VOLUME_RATIO,
    STOP_LOSS, TAKE_PROFIT, HOLD_DAYS,
    BOARD_MAPPING, BOARD_HISTORY_DIR, DATA_DIR,
)

SUPPLY_CHAIN_FILE = os.path.join(DATA_DIR, "supply_chain_map.json")
_BOARD_CACHE = {}


def _ttest_1samp(x):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 2:
        return 0.0, 1.0
    se = x.std(ddof=1) / np.sqrt(n)
    if se == 0:
        return 0.0, 1.0
    t = x.mean() / se
    p = 2 * (1 - _t_cdf(abs(t), n - 1))
    return t, p


def _ttest_welch(a, b):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return 0.0, 1.0
    va, vb = a.var(ddof=1), b.var(ddof=1)
    se = np.sqrt(va / na + vb / nb)
    if se == 0:
        return 0.0, 1.0
    t = (a.mean() - b.mean()) / se
    df = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
    p = 2 * (1 - _t_cdf(abs(t), df))
    return t, p


def _t_cdf(t, df):
    x = df / (df + t * t)
    return 1 - 0.5 * _betainc(df / 2, 0.5, x)


def _betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = _lgamma(a) + _lgamma(b) - _lgamma(a + b)
    front = np.exp(a * np.log(x) + b * np.log(1 - x) - lbeta) / a
    cf, c, d = 1.0, 1.0, 0.0
    for i in range(200):
        m = i // 2
        if i == 0:
            num = 1.0
        elif i % 2 == 0:
            num = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        else:
            num = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        d = 1 + num * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1 + num / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1 / d
        delta = c * d
        cf *= delta
        if abs(delta - 1) < 1e-10:
            break
    return front * (cf - 1)


def _lgamma(x):
    from math import lgamma
    return lgamma(x)


def load_data():
    df = pd.read_csv(CLEAN_DATA_FILE, parse_dates=["event_date", "trade_date"])
    print(f"数据加载: {len(df)}条, 事件{df['event_title'].nunique()}个, "
          f"板块{df['board'].nunique()}个")
    return df


def load_board_history(board):
    if board in _BOARD_CACHE:
        return _BOARD_CACHE[board]
    path = os.path.join(BOARD_HISTORY_DIR, f"{board}.csv")
    if not os.path.exists(path):
        _BOARD_CACHE[board] = None
        return None
    h = pd.read_csv(path, parse_dates=["日期"])
    h = h.sort_values("日期").reset_index(drop=True)
    _BOARD_CACHE[board] = h
    return h


def event_impact_analysis(df):
    print("\n" + "=" * 70)
    print("AI事件对A股概念板块的影响分析")
    print("=" * 70)

    print("\n--- 按事件重要性 ---")
    for imp in sorted(df["importance"].unique()):
        sub = df[df["importance"] == imp]
        for hold in HOLD_DAYS:
            col = f"pct_{hold}d"
            if col in sub.columns:
                valid = sub[col].dropna()
                if len(valid) >= 5:
                    print(f"  重要性{imp} 后{hold:2d}日: n={len(valid):4d} "
                          f"均值{valid.mean():+.2f}% 中位{valid.median():+.2f}% "
                          f"胜率{(valid > 0).mean():.0%}")

    print("\n--- 按事件类别 ---")
    for cat in sorted(df["category"].unique()):
        sub = df[df["category"] == cat]
        boards = BOARD_MAPPING.get(cat, ["?"])
        for hold in HOLD_DAYS:
            col = f"pct_{hold}d"
            if col in sub.columns:
                valid = sub[col].dropna()
                if len(valid) >= 3:
                    print(f"  {cat:15s} 后{hold:2d}日: n={len(valid):3d} "
                          f"均值{valid.mean():+.2f}% 胜率{(valid > 0).mean():.0%} "
                          f"→ {', '.join(boards[:2])}")

    print("\n--- 按板块 ---")
    for board in sorted(df["board"].unique()):
        sub = df[df["board"] == board]
        for hold in [5, 10]:
            col = f"pct_{hold}d"
            if col in sub.columns:
                valid = sub[col].dropna()
                if len(valid) >= 3:
                    print(f"  {board:16s} 后{hold:2d}日: n={len(valid):3d} "
                          f"均值{valid.mean():+.2f}% 胜率{(valid > 0).mean():.0%}")


def signal_comparison(df):
    print("\n" + "=" * 70)
    print("信号组合对比")
    print("=" * 70)

    for hold in HOLD_DAYS:
        col = f"pct_{hold}d"
        excess_col = f"excess_{hold}d"
        if col not in df.columns:
            continue

        print(f"\n持有{hold}日:")
        print(f"{'策略':30s} {'样本':>6s} {'均值':>8s} {'中位':>8s} {'胜率':>6s} {'超额':>8s}")
        print("-" * 72)

        valid = df[col].dropna()
        excess = df[excess_col].dropna() if excess_col in df.columns else pd.Series()
        line = (f"{'所有事件(基准)':30s} {len(valid):6d} "
                f"{valid.mean():+7.2f}% {valid.median():+7.2f}% "
                f"{(valid > 0).mean():5.0%} ")
        line += f"{excess.mean():+7.2f}%" if len(excess) > 0 else ""
        print(line)

        sub = df[df["importance"] == 5]
        v = sub[col].dropna()
        e = sub[excess_col].dropna() if excess_col in sub.columns else pd.Series()
        if len(v) >= 3:
            line = (f"{'仅重要性=5':30s} {len(v):6d} "
                    f"{v.mean():+7.2f}% {v.median():+7.2f}% "
                    f"{(v > 0).mean():5.0%} ")
            line += f"{e.mean():+7.2f}%" if len(e) > 0 else ""
            print(line)

        sub = df[(df["importance"] == 5) & (df["volume_ratio"] >= BOARD_VOLUME_RATIO)]
        v = sub[col].dropna()
        e = sub[excess_col].dropna() if excess_col in sub.columns else pd.Series()
        if len(v) >= 3:
            line = (f"{'重要性5 + 放量确认':30s} {len(v):6d} "
                    f"{v.mean():+7.2f}% {v.median():+7.2f}% "
                    f"{(v > 0).mean():5.0%} ")
            line += f"{e.mean():+7.2f}%" if len(e) > 0 else ""
            print(line)

        sub = df[(df["importance"] >= 4) & (df["volume_ratio"] >= BOARD_VOLUME_RATIO)]
        v = sub[col].dropna()
        e = sub[excess_col].dropna() if excess_col in sub.columns else pd.Series()
        if len(v) >= 3:
            line = (f"{'重要性>=4 + 放量确认':30s} {len(v):6d} "
                    f"{v.mean():+7.2f}% {v.median():+7.2f}% "
                    f"{(v > 0).mean():5.0%} ")
            line += f"{e.mean():+7.2f}%" if len(e) > 0 else ""
            print(line)

        if excess_col in df.columns and "excess_5d" in df.columns and hold > 5:
            sub = df[df["excess_5d"] > 0]
            v = sub[col].dropna()
            if len(v) >= 3:
                print(f"{'5日超额>0续持':30s} {len(v):6d} "
                      f"{v.mean():+7.2f}% {v.median():+7.2f}% "
                      f"{(v > 0).mean():5.0%}")


def per_event_analysis(df):
    print("\n" + "=" * 70)
    print("重大事件逐一分析(importance=5)")
    print("=" * 70)

    events_5 = df[df["importance"] == 5].groupby(["event_date", "event_title"]).agg({
        "pct_5d": ["mean", "count"],
        "pct_10d": "mean",
        "pct_20d": "mean",
        "volume_ratio": "mean",
    }).reset_index()
    events_5.columns = ["date", "title", "avg_5d", "n_boards", "avg_10d", "avg_20d", "avg_vol_ratio"]
    events_5 = events_5.sort_values("date")

    print(f"\n{'日期':12s} {'板块数':>4s} {'5日':>8s} {'10日':>8s} {'20日':>8s} {'放量比':>6s} 事件")
    print("-" * 90)
    for _, row in events_5.iterrows():
        d = row["date"].strftime("%Y-%m-%d") if hasattr(row["date"], "strftime") else str(row["date"])[:10]
        print(f"{d} {row['n_boards']:4.0f} "
              f"{row['avg_5d']:+7.2f}% {row['avg_10d']:+7.2f}% {row['avg_20d']:+7.2f}% "
              f"{row['avg_vol_ratio']:5.1f}x {row['title'][:40]}")


def category_board_heatmap(df):
    print("\n" + "=" * 70)
    print("类别 × 板块 交叉分析 (10日涨幅均值)")
    print("=" * 70)

    if "pct_10d" not in df.columns:
        return

    pivot = df.pivot_table(values="pct_10d", index="category", columns="board",
                           aggfunc="mean")
    pivot = pivot.dropna(axis=0, how="all").dropna(axis=1, how="all")
    if pivot.empty:
        print("数据不足")
        return

    boards = list(pivot.columns)
    print(f"{'':15s}", end="")
    for b in boards:
        print(f" {b[:6]:>7s}", end="")
    print()
    print("-" * (15 + 8 * len(boards)))

    for cat in pivot.index:
        print(f"{cat:15s}", end="")
        for b in boards:
            val = pivot.loc[cat, b]
            if pd.notna(val):
                print(f" {val:+6.1f}%", end="")
            else:
                print(f"     - ", end="")
        print()


def _path_from_t0(history, trade_date, hold_days):
    if history is None:
        return None
    idx = history.index[history["日期"] == trade_date]
    if len(idx) == 0:
        idx = history.index[history["日期"] >= trade_date]
        if len(idx) == 0:
            return None
    start = idx[0]
    end = min(start + hold_days, len(history) - 1)
    if end <= start:
        return None
    return history.iloc[start:end + 1]["收盘"].values


def _walk_forward_exit(prices):
    if prices is None or len(prices) < 2:
        return None, None
    p0 = prices[0]
    for i in range(1, len(prices)):
        r = prices[i] / p0 - 1
        if r <= STOP_LOSS:
            return STOP_LOSS, i
        if r >= TAKE_PROFIT:
            return TAKE_PROFIT, i
    final = prices[-1] / p0 - 1
    return final, len(prices) - 1


def simulate_trading_timeseries(df):
    print("\n" + "=" * 70)
    print("模拟交易回测 (时序止损止盈, 板块价格序列驱动)")
    print("=" * 70)

    for hold in HOLD_DAYS:
        sub = df[(df["importance"] == 5) & (df["volume_ratio"] >= BOARD_VOLUME_RATIO)].copy()
        sub = sub.sort_values("trade_date").reset_index(drop=True)
        if sub.empty:
            continue

        rets, exit_days = [], []
        for _, row in sub.iterrows():
            h = load_board_history(row["board"])
            prices = _path_from_t0(h, row["trade_date"], hold)
            ret, ed = _walk_forward_exit(prices)
            if ret is None:
                continue
            rets.append(ret * 100)
            exit_days.append(ed)

        if not rets:
            continue

        r = np.array(rets)
        ed = np.array(exit_days)
        print(f"\n--- 上限{hold}日 (imp=5, 放量>={BOARD_VOLUME_RATIO}, "
              f"止损{STOP_LOSS:.0%}/止盈{TAKE_PROFIT:.0%}) ---")
        print(f"总交易: {len(r)}  实际平均持仓: {ed.mean():.1f}日")
        print(f"胜率: {(r > 0).mean():.1%}")
        print(f"均值收益: {r.mean():+.2f}%   中位: {np.median(r):+.2f}%")
        sl_hit = (r <= STOP_LOSS * 100 + 1e-6).sum()
        tp_hit = (r >= TAKE_PROFIT * 100 - 1e-6).sum()
        print(f"触发止损: {sl_hit}笔 ({sl_hit/len(r):.0%})  "
              f"触发止盈: {tp_hit}笔 ({tp_hit/len(r):.0%})")

        cumulative = (1 + r / 100).cumprod()
        peak = np.maximum.accumulate(cumulative)
        max_dd = ((cumulative - peak) / peak).min() * 100
        print(f"累计净值: {cumulative[-1]:.2f}  最大回撤: {max_dd:+.1f}%")

        sub2 = sub.iloc[:len(r)].copy()
        sub2["sim_return"] = r
        sub2["year"] = sub2["trade_date"].dt.year
        print(f"\n  {'年份':>6s} {'交易':>6s} {'胜率':>6s} {'均收益':>8s}")
        print("  " + "-" * 30)
        for year in sorted(sub2["year"].unique()):
            yt = sub2[sub2["year"] == year]
            print(f"  {year:6d} {len(yt):6d} "
                  f"{(yt['sim_return'] > 0).mean():5.0%} "
                  f"{yt['sim_return'].mean():+7.2f}%")


def importance_gradient(df):
    print("\n" + "=" * 70)
    print("重要性梯度检验 (imp=5 vs imp=4)")
    print("=" * 70)

    for hold in HOLD_DAYS:
        excess_col = f"excess_{hold}d"
        if excess_col not in df.columns:
            continue
        g5 = df[df["importance"] == 5][excess_col].dropna()
        g4 = df[df["importance"] == 4][excess_col].dropna()
        if len(g5) < 5 or len(g4) < 5:
            continue
        t5, p5 = _ttest_1samp(g5)
        t4, p4 = _ttest_1samp(g4)
        tw, pw = _ttest_welch(g5, g4)
        print(f"\n超额收益{hold}日:")
        print(f"  imp=5: n={len(g5):4d}  均值{g5.mean():+.2f}%  t={t5:+.2f} p={p5:.3f}  "
              f"{'***显著' if p5 < 0.05 else '不显著'}")
        print(f"  imp=4: n={len(g4):4d}  均值{g4.mean():+.2f}%  t={t4:+.2f} p={p4:.3f}  "
              f"{'***显著' if p4 < 0.05 else '不显著'}")
        print(f"  差异:  imp5-imp4={g5.mean()-g4.mean():+.2f}%  "
              f"Welch t={tw:+.2f} p={pw:.3f}  "
              f"{'***显著' if pw < 0.05 else '不显著'}")


def supply_chain_dimension(df):
    print("\n" + "=" * 70)
    print("供应链维度: CS>=4 股票池 × importance=5 事件后板块反应")
    print("=" * 70)

    if not os.path.exists(SUPPLY_CHAIN_FILE):
        print(f"未找到 {SUPPLY_CHAIN_FILE}")
        return

    with open(SUPPLY_CHAIN_FILE) as f:
        m = json.load(f)

    by_cs = {}
    for seg in m["segments"]:
        for st in seg["stocks"]:
            cs = st.get("chokepoint_score", 0)
            if cs >= 4:
                by_cs.setdefault(cs, []).append({
                    "code": str(st["code"]).zfill(6),
                    "name": st["name"],
                    "segment": seg["segment"],
                })

    total = sum(len(v) for v in by_cs.values())
    print(f"\n供应链股票池: 总计{total}只 (CS>=4)")
    for cs in sorted(by_cs.keys(), reverse=True):
        print(f"  CS={cs}: {len(by_cs[cs])}只 "
              f"({', '.join(s['name'] for s in by_cs[cs][:5])}{'...' if len(by_cs[cs])>5 else ''})")

    print("\n--- importance=5 事件后, 各供应链段所属板块反应 ---")
    imp5 = df[df["importance"] == 5]
    if imp5.empty:
        print("无 imp=5 事件")
        return

    seg_to_board = {
        "CPO/硅光光通信": ["算力概念", "人工智能"],
        "GPU/AI芯片": ["AI芯片", "算力概念"],
        "HBM/先进存储": ["AI芯片"],
        "AI服务器/液冷": ["算力概念"],
        "光模块": ["算力概念"],
        "PCB/载板": ["AI芯片"],
        "AI应用": ["AI应用", "AIGC概念"],
        "机器人/具身智能": ["机器人概念", "人形机器人"],
    }

    print(f"\n{'段':22s} {'CS>=4':>5s} {'相关板块':25s} "
          f"{'5d均值':>8s} {'10d均值':>9s} {'20d均值':>9s} {'胜率10d':>8s}")
    print("-" * 95)

    for seg in m["segments"]:
        seg_name = seg["segment"]
        n_cs4 = sum(1 for s in seg["stocks"] if s.get("chokepoint_score", 0) >= 4)
        boards = seg_to_board.get(seg_name)
        if not boards:
            boards_match = [b for b in df["board"].unique()
                           if any(kw in b for kw in seg_name.split("/"))]
        else:
            boards_match = boards
        if not boards_match:
            continue
        rows = imp5[imp5["board"].isin(boards_match)]
        if rows.empty:
            continue
        r5 = rows["pct_5d"].dropna()
        r10 = rows["pct_10d"].dropna()
        r20 = rows["pct_20d"].dropna()
        if len(r10) == 0:
            continue
        win10 = (r10 > 0).mean()
        print(f"{seg_name[:22]:22s} {n_cs4:5d} {', '.join(boards_match)[:25]:25s} "
              f"{r5.mean():+7.2f}% {r10.mean():+8.2f}% {r20.mean():+8.2f}% "
              f"{win10:7.0%}")


def run_backtest():
    df = load_data()

    event_impact_analysis(df)
    signal_comparison(df)
    importance_gradient(df)
    per_event_analysis(df)
    category_board_heatmap(df)
    supply_chain_dimension(df)
    simulate_trading_timeseries(df)

    print("\n回测完成。")


if __name__ == "__main__":
    run_backtest()
