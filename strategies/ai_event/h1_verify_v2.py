import csv
import json
import math
import os
from collections import defaultdict

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
EVENTS_PATH = f'{ROOT}/events.csv'
MAP_PATH = f'{ROOT}/supply_chain_map.json'
STOCK_DIR = f'{ROOT}/stock_prices'
BOARD_DIR = f'{ROOT}/board_history'
HS300_PATH = f'{BOARD_DIR}/hs300.csv'
OUT_DETAIL = f'{ROOT}/h1_v2_results.csv'
OUT_SUMMARY = f'{ROOT}/h1_v2_summary.txt'
OLD_DETAIL = f'{ROOT}/h1_results.csv'

HOLD = [5, 10, 20]


def segment_key(name):
    n = name
    if 'CPO' in n or '硅光' in n:
        return 'CPO/硅光光通信'
    if 'HBM' in n:
        return 'HBM'
    if '液冷' in n:
        return '液冷'
    if '算力' in n or '昇腾' in n:
        return '算力/华为昇腾'
    if 'PCB' in n or 'CCL' in n:
        return 'PCB/CCL'
    if '电源' in n:
        return '电源'
    if '机器人' in n:
        return '机器人'
    if '边缘' in n:
        return '边缘AI'
    return n


def load_events():
    rows = list(csv.DictReader(open(EVENTS_PATH, encoding='utf-8-sig')))
    return [r for r in rows if r['importance'] == '5']


def load_map():
    d = json.load(open(MAP_PATH))
    out = []
    for seg in d['segments']:
        key = segment_key(seg['segment'])
        for s in seg['stocks']:
            out.append({
                'code': str(s['code']).zfill(6),
                'name': s['name'],
                'segment': key,
                'cs': int(s['chokepoint_score']),
            })
    return out


def load_series(path, date_col, close_col):
    rows = list(csv.DictReader(open(path, encoding='utf-8-sig')))
    out = {}
    for r in rows:
        d = r[date_col][:10]
        try:
            out[d] = float(r[close_col])
        except (ValueError, KeyError, TypeError):
            pass
    return out


def load_stock(code):
    p = f'{STOCK_DIR}/{code}.csv'
    if not os.path.exists(p):
        return None
    return load_series(p, 'date', 'close')


def load_hs300():
    return load_series(HS300_PATH, 'date', 'close')


def fwd_return_with_dates(prices, trading_dates, start_date, n):
    if start_date in trading_dates:
        i = trading_dates.index(start_date)
    else:
        i = next((k for k, d in enumerate(trading_dates) if d >= start_date), None)
        if i is None:
            return None, None, None
    if i + n >= len(trading_dates):
        return None, None, None
    d0 = trading_dates[i]
    d1 = trading_dates[i + n]
    p0 = prices.get(d0)
    p1 = prices.get(d1)
    if p0 is None or p1 is None or p0 <= 0:
        return None, None, None
    return p1 / p0 - 1, d0, d1


def fwd_return_on_dates(prices, d0, d1):
    p0 = prices.get(d0)
    p1 = prices.get(d1)
    if p0 is None or p1 is None or p0 <= 0:
        return None
    return p1 / p0 - 1


def t_test(x):
    n = len(x)
    if n < 2:
        return 0.0, 0.0, 1.0
    mean = sum(x) / n
    var = sum((i - mean) ** 2 for i in x) / (n - 1)
    se = math.sqrt(var / n) if var > 0 else 0
    t = mean / se if se else 0
    p = 2 * (1 - 0.5 * (1 + math.erf(abs(t) / math.sqrt(2)))) if se else 1.0
    return mean, t, p


def load_old_excess():
    if not os.path.exists(OLD_DETAIL):
        return {}
    rows = list(csv.DictReader(open(OLD_DETAIL, encoding='utf-8-sig')))
    board_mean = defaultdict(list)
    for r in rows:
        if r['cs'] == '-1':
            board_mean[(r['event_date'], int(r['hold']))].append(float(r['stock_ret']))
    out = defaultdict(list)
    for r in rows:
        if r['cs'] == '-1':
            continue
        cs = int(r['cs'])
        h = int(r['hold'])
        key = (r['event_date'], h)
        if key not in board_mean:
            continue
        bm = sum(board_mean[key]) / len(board_mean[key])
        out[(cs, h)].append(float(r['stock_ret']) - bm)
    return out


def main():
    events = load_events()
    stocks = load_map()
    hs300 = load_hs300()
    trading_dates = sorted(hs300.keys())
    print(f'events imp=5: {len(events)}, stocks: {len(stocks)}, hs300 trading days: {len(trading_dates)}')

    stock_cache = {s['code']: load_stock(s['code']) for s in stocks}

    detail_rows = []
    for ev in events:
        d = ev['date']
        cat = ev['category']
        boards = ev['mapped_boards']
        for s in stocks:
            prices = stock_cache.get(s['code'])
            if not prices:
                continue
            for h in HOLD:
                r_idx, d0, d1 = fwd_return_with_dates(hs300, trading_dates, d, h)
                if r_idx is None:
                    continue
                r_stock = fwd_return_on_dates(prices, d0, d1)
                if r_stock is None:
                    continue
                excess = r_stock - r_idx
                detail_rows.append({
                    'event_date': d,
                    'category': cat,
                    'mapped_boards': boards,
                    'segment': s['segment'],
                    'code': s['code'],
                    'name': s['name'],
                    'cs': s['cs'],
                    'hold': h,
                    'd0': d0,
                    'd1': d1,
                    'stock_ret': r_stock,
                    'hs300_ret': r_idx,
                    'hs300_excess': excess,
                })

    with open(OUT_DETAIL, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['event_date', 'category', 'mapped_boards',
                                           'segment', 'code', 'name', 'cs', 'hold',
                                           'd0', 'd1', 'stock_ret', 'hs300_ret', 'hs300_excess'])
        w.writeheader()
        w.writerows(detail_rows)

    by_cs_hold_abs = defaultdict(list)
    by_cs_hold_excess = defaultdict(list)
    by_seg_cs_hold_excess = defaultdict(list)
    by_seg_cs_hold_abs = defaultdict(list)
    for r in detail_rows:
        cs = r['cs']
        h = r['hold']
        by_cs_hold_abs[(cs, h)].append(r['stock_ret'])
        by_cs_hold_excess[(cs, h)].append(r['hs300_excess'])
        by_seg_cs_hold_excess[(r['segment'], cs, h)].append(r['hs300_excess'])
        by_seg_cs_hold_abs[(r['segment'], cs, h)].append(r['stock_ret'])

    old_excess = load_old_excess()

    lines = []
    lines.append('=' * 88)
    lines.append('H1 v2 验证: CS>=3 卡位股 vs hs300 基准 (去 self-inclusion 偏差)')
    lines.append('=' * 88)
    lines.append(f'importance=5 事件数: {len(events)}')
    cs5n = sum(1 for s in stocks if s['cs'] == 5)
    cs4n = sum(1 for s in stocks if s['cs'] == 4)
    cs3n = sum(1 for s in stocks if s['cs'] == 3)
    lines.append(f'卡位股: {len(stocks)} (CS=5:{cs5n} CS=4:{cs4n} CS=3:{cs3n})')
    lines.append(f'明细行数: {len(detail_rows)}')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Part A: 绝对收益 (各 CS 层级, 跨所有 imp=5 事件)')
    lines.append('-' * 88)
    lines.append(f'{"CS":<5}{"hold":<8}{"n":<8}{"mean%":<10}{"win%":<10}{"t":<10}{"p":<10}')
    for cs in [5, 4, 3]:
        for h in HOLD:
            x = by_cs_hold_abs.get((cs, h), [])
            if not x:
                continue
            mean, t, p = t_test(x)
            wr = sum(1 for i in x if i > 0) / len(x)
            lines.append(f'{cs:<5}{h:<8}{len(x):<8}{mean*100:<10.2f}{wr*100:<10.2f}{t:<10.2f}{p:<10.4f}')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Part B: hs300 超额收益 (核心: 主基准 A, 去 self-inclusion)')
    lines.append('-' * 88)
    lines.append(f'{"CS":<5}{"hold":<8}{"n":<8}{"excess%":<12}{"win%":<10}{"t":<10}{"p":<10}')
    for cs in [5, 4, 3]:
        for h in HOLD:
            x = by_cs_hold_excess.get((cs, h), [])
            if not x:
                continue
            mean, t, p = t_test(x)
            wr = sum(1 for i in x if i > 0) / len(x)
            lines.append(f'{cs:<5}{h:<8}{len(x):<8}{mean*100:<12.3f}{wr*100:<10.2f}{t:<10.2f}{p:<10.4f}')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Part C: vs 原 H1 (板块均值基准) 对比 — self-inclusion bias 测量')
    lines.append('-' * 88)
    lines.append(f'{"CS":<5}{"hold":<8}{"n_v2":<8}{"v2_excess%":<14}{"n_old":<8}{"old_excess%":<14}{"diff(bias)%":<14}')
    for cs in [5, 4, 3]:
        for h in HOLD:
            v2x = by_cs_hold_excess.get((cs, h), [])
            oldx = old_excess.get((cs, h), [])
            if not v2x and not oldx:
                continue
            v2m = (sum(v2x) / len(v2x)) if v2x else 0
            oldm = (sum(oldx) / len(oldx)) if oldx else 0
            diff = v2m - oldm
            lines.append(f'{cs:<5}{h:<8}{len(v2x):<8}{v2m*100:<14.3f}{len(oldx):<8}{oldm*100:<14.3f}{diff*100:<14.3f}')
    lines.append('')
    lines.append('注: diff = v2(vs hs300) - old(vs 板块). 若 diff > 0, 说明原 H1 板块基准吸纳了卡位股自身涨幅,')
    lines.append('    导致超额被低估 → self-inclusion 让卡位股看起来"跑输板块", 实际可能跑赢大盘.')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Part D: segment × CS × hold 在 hs300 基准下的超额 (寻找局部成立)')
    lines.append('-' * 88)
    lines.append(f'{"segment":<22}{"CS":<5}{"hold":<8}{"n":<6}{"excess%":<12}{"win%":<10}{"t":<8}{"p":<10}')
    for seg in sorted(set(s['segment'] for s in stocks)):
        for cs in [5, 4, 3]:
            for h in HOLD:
                x = by_seg_cs_hold_excess.get((seg, cs, h), [])
                if not x:
                    continue
                mean, t, p = t_test(x)
                wr = sum(1 for i in x if i > 0) / len(x)
                lines.append(f'{seg[:21]:<22}{cs:<5}{h:<8}{len(x):<6}{mean*100:<12.3f}{wr*100:<10.2f}{t:<8.2f}{p:<10.4f}')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Part E: segment × CS × hold 在 hs300 基准下的绝对收益 (参考)')
    lines.append('-' * 88)
    lines.append(f'{"segment":<22}{"CS":<5}{"hold":<8}{"n":<6}{"mean%":<10}{"win%":<10}')
    for seg in sorted(set(s['segment'] for s in stocks)):
        for cs in [5, 4, 3]:
            for h in HOLD:
                x = by_seg_cs_hold_abs.get((seg, cs, h), [])
                if not x:
                    continue
                mean = sum(x) / len(x)
                wr = sum(1 for i in x if i > 0) / len(x)
                lines.append(f'{seg[:21]:<22}{cs:<5}{h:<8}{len(x):<6}{mean*100:<10.2f}{wr*100:<10.2f}')
    lines.append('')

    lines.append('-' * 88)
    lines.append('Verdict (v2, hs300 基准)')
    lines.append('-' * 88)
    sigs = []
    for cs in [5, 4, 3]:
        for h in HOLD:
            x = by_cs_hold_excess.get((cs, h), [])
            if not x:
                continue
            mean, t, p = t_test(x)
            sigs.append((cs, h, mean, p, len(x)))

    cs5_sigs = [s for s in sigs if s[0] == 5]
    cs5_strong = any(s[2] > 0 and s[3] < 0.05 for s in cs5_sigs)
    cs5_weak = any(s[2] > 0 and s[3] < 0.10 for s in cs5_sigs)
    cs5_all_pos = bool(cs5_sigs) and all(s[2] > 0 for s in cs5_sigs)
    sig_pos = [s for s in sigs if s[2] > 0 and s[3] < 0.10]

    if cs5_strong and len(sig_pos) >= 2:
        verdict = 'supported'
    elif cs5_weak or (cs5_all_pos and len(cs5_sigs) >= 2):
        verdict = 'partial'
    elif not sigs:
        verdict = 'data_insufficient'
    else:
        verdict = 'unsupported'

    lines.append(f'Verdict: {verdict}')
    lines.append(f'CS=5 hs300 超额信号: {[(h, round(m*100,2), round(p,3), n) for cs,h,m,p,n in sigs if cs==5]}')
    lines.append(f'CS=4 hs300 超额信号: {[(h, round(m*100,2), round(p,3), n) for cs,h,m,p,n in sigs if cs==4]}')
    lines.append(f'CS=3 hs300 超额信号: {[(h, round(m*100,2), round(p,3), n) for cs,h,m,p,n in sigs if cs==3]}')

    locally_supported = []
    for seg in sorted(set(s['segment'] for s in stocks)):
        for cs in [5, 4, 3]:
            for h in HOLD:
                x = by_seg_cs_hold_excess.get((seg, cs, h), [])
                if len(x) < 5:
                    continue
                mean, t, p = t_test(x)
                wr = sum(1 for i in x if i > 0) / len(x)
                if mean > 0.03 and p < 0.10 and wr >= 0.6:
                    locally_supported.append((seg, cs, h, len(x), mean, p, wr))

    lines.append('')
    lines.append('局部成立 (segment, CS, hold) — mean>3%, p<0.1, win>=60%:')
    for r in locally_supported:
        lines.append(f'  {r[0]:<22} CS={r[1]} hold={r[2]:<3} n={r[3]:<3} excess={r[4]*100:.2f}% p={r[5]:.3f} win={r[6]*100:.1f}%')

    with open(OUT_SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    print('\n'.join(lines))
    print(f'\n详细 -> {OUT_DETAIL}')
    print(f'汇总 -> {OUT_SUMMARY}')

    return verdict, sigs


if __name__ == '__main__':
    main()
