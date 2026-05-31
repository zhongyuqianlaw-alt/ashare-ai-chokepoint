"""月度推荐复盘生成器 — 加载 recommendations_log.csv 输出 markdown 报表"""
import os
import sys
from datetime import datetime, date
from calendar import monthrange

import pandas as pd
import requests

from config import DATA_DIR

LOG_FILE = os.path.join(DATA_DIR, "recommendations_log.csv")
REPORT_DIR = os.path.join(DATA_DIR, "monthly_reports")
os.makedirs(REPORT_DIR, exist_ok=True)

SEGMENT_TO_LAYER = {
    "CPO": "L3-Infra",
    "硅光": "L3-Infra",
    "液冷": "L3-Infra",
    "PCB": "L3-Infra",
    "CCL": "L3-Infra",
    "铜箔": "L3-Infra",
    "载板": "L3-Infra",
    "电源": "L1-Energy",
    "HVDC": "L1-Energy",
    "HBM": "L2-Chips",
    "封装": "L2-Chips",
    "晶圆": "L2-Chips",
    "光刻": "L2-Chips",
    "算力": "L2-Chips",
    "昇腾": "L2-Chips",
    "机器人": "L5-Apps",
    "执行器": "L5-Apps",
    "边缘AI": "L5-Apps",
    "AI硬件": "L5-Apps",
    "眼镜": "L5-Apps",
    "智驾": "L5-Apps",
}


def infer_layer(segment: str) -> str:
    if not isinstance(segment, str):
        return "Unknown"
    for k, v in SEGMENT_TO_LAYER.items():
        if k in segment:
            return v
    return "Other"


def _session():
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": "Mozilla/5.0"})
    return s


def fetch_hs300_return(start: str, end: str) -> float:
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    params = {"param": f"sh000300,day,{start},{end},640,qfq"}
    try:
        r = _session().get(url, params=params, timeout=10)
        j = r.json()
        data = j["data"]["sh000300"]
        klines = data.get("qfqday") or data.get("day")
        if not klines or len(klines) < 2:
            return 0.0
        first = float(klines[0][1])
        last = float(klines[-1][2])
        return (last / first - 1) * 100
    except Exception:
        return 0.0


def parse_month(arg: str = None) -> tuple:
    if arg:
        y, m = arg.split("-")
        y, m = int(y), int(m)
    else:
        today = date.today()
        if today.month == 1:
            y, m = today.year - 1, 12
        else:
            y, m = today.year, today.month - 1
    start = date(y, m, 1)
    end = date(y, m, monthrange(y, m)[1])
    return f"{y:04d}-{m:02d}", start, end


def load_month(month_str: str) -> pd.DataFrame:
    if not os.path.exists(LOG_FILE):
        return pd.DataFrame()
    df = pd.read_csv(LOG_FILE, dtype={"code": str})
    if df.empty:
        return df
    df["code"] = df["code"].str.zfill(6)
    df["rec_date"] = pd.to_datetime(df["rec_date"], errors="coerce")
    mask = df["rec_date"].dt.strftime("%Y-%m") == month_str
    sub = df[mask].copy()
    sub["return_pct"] = pd.to_numeric(sub["return_pct"], errors="coerce")
    sub["cs"] = pd.to_numeric(sub["cs"], errors="coerce").fillna(0).astype(int)
    sub["layer"] = sub["segment"].apply(infer_layer)
    sub["is_closed"] = sub["exit_date"].notna() & (sub["exit_date"].astype(str) != "")
    return sub


def overall_stats(df: pd.DataFrame) -> dict:
    total = len(df)
    closed = df[df["is_closed"]]
    holding = total - len(closed)
    if len(closed) == 0:
        return {"total": total, "closed": 0, "holding": holding,
                "win_rate": 0.0, "mean": 0.0, "median": 0.0,
                "max_gain": 0.0, "max_loss": 0.0}
    wins = (closed["return_pct"] > 0).sum()
    return {
        "total": total,
        "closed": len(closed),
        "holding": holding,
        "win_rate": wins / len(closed) * 100,
        "mean": closed["return_pct"].mean(),
        "median": closed["return_pct"].median(),
        "max_gain": closed["return_pct"].max(),
        "max_loss": closed["return_pct"].min(),
    }


def group_stats(df: pd.DataFrame, col: str, hs300_ret: float) -> pd.DataFrame:
    closed = df[df["is_closed"]]
    if closed.empty:
        return pd.DataFrame()
    rows = []
    for key, g in closed.groupby(col):
        n = len(g)
        win = (g["return_pct"] > 0).sum()
        mean_ret = g["return_pct"].mean()
        rows.append({
            col: key, "n_closed": n,
            "win_rate": win / n * 100,
            "mean_return": mean_ret,
            "alpha_vs_hs300": mean_ret - hs300_ret,
        })
    return pd.DataFrame(rows).sort_values("mean_return", ascending=False)


def exit_reason_dist(df: pd.DataFrame) -> pd.DataFrame:
    closed = df[df["is_closed"]]
    if closed.empty:
        return pd.DataFrame()
    rows = []
    for r, g in closed.groupby("exit_reason"):
        rows.append({
            "exit_reason": r,
            "count": len(g),
            "pct": len(g) / len(closed) * 100,
            "mean_return": g["return_pct"].mean(),
        })
    return pd.DataFrame(rows).sort_values("count", ascending=False)


def optimization_advice(seg_stats: pd.DataFrame, cs_stats: pd.DataFrame) -> list:
    advice = []
    if not seg_stats.empty:
        bad_segs = seg_stats[(seg_stats["win_rate"] < 50) & (seg_stats["n_closed"] >= 3)]
        for _, r in bad_segs.iterrows():
            advice.append(
                f"- segment **{r['segment']}** 胜率 {r['win_rate']:.1f}% (n={int(r['n_closed'])}) → 建议下调该 segment 内 CS 或剔除触发"
            )
    if not cs_stats.empty:
        expected = {5: 17.66, 4: 10.08, 3: 6.23}
        for _, r in cs_stats.iterrows():
            cs = int(r["cs"])
            if cs in expected and r["n_closed"] >= 3:
                gap = r["mean_return"] - expected[cs]
                if gap < -5:
                    advice.append(
                        f"- CS={cs} 实测均值 {r['mean_return']:.2f}% vs H1 v2 期望 {expected[cs]}% (gap {gap:+.2f}pp) → 重打分候选"
                    )
    if not advice:
        advice.append("- 当月样本不足或表现符合预期, 无即时调整建议")
    return advice


def fmt_df(df: pd.DataFrame, cols: list) -> str:
    if df.empty:
        return "_无数据_"
    sub = df[cols].copy()
    for c in sub.columns:
        if sub[c].dtype.kind == "f":
            sub[c] = sub[c].map(lambda x: f"{x:.2f}")
    return sub.to_markdown(index=False)


def build_report(month_str: str, df: pd.DataFrame, hs300_ret: float) -> str:
    stats = overall_stats(df)
    seg_stats = group_stats(df, "segment", hs300_ret)
    layer_stats = group_stats(df, "layer", hs300_ret)
    cs_stats = group_stats(df, "cs", hs300_ret)
    reason_dist = exit_reason_dist(df)
    advice = optimization_advice(seg_stats, cs_stats)
    alpha = stats["mean"] - hs300_ret if stats["closed"] else 0.0

    lines = [
        f"# AI事件驱动策略 — {month_str} 月度复盘",
        "",
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}  ",
        f"数据源: `{LOG_FILE}`",
        "",
        "## 1. 总览",
        "",
        f"- 总推荐数: **{stats['total']}**",
        f"- 已平仓: **{stats['closed']}**",
        f"- 持仓中: **{stats['holding']}**",
        f"- 胜率: **{stats['win_rate']:.1f}%**",
        f"- 平均收益: **{stats['mean']:+.2f}%** / 中位数: {stats['median']:+.2f}%",
        f"- 最大盈: {stats['max_gain']:+.2f}% / 最大亏: {stats['max_loss']:+.2f}%",
        f"- 同期 hs300: {hs300_ret:+.2f}% → **alpha = {alpha:+.2f}pp**",
        "",
        "## 2. 按 Segment 拆分",
        "",
        fmt_df(seg_stats, ["segment", "n_closed", "win_rate", "mean_return", "alpha_vs_hs300"]),
        "",
        "## 3. 按 Layer 拆分 (Jensen 5-Layer)",
        "",
        fmt_df(layer_stats, ["layer", "n_closed", "win_rate", "mean_return", "alpha_vs_hs300"]),
        "",
        "## 4. 按 Chokepoint Score 拆分",
        "",
        fmt_df(cs_stats, ["cs", "n_closed", "win_rate", "mean_return", "alpha_vs_hs300"]),
        "",
        "## 5. 平仓原因分布",
        "",
        fmt_df(reason_dist, ["exit_reason", "count", "pct", "mean_return"]),
        "",
        "## 6. 优化建议",
        "",
        *advice,
        "",
    ]
    return "\n".join(lines)


def run(month_arg: str = None):
    month_str, start, end = parse_month(month_arg)
    df = load_month(month_str)
    if df.empty:
        print(f"[警告] {month_str} 无推荐记录")
        return
    hs300_ret = fetch_hs300_return(start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"))
    report = build_report(month_str, df, hs300_ret)
    out = os.path.join(REPORT_DIR, f"{month_str}.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"[OK] 月报已写入: {out}")
    print(f"  样本 {len(df)} 条, 已平仓 {df['is_closed'].sum()} 条, hs300 {hs300_ret:+.2f}%")


def generate_monthly_report(month_arg: str = None):
    run(month_arg)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    run(arg)
