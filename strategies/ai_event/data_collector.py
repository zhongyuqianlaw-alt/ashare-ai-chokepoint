"""数据采集 - AI概念板块行情 + 成分股 + 基准指数"""
import os
import time
import pandas as pd
import numpy as np
from tqdm import tqdm
from config import (
    ALL_BOARDS, BOARD_HISTORY_DIR, DATA_DIR,
    COLLECT_START_DATE, COLLECT_END_DATE, CLEAN_DATA_FILE, EVENTS_FILE,
    BOARD_MAPPING, MOMENTUM_DAYS, VOLUME_MA_DAYS,
)

# 清除代理
for k in list(os.environ.keys()):
    if "proxy" in k.lower():
        os.environ.pop(k, None)

import akshare as ak


def collect_board_history():
    """采集所有AI概念板块的日K线历史"""
    print("=" * 60)
    print("Step 1: 采集AI概念板块历史行情")
    print("=" * 60)

    for board_name in tqdm(ALL_BOARDS, desc="采集板块"):
        cache_file = os.path.join(BOARD_HISTORY_DIR, f"{board_name}.csv")
        try:
            df = ak.stock_board_concept_hist_em(
                symbol=board_name, period="daily",
                start_date=COLLECT_START_DATE, end_date=COLLECT_END_DATE,
                adjust=""
            )
            if df is not None and not df.empty:
                df.to_csv(cache_file, index=False, encoding="utf-8-sig")
                tqdm.write(f"  {board_name}: {len(df)}条 ({df['日期'].iloc[0]}~{df['日期'].iloc[-1]})")
            else:
                tqdm.write(f"  {board_name}: 无数据")
        except Exception as e:
            tqdm.write(f"  {board_name}: 错误 {e}")
        time.sleep(0.5)

    # 沪深300作为基准
    print("\n采集沪深300基准...")
    try:
        hs300 = ak.stock_zh_index_daily_em(symbol="sh000300")
        if hs300 is not None and not hs300.empty:
            hs300.to_csv(os.path.join(BOARD_HISTORY_DIR, "hs300.csv"),
                         index=False, encoding="utf-8-sig")
            print(f"  沪深300: {len(hs300)}条")
    except Exception as e:
        print(f"  沪深300错误: {e}")


def collect_board_constituents():
    """采集板块成分股"""
    print("\n" + "=" * 60)
    print("Step 2: 采集板块成分股列表")
    print("=" * 60)

    all_cons = {}
    for board_name in tqdm(ALL_BOARDS, desc="采集成分股"):
        try:
            df = ak.stock_board_concept_cons_em(symbol=board_name)
            if df is not None and not df.empty:
                codes = df["代码"].tolist()
                names = df["名称"].tolist()
                all_cons[board_name] = list(zip(codes, names))
                tqdm.write(f"  {board_name}: {len(codes)}只")
            else:
                tqdm.write(f"  {board_name}: 无数据")
        except Exception as e:
            tqdm.write(f"  {board_name}: 错误 {e}")
        time.sleep(1)

    # 保存
    import json
    cons_file = os.path.join(DATA_DIR, "board_constituents.json")
    # 转为可序列化格式
    serializable = {k: [{"code": c, "name": n} for c, n in v] for k, v in all_cons.items()}
    with open(cons_file, "w", encoding="utf-8") as f:
        json.dump(serializable, f, ensure_ascii=False, indent=2)
    print(f"\n成分股保存至 {cons_file}")

    # 统计交叉个股（属于多个板块的）
    stock_board_count = {}
    for board_name, stocks in all_cons.items():
        for code, name in stocks:
            if code not in stock_board_count:
                stock_board_count[code] = {"name": name, "boards": []}
            stock_board_count[code]["boards"].append(board_name)

    multi_board = {k: v for k, v in stock_board_count.items() if len(v["boards"]) >= 3}
    print(f"属于≥3个AI板块的个股: {len(multi_board)}只")
    for code, info in sorted(multi_board.items(), key=lambda x: -len(x[1]["boards"]))[:10]:
        print(f"  {code} {info['name']:8s} → {', '.join(info['boards'][:5])}")

    return all_cons


def build_clean_dataset():
    """构建回测用清洁数据集：事件 + 板块行情 + 超额收益"""
    print("\n" + "=" * 60)
    print("Step 3: 构建清洁数据集")
    print("=" * 60)

    # 加载事件时间线
    if not os.path.exists(EVENTS_FILE):
        print("事件时间线不存在，请先运行 event_parser.py")
        return None
    events = pd.read_csv(EVENTS_FILE, parse_dates=["date"])
    print(f"事件: {len(events)}条")

    # 加载沪深300基准
    hs300_file = os.path.join(BOARD_HISTORY_DIR, "hs300.csv")
    if os.path.exists(hs300_file):
        hs300 = pd.read_csv(hs300_file, parse_dates=["date"])
        hs300 = hs300.rename(columns={"close": "hs300_close"}).set_index("date")
    else:
        hs300 = None
        print("警告: 沪深300数据不存在")

    # 为每个事件计算板块反应
    results = []
    for _, event in tqdm(events.iterrows(), total=len(events), desc="计算板块反应"):
        event_date = event["date"]
        boards = str(event["mapped_boards"]).split("|")

        for board_name in boards:
            board_file = os.path.join(BOARD_HISTORY_DIR, f"{board_name}.csv")
            if not os.path.exists(board_file):
                continue

            board_df = pd.read_csv(board_file)
            board_df["日期"] = pd.to_datetime(board_df["日期"])
            board_df = board_df.sort_values("日期").set_index("日期")

            # 找到事件日或之后最近的交易日
            future_dates = board_df.index[board_df.index >= event_date]
            if len(future_dates) < 2:
                continue
            t0 = future_dates[0]
            t0_idx = board_df.index.get_loc(t0)

            # 事件前数据
            pre_data = board_df.iloc[max(0, t0_idx - VOLUME_MA_DAYS):t0_idx]
            vol_ma20 = pre_data["成交量"].mean() if len(pre_data) >= 5 else 0

            # 事件后涨跌幅（5/10/20日）
            row_data = {
                "event_date": event_date,
                "trade_date": t0,
                "event_title": event["title"],
                "category": event["category"],
                "importance": event["importance"],
                "board": board_name,
                "close_t0": board_df.loc[t0, "收盘"],
                "volume_t0": board_df.loc[t0, "成交量"],
                "volume_ma20": vol_ma20,
                "volume_ratio": board_df.loc[t0, "成交量"] / vol_ma20 if vol_ma20 > 0 else 0,
            }

            for hold in [5, 10, 20]:
                if t0_idx + hold < len(board_df):
                    t_end = board_df.iloc[t0_idx + hold]
                    pct = (t_end["收盘"] / board_df.loc[t0, "收盘"] - 1) * 100
                    row_data[f"pct_{hold}d"] = pct

                    # 沪深300同期涨跌幅
                    if hs300 is not None and t0 in hs300.index:
                        hs300_dates = hs300.index[hs300.index >= t0]
                        if len(hs300_dates) > hold:
                            hs300_pct = (hs300.loc[hs300_dates[hold], "hs300_close"] /
                                         hs300.loc[t0, "hs300_close"] - 1) * 100
                            row_data[f"excess_{hold}d"] = pct - hs300_pct
                else:
                    row_data[f"pct_{hold}d"] = np.nan

            results.append(row_data)

    if not results:
        print("无有效数据")
        return None

    clean_df = pd.DataFrame(results)
    clean_df.to_csv(CLEAN_DATA_FILE, index=False, encoding="utf-8-sig")
    print(f"\n清洁数据集: {len(clean_df)}条, 保存至 {CLEAN_DATA_FILE}")
    print(f"  事件数: {clean_df['event_title'].nunique()}")
    print(f"  板块数: {clean_df['board'].nunique()}")
    print(f"  有5日数据: {clean_df['pct_5d'].notna().sum()}")
    print(f"  有10日数据: {clean_df['pct_10d'].notna().sum()}")
    print(f"  有20日数据: {clean_df['pct_20d'].notna().sum()}")

    return clean_df


def run_all():
    """运行全部采集"""
    collect_board_history()
    collect_board_constituents()
    # 先构建事件时间线
    from event_parser import build_event_timeline
    build_event_timeline()
    # 再构建清洁数据集
    build_clean_dataset()


if __name__ == "__main__":
    run_all()
