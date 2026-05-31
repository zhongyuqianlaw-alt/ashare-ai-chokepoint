"""推荐跟踪日志 — 维护 recommendations_log.csv 的入场/出场状态"""
import os
import csv
from datetime import datetime, timedelta

import pandas as pd
import requests

from config import DATA_DIR, STOP_LOSS, TAKE_PROFIT

LOG_FILE = os.path.join(DATA_DIR, "recommendations_log.csv")

FIELDS = [
    "rec_date", "code", "name", "segment", "entry_price",
    "score", "cs", "event_title",
    "hold_until", "exit_date", "exit_price", "exit_reason", "return_pct",
]

HOLD_TRADING_DAYS = 20
HOLD_CALENDAR_DAYS = 30  # 20交易日 ≈ 28 自然日, 留余量


def _session():
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    return s


def _ensure_log():
    if not os.path.exists(LOG_FILE):
        with open(LOG_FILE, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()


def load_log() -> pd.DataFrame:
    _ensure_log()
    df = pd.read_csv(LOG_FILE, dtype={"code": str})
    if not df.empty:
        df["code"] = df["code"].str.zfill(6)
    return df


def save_log(df: pd.DataFrame):
    df = df.reindex(columns=FIELDS)
    df.to_csv(LOG_FILE, index=False, encoding="utf-8-sig")


def fetch_realtime_price(code: str) -> float:
    """腾讯实时行情 — 返回当前价 (失败返回 0)"""
    code = str(code).zfill(6)
    prefix = "sh" if code.startswith(("6", "9")) else "sz"
    url = f"http://qt.gtimg.cn/q={prefix}{code}"
    try:
        r = _session().get(url, timeout=8)
        r.encoding = "gbk"
        text = r.text
        if "=" not in text or '"";' in text:
            return 0.0
        payload = text.split("=", 1)[1].strip().strip(";").strip('"')
        parts = payload.split("~")
        if len(parts) < 4:
            return 0.0
        return float(parts[3])
    except Exception:
        return 0.0


def _next_business_day_offset(today: datetime, trading_days: int) -> datetime:
    """近似: 20 交易日 ≈ 28 自然日, 用 HOLD_CALENDAR_DAYS 兜底"""
    return today + timedelta(days=HOLD_CALENDAR_DAYS)


def add_recommendations(candidates: list, today: datetime = None) -> int:
    """把今日新候选追加到日志, 返回新增条数; 已在持仓中的(未平仓)不重复加"""
    if not candidates:
        return 0
    today = today or datetime.now()
    df = load_log()
    open_codes = set()
    if not df.empty:
        open_codes = set(df[df["exit_date"].isna() | (df["exit_date"] == "")]["code"].tolist())

    hold_until = _next_business_day_offset(today, HOLD_TRADING_DAYS).strftime("%Y-%m-%d")
    rec_date = today.strftime("%Y-%m-%d")
    new_rows = []
    for c in candidates:
        code = str(c["code"]).zfill(6)
        if code in open_codes:
            continue
        entry = fetch_realtime_price(code)
        if entry <= 0:
            print(f"  跳过 {code} {c.get('name', '')}: 实时报价拉取失败")
            continue
        new_rows.append({
            "rec_date": rec_date,
            "code": code,
            "name": c.get("name", ""),
            "segment": c.get("segment", ""),
            "entry_price": round(entry, 2),
            "score": round(float(c.get("score", 0)), 3),
            "cs": int(c.get("cs", 0)),
            "event_title": c.get("event_title", "")[:40],
            "hold_until": hold_until,
            "exit_date": "",
            "exit_price": "",
            "exit_reason": "",
            "return_pct": "",
        })
        open_codes.add(code)

    if not new_rows:
        return 0

    df_new = pd.DataFrame(new_rows)
    df_all = pd.concat([df, df_new], ignore_index=True) if not df.empty else df_new
    save_log(df_all)
    return len(new_rows)


def _classify_exit(return_pct: float, today: datetime, hold_until: str) -> str:
    if return_pct <= STOP_LOSS * 100:
        return "止损"
    if return_pct >= TAKE_PROFIT * 100:
        return "止盈"
    try:
        h = datetime.strptime(hold_until, "%Y-%m-%d")
    except Exception:
        return ""
    if today.date() >= h.date():
        return "持有期到"
    return ""


def evaluate_open_positions(today: datetime = None) -> dict:
    """评估所有未平仓推荐, 触发条件则更新日志; 返回 holding / sell 两个 list"""
    today = today or datetime.now()
    df = load_log()
    holding, sell = [], []
    if df.empty:
        return {"holding": holding, "sell": sell}

    open_mask = df["exit_date"].isna() | (df["exit_date"] == "")
    for idx in df[open_mask].index:
        row = df.loc[idx]
        code = str(row["code"]).zfill(6)
        entry = float(row["entry_price"])
        current = fetch_realtime_price(code)
        if current <= 0:
            holding.append({
                "code": code, "name": row["name"], "segment": row["segment"],
                "rec_date": row["rec_date"], "entry_price": entry,
                "current_price": 0.0, "return_pct": 0.0,
                "hold_until": row["hold_until"], "note": "报价拉取失败",
            })
            continue

        ret = (current / entry - 1) * 100
        reason = _classify_exit(ret, today, str(row["hold_until"]))
        days_held = (today - datetime.strptime(str(row["rec_date"]), "%Y-%m-%d")).days

        if reason:
            df.at[idx, "exit_date"] = today.strftime("%Y-%m-%d")
            df.at[idx, "exit_price"] = round(current, 2)
            df.at[idx, "exit_reason"] = reason
            df.at[idx, "return_pct"] = round(ret, 2)
            sell.append({
                "code": code, "name": row["name"], "segment": row["segment"],
                "rec_date": row["rec_date"], "entry_price": entry,
                "exit_price": round(current, 2), "return_pct": round(ret, 2),
                "exit_reason": reason, "days_held": days_held,
            })
        else:
            holding.append({
                "code": code, "name": row["name"], "segment": row["segment"],
                "rec_date": row["rec_date"], "entry_price": entry,
                "current_price": round(current, 2), "return_pct": round(ret, 2),
                "hold_until": row["hold_until"], "days_held": days_held,
                "note": "",
            })

    save_log(df)
    return {"holding": holding, "sell": sell}


if __name__ == "__main__":
    _ensure_log()
    print(f"日志文件: {LOG_FILE}")
    df = load_log()
    print(f"现有记录: {len(df)} 条")
    print(f"未平仓: {len(df[df['exit_date'].isna() | (df['exit_date'] == '')]) if not df.empty else 0}")
