import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
MAP_FILE = ROOT / "data/ai_event/supply_chain_map.json"
OUT_DIR = ROOT / "data/ai_event/stock_prices"
START_DATE = "2023-01-01"
TX_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"


def load_stocks():
    m = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    out = []
    seen = set()
    for seg in m["segments"]:
        for s in seg.get("stocks", []):
            code = str(s["code"]).zfill(6)
            if code in seen:
                continue
            seen.add(code)
            out.append((code, s.get("name", "")))
    return out


def market_of(code):
    head = code[0]
    if head in ("6", "9"):
        return "sh"
    return "sz"


def fetch_kline(session, code, today):
    market = market_of(code)
    param = f"{market}{code},day,{START_DATE},{today},800,qfq"
    url = f"{TX_URL}?param={param}"
    r = session.get(url, timeout=15)
    r.raise_for_status()
    j = r.json()
    data = j.get("data", {}).get(f"{market}{code}", {})
    day = data.get("day") or data.get("qfqday") or []
    return day


def parse_rows(day):
    rows = []
    for row in day:
        if len(row) < 6:
            continue
        date, o, c, h, l, vol = row[0], row[1], row[2], row[3], row[4], row[5]
        amount = row[6] if len(row) > 6 and not isinstance(row[6], dict) else ""
        rows.append((date, o, c, h, l, vol, amount))
    return rows


def write_csv(code, rows):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    fp = OUT_DIR / f"{code}.csv"
    with open(fp, "w", encoding="utf-8-sig") as f:
        f.write("date,open,close,high,low,volume,amount\n")
        for r in rows:
            f.write(",".join(str(x) for x in r) + "\n")
    return fp


def main():
    stocks = load_stocks()
    today = datetime.now().strftime("%Y-%m-%d")
    session = requests.Session()
    session.trust_env = False

    ok, fail = [], []
    t0 = time.time()
    total = len(stocks)
    for i, (code, name) in enumerate(stocks, 1):
        last_err = None
        success = False
        for attempt in range(3):
            try:
                day = fetch_kline(session, code, today)
                rows = parse_rows(day)
                if len(rows) < 50:
                    last_err = f"too few rows ({len(rows)})"
                else:
                    write_csv(code, rows)
                    ok.append((code, name, len(rows)))
                    success = True
                    break
            except Exception as e:
                last_err = str(e)[:80]
                time.sleep(0.5)
        status = "OK" if success else f"FAIL({last_err})"
        if not success:
            fail.append((code, name, last_err))
        print(f"[{i}/{total}] {code} {name} {status}")
        time.sleep(0.3)

    dt = time.time() - t0
    print("\n=== SUMMARY ===")
    print(f"OK: {len(ok)}  FAIL: {len(fail)}  Elapsed: {dt:.1f}s")
    if ok:
        avg = sum(n for _, _, n in ok) / len(ok)
        print(f"Avg rows: {avg:.1f}")
    if fail:
        print("Failed codes:")
        for code, name, err in fail:
            print(f"  {code} {name}: {err}")


if __name__ == "__main__":
    for k in list(os.environ.keys()):
        if "proxy" in k.lower():
            os.environ.pop(k, None)
    main()
