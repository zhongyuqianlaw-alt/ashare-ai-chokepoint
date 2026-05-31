"""板块行情多源适配器 - 成分股聚合, 腾讯 > 新浪 > akshare(东财)

东财 ak.stock_board_concept_name_em() 实盘断流, 改用 board_constituents.json
成分股 + 腾讯实时报价等权聚合出板块涨跌幅; 量比用 board_history 板块指数量(更准)。
"""
import os
import json
import pandas as pd

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "ai_event",
)
CONSTITUENTS_FILE = os.path.join(DATA_DIR, "board_constituents.json")
BOARD_HISTORY_DIR = os.path.join(DATA_DIR, "board_history")

MAX_CONSTITUENTS = 50
BATCH_SIZE = 50
VOLUME_MA_DAYS = 20


def _session():
    import requests
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
    return s


def _prefix(code):
    code = str(code).zfill(6)
    if code[0] in ("0", "2", "3"):
        return "sz" + code
    if code[:3] in ("920",) or code[0] in ("4", "8"):
        return "bj" + code
    return "sh" + code


def _load_constituents():
    if not os.path.exists(CONSTITUENTS_FILE):
        return {}
    with open(CONSTITUENTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def _parse_tencent(text):
    """解析腾讯批量报价 -> {code: {change_pct, price, volume_lots, amount_wan}}"""
    out = {}
    for line in text.strip().split("\n"):
        if "=" not in line:
            continue
        val = line.split("=", 1)[1].strip().strip('";')
        f = val.split("~")
        if len(f) < 38:
            continue
        code = f[2]
        try:
            out[code] = {
                "change_pct": float(f[32]) if f[32] else 0.0,
                "price": float(f[3]) if f[3] else 0.0,
                "volume_lots": float(f[6]) if f[6] else 0.0,
                "amount_wan": float(f[37]) if f[37] else 0.0,
            }
        except (ValueError, IndexError):
            continue
    return out


def _parse_sina(text):
    """解析新浪批量报价 var hq_str_sh600519="名,开,昨收,现价,...,成交量(股),成交额(元),...";"""
    out = {}
    for line in text.strip().split("\n"):
        if '="' not in line:
            continue
        head, val = line.split('="', 1)
        code = head.split("_")[-1][2:]
        f = val.strip().strip('";').split(",")
        if len(f) < 10:
            continue
        try:
            price = float(f[3])
            prev = float(f[2])
            out[code] = {
                "change_pct": (price / prev - 1) * 100 if prev > 0 else 0.0,
                "price": price,
                "volume_lots": float(f[8]) / 100 if f[8] else 0.0,
                "amount_wan": float(f[9]) / 1e4 if f[9] else 0.0,
            }
        except (ValueError, IndexError):
            continue
    return out


def _fetch_quotes(codes, source="tencent"):
    """批量拉成分股实时报价, 返回 {6位code: quote}"""
    sess = _session()
    quotes = {}
    for i in range(0, len(codes), BATCH_SIZE):
        batch = codes[i:i + BATCH_SIZE]
        syms = ",".join(_prefix(c) for c in batch)
        if source == "tencent":
            url = "https://qt.gtimg.cn/q=" + syms
        else:
            url = "https://hq.sinajs.cn/list=" + syms
        try:
            sess.headers["Referer"] = "https://finance.sina.com.cn"
            r = sess.get(url, timeout=8)
            r.encoding = "gbk"
            part = _parse_tencent(r.text) if source == "tencent" else _parse_sina(r.text)
            quotes.update(part)
        except Exception:
            continue
    return quotes


def _board_volume_ratio(board_name):
    """板块今日量比 = board_history 指数最新量 / 近20日均量"""
    cache = os.path.join(BOARD_HISTORY_DIR, f"{board_name}.csv")
    if not os.path.exists(cache):
        return 0.0, 0.0
    hist = pd.read_csv(cache)
    if len(hist) < VOLUME_MA_DAYS or "成交量" not in hist.columns:
        return 0.0, 0.0
    vol_ma = hist.tail(VOLUME_MA_DAYS)["成交量"].mean()
    vr = hist["成交量"].iloc[-1] / vol_ma if vol_ma > 0 else 0.0
    mom = 0.0
    if "收盘" in hist.columns and len(hist) >= 5:
        recent = hist.tail(5)
        mom = (recent["收盘"].iloc[-1] / recent["收盘"].iloc[0] - 1) * 100
    return vr, mom


def _aggregate(board_name, members, source):
    codes = [m["code"] for m in members[:MAX_CONSTITUENTS]]
    quotes = _fetch_quotes(codes, source=source)
    hit = [quotes[c] for c in (str(x).zfill(6) for x in codes) if c in quotes]
    if not hit:
        return None
    change_pct = sum(q["change_pct"] for q in hit) / len(hit)
    amount = sum(q["amount_wan"] for q in hit) * 1e4
    vol_ratio, momentum = _board_volume_ratio(board_name)
    return {
        "change_pct": round(change_pct, 3),
        "volume_ratio": round(vol_ratio, 3),
        "momentum_5d": round(momentum, 3),
        "amount": amount,
        "n_constituents": len(hit),
        "source": source,
    }


def get_board_realtime(board_names):
    """聚合板块实时行情 -> {board: {change_pct, volume_ratio, momentum_5d, amount, ...}}

    成分股等权涨跌幅; 量比/动量取 board_history 板块指数。腾讯->新浪 fallback。
    """
    cons = _load_constituents()
    result = {}
    for board in board_names:
        members = cons.get(board)
        if not members:
            continue
        agg = _aggregate(board, members, "tencent")
        if agg is None or agg["n_constituents"] == 0:
            agg = _aggregate(board, members, "sina")
        if agg is not None and agg["n_constituents"] > 0:
            result[board] = agg
    return result


def get_board_realtime_with_fallback(board_names):
    """腾讯/新浪聚合; 全失败再退东财 ak.stock_board_concept_name_em()"""
    result = get_board_realtime(board_names)
    if result:
        return result
    try:
        import akshare as ak
        df = ak.stock_board_concept_name_em()
        for board in board_names:
            m = df[df["板块名称"] == board]
            if m.empty:
                continue
            vr, mom = _board_volume_ratio(board)
            result[board] = {
                "change_pct": float(m.iloc[0].get("涨跌幅", 0) or 0),
                "volume_ratio": vr,
                "momentum_5d": mom,
                "amount": float(m.iloc[0].get("总成交额", 0) or 0),
                "n_constituents": 0,
                "source": "akshare_em",
            }
    except Exception as e:
        print(f"东财 fallback 也失败: {e}")
    return result


if __name__ == "__main__":
    import sys
    from config import ALL_BOARDS
    quotes = get_board_realtime(ALL_BOARDS)
    print(f"\n拉到 {len(quotes)}/{len(ALL_BOARDS)} 个板块实时行情:\n")
    print(f"{'板块':16s} {'涨跌幅':>8s} {'量比':>7s} {'5日动量':>8s} {'成分股':>5s} {'源':>8s}")
    print("-" * 60)
    for b in ALL_BOARDS:
        q = quotes.get(b)
        if not q:
            print(f"{b:16s} {'--- 未拉到 ---':>30s}")
            continue
        print(f"{b:16s} {q['change_pct']:+7.2f}% {q['volume_ratio']:6.2f}x "
              f"{q['momentum_5d']:+7.2f}% {q['n_constituents']:5d} {q['source']:>8s}")
