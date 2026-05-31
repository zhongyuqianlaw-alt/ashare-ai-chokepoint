"""季度复盘 — 最近3个月策略整体表现 + 策略漂移检测"""
import os
import math
from datetime import datetime, date, timedelta

import pandas as pd
import requests

from config import DATA_DIR
from monthly_summary import infer_layer, fetch_hs300_return, LOG_FILE

OUT_FILE = os.path.join(DATA_DIR, "quarterly_review.md")

H1_V2_EXPECTED = {5: 17.66, 4: 10.08, 3: 6.23}


def load_all() -> pd.DataFrame:
    if not os.path.exists(LOG_FILE):
        return pd.DataFrame()
    df = pd.read_csv(LOG_FILE, dtype={"code": str})
    if df.empty:
        return df
    df["code"] = df["code"].str.zfill(6)
    df["rec_date"] = pd.to_datetime(df["rec_date"], errors="coerce")
    df["return_pct"] = pd.to_numeric(df["return_pct"], errors="coerce")
    df["cs"] = pd.to_numeric(df["cs"], errors="coerce").fillna(0).astype(int)
    df["layer"] = df["segment"].apply(infer_layer)
    df["is_closed"] = df["exit_date"].notna() & (df["exit_date"].astype(str) != "")
    return df


def quarter_window(today: date = None) -> tuple:
    today = today or date.today()
    start = today - timedelta(days=90)
    return start, today


def cumulative_alpha(df: pd.DataFrame, hs300_ret: float) -> dict:
    closed = df[df["is_closed"]]
    if closed.empty:
        return {"n": 0, "mean": 0.0, "alpha": 0.0, "win_rate": 0.0}
    return {
        "n": len(closed),
        "mean": closed["return_pct"].mean(),
        "alpha": closed["return_pct"].mean() - hs300_ret,
        "win_rate": (closed["return_pct"] > 0).sum() / len(closed) * 100,
    }


def sharpe_ratio(returns: pd.Series, annualize: int = 12) -> float:
    if returns.empty or returns.std() == 0:
        return 0.0
    return (returns.mean() / returns.std()) * math.sqrt(annualize)


def drift_detection(df: pd.DataFrame) -> pd.DataFrame:
    closed = df[df["is_closed"]]
    if closed.empty:
        return pd.DataFrame()
    rows = []
    for cs, g in closed.groupby("cs"):
        if cs == 0:
            continue
        actual = g["return_pct"].mean()
        expected = H1_V2_EXPECTED.get(int(cs), float("nan"))
        gap = actual - expected if not math.isnan(expected) else float("nan")
        rows.append({
            "cs": int(cs),
            "n": len(g),
            "expected_v2": expected,
            "actual": actual,
            "gap_pp": gap,
            "drift_flag": "DRIFT" if (not math.isnan(gap) and abs(gap) > 5) else "OK",
        })
    return pd.DataFrame(rows).sort_values("cs", ascending=False)


def top_segment_table(df: pd.DataFrame) -> pd.DataFrame:
    closed = df[df["is_closed"]]
    if closed.empty:
        return pd.DataFrame()
    rows = []
    for seg, g in closed.groupby("segment"):
        rows.append({
            "segment": seg,
            "n": len(g),
            "win_rate": (g["return_pct"] > 0).sum() / len(g) * 100,
            "mean_return": g["return_pct"].mean(),
        })
    return pd.DataFrame(rows).sort_values("mean_return", ascending=False)


def fmt_df(df: pd.DataFrame, cols: list) -> str:
    if df.empty:
        return "_无数据_"
    sub = df[cols].copy()
    for c in sub.columns:
        if sub[c].dtype.kind == "f":
            sub[c] = sub[c].map(lambda x: "-" if math.isnan(x) else f"{x:.2f}")
    return sub.to_markdown(index=False)


def build_report(df: pd.DataFrame, start: date, end: date, hs300_ret: float) -> str:
    overall = cumulative_alpha(df, hs300_ret)
    drift = drift_detection(df)
    top_segs = top_segment_table(df)
    closed = df[df["is_closed"]]
    monthly_returns = pd.Series(dtype=float)
    if not closed.empty:
        closed = closed.copy()
        closed["month"] = pd.to_datetime(closed["exit_date"], errors="coerce").dt.strftime("%Y-%m")
        monthly_returns = closed.groupby("month")["return_pct"].mean()
    sharpe = sharpe_ratio(monthly_returns)

    lines = [
        "# AI事件驱动策略 — 季度复盘",
        "",
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        f"窗口: {start.isoformat()} ~ {end.isoformat()}  ",
        f"数据源: `{LOG_FILE}`",
        "",
        "## 1. Dashboard",
        "",
        f"- 总样本: {len(df)} / 已平仓: {len(closed)} / 持仓中: {len(df) - len(closed)}",
        f"- 累计胜率: **{overall['win_rate']:.1f}%**",
        f"- 平均收益: **{overall['mean']:+.2f}%**",
        f"- 同期 hs300: {hs300_ret:+.2f}% → **累计 alpha = {overall['alpha']:+.2f}pp**",
        f"- 月度收益序列 Sharpe (年化×√12): **{sharpe:.2f}**",
        "",
        "## 2. 策略漂移检测 (CS 实测 vs H1 v2 期望)",
        "",
        fmt_df(drift, ["cs", "n", "expected_v2", "actual", "gap_pp", "drift_flag"]),
        "",
        "说明: H1 v2 期望来源 — CS=5 +17.66%, CS=4 +10.08%, CS=3 +6.23% (20d hs300 超额)  ",
        "gap_pp 超过 ±5pp 标记为 DRIFT — 触发重打分候选",
        "",
        "## 3. Top Segments (按平均收益)",
        "",
        fmt_df(top_segs.head(10), ["segment", "n", "win_rate", "mean_return"]),
        "",
        "## 4. 月度收益序列",
        "",
    ]
    if monthly_returns.empty:
        lines.append("_无月度数据_")
    else:
        for m, r in monthly_returns.items():
            lines.append(f"- {m}: {r:+.2f}%")
    lines.append("")
    return "\n".join(lines)


def run():
    df = load_all()
    if df.empty:
        print("[警告] 推荐日志为空")
        return
    start, end = quarter_window()
    mask = df["rec_date"].dt.date >= start
    sub = df[mask].copy()
    if sub.empty:
        print(f"[警告] 最近3个月 ({start} ~ {end}) 无推荐")
        return
    hs300_ret = fetch_hs300_return(start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
    report = build_report(sub, start, end, hs300_ret)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"[OK] 季度复盘已写入: {OUT_FILE}")
    print(f"  样本 {len(sub)} 条, 已平仓 {sub['is_closed'].sum()} 条, hs300 {hs300_ret:+.2f}%")


def quarterly_review():
    run()


if __name__ == "__main__":
    run()
