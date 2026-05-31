import csv
import json
import math
import os
from collections import defaultdict
from datetime import datetime

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
EVENTS_PATH = f'{ROOT}/events.csv'
MAP_PATH = f'{ROOT}/supply_chain_map.json'
STOCK_DIR = f'{ROOT}/stock_prices'
BOARD_DIR = f'{ROOT}/board_history'
OUT_DETAIL = f'{ROOT}/h1_results.csv'
OUT_SUMMARY = f'{ROOT}/h1_summary.txt'

SEGMENT_BOARDS = {
    'CPO/硅光光通信': ['AI芯片', '算力概念'],
    'HBM': ['AI芯片', '算力概念'],
    '液冷': ['算力概念', 'AI芯片'],
    '算力/华为昇腾': ['算力概念', 'AI芯片', '人工智能'],
    'PCB/CCL': ['AI芯片', '算力概念'],
    '电源': ['算力概念', 'AI芯片'],
    '机器人': ['人形机器人', '机器人执行器', '机器人概念'],
    '边缘AI': ['AI手机', 'AIPC', 'AI眼镜', 'AI应用'],
}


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


def load_price(path, date_col, close_col):
    rows = list(csv.DictReader(open(path, encoding='utf-8-sig')))
    out = {}
    for r in rows:
        d = r[date_col][:10]
        try:
            out[d] = float(r[close_col])
        except (ValueError, KeyError):
            pass
    return out


def load_stock(code):
    p = f'{STOCK_DIR}/{code}.csv'
    if not os.path.exists(p):
        return None
    return load_price(p, 'date', 'close')


def load_board(name):
    p = f'{BOARD_DIR}/{name}.csv'
    if not os.path.exists(p):
        return None
    return load_price(p, '日期', '收盘')


def fwd_return(prices, start_date, n):
    dates = sorted(prices.keys())
    if start_date not in dates:
        idx = next((i for i, d in enumerate(dates) if d >= start_date), None)
        if idx is None:
            return None
    else:
        idx = dates.index(start_date)
    if idx + n >= len(dates):
        return None
    p0 = prices[dates[idx]]
    p1 = prices[dates[idx + n]]
    if p0 <= 0:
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
    p = 2 * (1 - 0.5 * (1 + math.erf(abs(t) / math.sqrt(2))))
    return mean, t, p


def main():
    events = load_events()
    stocks = load_map()
    print(f'events imp=5: {len(events)}, stocks: {len(stocks)}')

    board_cache = {}
    for name in os.listdir(BOARD_DIR):
        bn = name.replace('.csv', '')
        if bn == 'hs300':
            continue
        board_cache[bn] = load_board(bn)

    stock_cache = {}
    for s in stocks:
        stock_cache[s['code']] = load_stock(s['code'])

    detail_rows = []
    HOLD = [5, 10, 20]

    for ev in events:
        d = ev['date']
        cat = ev['category']
        mapped_boards = [b for b in ev['mapped_boards'].split('|') if b]

        for s in stocks:
            prices = stock_cache.get(s['code'])
            if not prices:
                continue
            for h in HOLD:
                r = fwd_return(prices, d, h)
                if r is None:
                    continue
                detail_rows.append({
                    'event_date': d,
                    'category': cat,
                    'mapped_boards': '|'.join(mapped_boards),
                    'segment': s['segment'],
                    'code': s['code'],
                    'name': s['name'],
                    'cs': s['cs'],
                    'hold': h,
                    'stock_ret': r,
                })

        for bn in mapped_boards:
            bp = board_cache.get(bn)
            if not bp:
                continue
            for h in HOLD:
                r = fwd_return(bp, d, h)
                if r is None:
                    continue
                detail_rows.append({
                    'event_date': d,
                    'category': cat,
                    'mapped_boards': '|'.join(mapped_boards),
                    'segment': f'BOARD:{bn}',
                    'code': bn,
                    'name': bn,
                    'cs': -1,
                    'hold': h,
                    'stock_ret': r,
                })

    with open(OUT_DETAIL, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['event_date', 'category', 'mapped_boards',
                                          'segment', 'code', 'name', 'cs', 'hold', 'stock_ret'])
        w.writeheader()
        w.writerows(detail_rows)

    board_mean_by_event_hold = defaultdict(list)
    for r in detail_rows:
        if r['cs'] == -1:
            board_mean_by_event_hold[(r['event_date'], r['hold'])].append(r['stock_ret'])

    by_cs_hold = defaultdict(list)
    by_seg_cs_hold = defaultdict(list)
    excess_by_cs_hold = defaultdict(list)

    for r in detail_rows:
        if r['cs'] == -1:
            continue
        cs = r['cs']
        h = r['hold']
        by_cs_hold[(cs, h)].append(r['stock_ret'])
        by_seg_cs_hold[(r['segment'], cs, h)].append(r['stock_ret'])
        board_rets = board_mean_by_event_hold.get((r['event_date'], h), [])
        if board_rets:
            board_mean = sum(board_rets) / len(board_rets)
            excess_by_cs_hold[(cs, h)].append(r['stock_ret'] - board_mean)

    lines = []
    lines.append('=' * 80)
    lines.append('H1 验证: CS>=4 卡位股事件后涨幅 > 同 segment 对应板块均值')
    lines.append('=' * 80)
    lines.append(f'importance=5 事件数: {len(events)}')
    lines.append(f'卡位股映射数: {len(stocks)} (其中 CS=5: {sum(1 for s in stocks if s["cs"]==5)}, '
                 f'CS=4: {sum(1 for s in stocks if s["cs"]==4)}, '
                 f'CS=3: {sum(1 for s in stocks if s["cs"]==3)})')
    lines.append('')

    lines.append('-' * 80)
    lines.append('Part A: 各 CS 层级绝对收益 (跨所有 importance=5 事件)')
    lines.append('-' * 80)
    lines.append(f'{"CS":<5}{"hold":<8}{"n":<8}{"mean":<10}{"win_rate":<12}{"t":<10}{"p":<10}')
    for cs in [5, 4, 3]:
        for h in [5, 10, 20]:
            x = by_cs_hold.get((cs, h), [])
            if not x:
                continue
            mean, t, p = t_test(x)
            wr = sum(1 for i in x if i > 0) / len(x)
            lines.append(f'{cs:<5}{h:<8}{len(x):<8}{mean*100:<10.2f}{wr*100:<12.2f}{t:<10.2f}{p:<10.4f}')
    lines.append('')

    lines.append('-' * 80)
    lines.append('Part B: 卡位股 - 板块均值 (超额收益, 同事件配对)')
    lines.append('-' * 80)
    lines.append(f'{"CS":<5}{"hold":<8}{"n":<8}{"excess_mean":<14}{"win_rate":<12}{"t":<10}{"p":<10}')
    for cs in [5, 4, 3]:
        for h in [5, 10, 20]:
            x = excess_by_cs_hold.get((cs, h), [])
            if not x:
                continue
            mean, t, p = t_test(x)
            wr = sum(1 for i in x if i > 0) / len(x)
            lines.append(f'{cs:<5}{h:<8}{len(x):<8}{mean*100:<14.3f}{wr*100:<12.2f}{t:<10.2f}{p:<10.4f}')
    lines.append('')

    lines.append('-' * 80)
    lines.append('Part C: 按 segment × CS × hold 分组明细')
    lines.append('-' * 80)
    lines.append(f'{"segment":<25}{"CS":<5}{"hold":<8}{"n":<8}{"mean":<10}{"win_rate":<10}')
    for seg in sorted(set(s['segment'] for s in stocks)):
        for cs in [5, 4, 3]:
            for h in [5, 10, 20]:
                x = by_seg_cs_hold.get((seg, cs, h), [])
                if not x:
                    continue
                mean = sum(x) / len(x)
                wr = sum(1 for i in x if i > 0) / len(x)
                lines.append(f'{seg[:24]:<25}{cs:<5}{h:<8}{len(x):<8}{mean*100:<10.2f}{wr*100:<10.2f}')
    lines.append('')

    lines.append('-' * 80)
    lines.append('Verdict')
    lines.append('-' * 80)

    cs5_excess = {h: excess_by_cs_hold.get((5, h), []) for h in HOLD}
    cs4_excess = {h: excess_by_cs_hold.get((4, h), []) for h in HOLD}

    verdict_signals = []
    for h in HOLD:
        if cs5_excess[h]:
            m, _, p = t_test(cs5_excess[h])
            verdict_signals.append((5, h, m, p, len(cs5_excess[h])))
        if cs4_excess[h]:
            m, _, p = t_test(cs4_excess[h])
            verdict_signals.append((4, h, m, p, len(cs4_excess[h])))

    sig_pos = [s for s in verdict_signals if s[2] > 0 and s[3] < 0.10]
    cs5_pos_strong = any(s[0] == 5 and s[2] > 0 and s[3] < 0.05 for s in verdict_signals)
    cs5_pos_weak = any(s[0] == 5 and s[2] > 0 and s[3] < 0.10 for s in verdict_signals)
    cs5_all_pos = all(s[2] > 0 for s in verdict_signals if s[0] == 5)

    if cs5_pos_strong and len(sig_pos) >= 2:
        verdict = 'supported'
    elif cs5_pos_weak or (cs5_all_pos and len([s for s in verdict_signals if s[0] == 5]) >= 2):
        verdict = 'partial'
    elif not verdict_signals:
        verdict = 'data_insufficient'
    else:
        verdict = 'unsupported'

    lines.append(f'Verdict: {verdict}')
    lines.append(f'CS=5 超额信号: {[(h, round(m*100,2), round(p,3), n) for cs,h,m,p,n in verdict_signals if cs==5]}')
    lines.append(f'CS=4 超额信号: {[(h, round(m*100,2), round(p,3), n) for cs,h,m,p,n in verdict_signals if cs==4]}')

    with open(OUT_SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    print('\n'.join(lines))
    print(f'\n详细数据 -> {OUT_DETAIL}')
    print(f'汇总 -> {OUT_SUMMARY}')

    return verdict, verdict_signals


if __name__ == '__main__':
    main()
