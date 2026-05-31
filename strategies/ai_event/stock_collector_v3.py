import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
MAP_FILE = ROOT / "data/ai_event/supply_chain_map_v3.json"
OUT_DIR = ROOT / "data/ai_event/stock_prices"
START_DATE = "2023-01-01"
TX_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
SINA_URL = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"


def load_v3_stocks():
    m = json.loads(MAP_FILE.read_text(encoding="utf-8"))
    out = {}
    for lk, lv in m["layers"].items():
        segs = lv.get("segments", {})
        for sk, sv in segs.items():
            for s in sv.get("stocks", []):
                code = str(s["code"]).zfill(6)
                if code not in out:
                    out[code] = s.get("name", "")
    return out


def market_of(code):
    return "sh" if code[0] in ("6", "9") else "sz"


def fetch_tencent(session, code, today):
    market = market_of(code)
    param = f"{market}{code},day,{START_DATE},{today},800,qfq"
    url = f"{TX_URL}?param={param}"
    r = session.get(url, timeout=15)
    r.raise_for_status()
    j = r.json()
    data = j.get("data", {}).get(f"{market}{code}", {})
    day = data.get("day") or data.get("qfqday") or []
    return day


def fetch_sina(session, code):
    market = market_of(code)
    symbol = f"{market}{code}"
    url = f"{SINA_URL}?symbol={symbol}&scale=240&ma=no&datalen=800"
    r = session.get(url, timeout=15)
    r.raise_for_status()
    raw = r.text.strip()
    if not raw or raw == "null":
        return []
    j = json.loads(raw)
    rows = []
    for it in j:
        d = it.get("day", "")
        if d < START_DATE:
            continue
        rows.append([d, it.get("open"), it.get("close"), it.get("high"), it.get("low"), it.get("volume"), ""])
    return rows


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


def collect_one(session, code, today):
    last_err = None
    for attempt in range(3):
        try:
            day = fetch_tencent(session, code, today)
            rows = parse_rows(day)
            if len(rows) >= 50:
                return rows, None, "tencent"
            last_err = f"tencent too few ({len(rows)})"
        except Exception as e:
            last_err = f"tencent:{str(e)[:60]}"
            time.sleep(0.5)
    try:
        rows = fetch_sina(session, code)
        rows = parse_rows(rows)
        if len(rows) >= 50:
            return rows, None, "sina"
        last_err = f"sina too few ({len(rows)}); {last_err}"
    except Exception as e:
        last_err = f"sina:{str(e)[:60]}; {last_err}"
    return None, last_err, None


def main():
    all_stocks = load_v3_stocks()
    existing = {p.stem for p in OUT_DIR.glob("*.csv")}
    new_list = [(c, n) for c, n in all_stocks.items() if c not in existing]
    new_list.sort()

    print(f"v3 unique codes: {len(all_stocks)}")
    print(f"existing csv:    {len(existing)}")
    print(f"to collect:      {len(new_list)}")
    if not new_list:
        print("nothing to do")
        return

    today = datetime.now().strftime("%Y-%m-%d")
    session = requests.Session()
    session.trust_env = False

    ok, fail = [], []
    t0 = time.time()
    total = len(new_list)
    for i, (code, name) in enumerate(new_list, 1):
        rows, err, src = collect_one(session, code, today)
        if rows:
            write_csv(code, rows)
            ok.append((code, name, len(rows), src))
            print(f"[{i}/{total}] {code} {name} OK ({src}, {len(rows)} rows)")
        else:
            fail.append((code, name, err))
            print(f"[{i}/{total}] {code} {name} FAIL ({err})")
        time.sleep(0.25)

    dt = time.time() - t0
    print("\n=== SUMMARY ===")
    print(f"NEW_TO_COLLECT: {total}")
    print(f"OK:   {len(ok)}")
    print(f"FAIL: {len(fail)}")
    print(f"Elapsed: {dt:.1f}s")
    if ok:
        avg = sum(n for _, _, n, _ in ok) / len(ok)
        print(f"Avg rows: {avg:.1f}")
        tx = sum(1 for _, _, _, s in ok if s == "tencent")
        sn = sum(1 for _, _, _, s in ok if s == "sina")
        print(f"Source: tencent={tx} sina={sn}")
    if fail:
        print("\nFailed codes:")
        for code, name, err in fail:
            print(f"  {code} {name}: {err}")
    final_total = len(list(OUT_DIR.glob("*.csv")))
    print(f"\nCumulative stock_prices total: {final_total}")


if __name__ == "__main__":
    for k in list(os.environ.keys()):
        if "proxy" in k.lower():
            os.environ.pop(k, None)
    main()
