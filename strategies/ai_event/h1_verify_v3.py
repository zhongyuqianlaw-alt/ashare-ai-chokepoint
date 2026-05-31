import csv
import json
import math
import os
from collections import defaultdict

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
EVENTS_PATH = f'{ROOT}/events.csv'
MAP_PATH = f'{ROOT}/supply_chain_map_v3.json'
STOCK_DIR = f'{ROOT}/stock_prices'
BOARD_DIR = f'{ROOT}/board_history'
HS300_PATH = f'{BOARD_DIR}/hs300.csv'
OUT_DETAIL = f'{ROOT}/h1_v3_results.csv'
OUT_SUMMARY = f'{ROOT}/h1_v3_summary.txt'

HOLD = [5, 10, 20]
LAYER_ORDER = ['1_energy', '2_chips', '3_infrastructure', '4_models', '5_applications']
OLD_LAYERS = {'2_chips', '3_infrastructure'}
NEW_LAYERS = {'1_energy', '4_models', '5_applications'}


def load_events():
    rows = list(csv.DictReader(open(EVENTS_PATH, encoding='utf-8-sig')))
    return [r for r in rows if r['importance'] == '5']


def load_map():
    d = json.load(open(MAP_PATH))
    by_code = defaultdict(list)
    for lk in d['layers']:
        for sk, seg in d['layers'][lk]['segments'].items():
            for st in seg.get('stocks', []):
                by_code[str(st['code']).zfill(6)].append({
                    'code': str(st['code']).zfill(6),
                    'name': st['name'],
                    'layer': lk,
                    'segment': sk,
                    'cs': int(st['chokepoint_score']),
                    'is_primary': st.get('is_primary'),
                })
    out = []
    for code, rows in by_code.items():
        prim = [r for r in rows if r['is_primary']]
        out.append(prim[0] if prim else rows[0])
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


def stat_line(x):
    mean, t, p = t_test(x)
    wr = sum(1 for i in x if i > 0) / len(x) if x else 0
    return mean, t, p, wr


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
                detail_rows.append({
                    'event_date': d,
                    'category': cat,
                    'layer': s['layer'],
                    'segment': s['segment'],
                    'code': s['code'],
                    'name': s['name'],
                    'cs': s['cs'],
                    'hold': h,
                    'd0': d0,
                    'd1': d1,
                    'stock_ret': r_stock,
                    'hs300_ret': r_idx,
                    'hs300_excess': r_stock - r_idx,
                })

    with open(OUT_DETAIL, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['event_date', 'category', 'layer', 'segment',
                                          'code', 'name', 'cs', 'hold', 'd0', 'd1',
                                          'stock_ret', 'hs300_ret', 'hs300_excess'])
        w.writeheader()
        w.writerows(detail_rows)

    by_layer_hold = defaultdict(list)
    by_layer_cs_hold = defaultdict(list)
    by_seg_hold = defaultdict(list)
    by_seg_cs_hold = defaultdict(list)
    by_hold = defaultdict(list)
    seg_layer = {}
    for r in detail_rows:
        ex = r['hs300_excess']
        by_layer_hold[(r['layer'], r['hold'])].append(ex)
        by_layer_cs_hold[(r['layer'], r['cs'], r['hold'])].append(ex)
        by_seg_hold[(r['layer'], r['segment'], r['hold'])].append(ex)
        by_seg_cs_hold[(r['layer'], r['segment'], r['cs'], r['hold'])].append(ex)
        by_hold[r['hold']].append(ex)
        seg_layer[(r['layer'], r['segment'])] = r['layer']

    layers_present = [l for l in LAYER_ORDER if any(s['layer'] == l for s in stocks)]
    n_by_layer = {l: sum(1 for s in stocks if s['layer'] == l) for l in layers_present}

    lines = []
    lines.append('=' * 96)
    lines.append('H1 v3 验证: 181 只 × 5 layer 全量 vs hs300 基准 (Jensen 5-Layer Cake)')
    lines.append('=' * 96)
    lines.append(f'importance=5 事件数: {len(events)}')
    lines.append(f'标的总数: {len(stocks)}  (每代码取 primary segment, 跨层去重)')
    for l in layers_present:
        lines.append(f'  {l:<18} {n_by_layer[l]:>3} 只')
    lines.append(f'明细行数: {len(detail_rows)}')
    lines.append('')

    # Part A: 各 hold 全样本 baseline
    lines.append('-' * 96)
    lines.append('Part A: 全样本 hs300 超额 (所有 layer 合并, 各 hold)')
    lines.append('-' * 96)
    lines.append(f'{"hold":<8}{"n":<8}{"excess%":<12}{"win%":<10}{"t":<10}{"p":<10}')
    for h in HOLD:
        x = by_hold[h]
        m, t, p, wr = stat_line(x)
        lines.append(f'{h:<8}{len(x):<8}{m*100:<12.3f}{wr*100:<10.2f}{t:<10.2f}{p:<10.4f}')
    lines.append('')

    # Part B: 按 layer
    lines.append('-' * 96)
    lines.append('Part B: 按 layer 的 hs300 超额 (核心 — 回答 a/b)')
    lines.append('-' * 96)
    lines.append(f'{"layer":<18}{"hold":<8}{"n":<8}{"excess%":<12}{"win%":<10}{"t":<10}{"p":<10}{"flag":<6}')
    layer_20d = {}
    for l in layers_present:
        for h in HOLD:
            x = by_layer_hold[(l, h)]
            if not x:
                continue
            m, t, p, wr = stat_line(x)
            if h == 20:
                layer_20d[l] = (m, p, wr, len(x))
            flag = '***' if (m > 0 and p < 0.01) else ('**' if (m > 0 and p < 0.05) else ('*' if (m > 0 and p < 0.10) else ''))
            tag = 'NEW' if l in NEW_LAYERS else 'OLD'
            lines.append(f'{l:<18}{h:<8}{len(x):<8}{m*100:<12.3f}{wr*100:<10.2f}{t:<10.2f}{p:<10.4f}{flag:<4}{tag}')
        lines.append('')

    # Part C: 按 layer × CS (单调性)
    lines.append('-' * 96)
    lines.append('Part C: 按 layer × CS 的 hs300 超额 (回答 d — CS 单调性)')
    lines.append('-' * 96)
    lines.append(f'{"layer":<18}{"CS":<5}{"hold":<8}{"n":<8}{"excess%":<12}{"win%":<10}{"t":<10}{"p":<10}')
    cs_mono = {}
    for l in layers_present:
        for cs in [5, 4, 3]:
            for h in HOLD:
                x = by_layer_cs_hold[(l, cs, h)]
                if not x:
                    continue
                m, t, p, wr = stat_line(x)
                lines.append(f'{l:<18}{cs:<5}{h:<8}{len(x):<8}{m*100:<12.3f}{wr*100:<10.2f}{t:<10.2f}{p:<10.4f}')
        # 20d 单调性检查
        means = {}
        for cs in [5, 4, 3]:
            x = by_layer_cs_hold[(l, cs, 20)]
            if x:
                means[cs] = sum(x) / len(x)
        cs_mono[l] = means
        lines.append('')

    # Part D: 按 segment (回答 c — 最强 segment)
    lines.append('-' * 96)
    lines.append('Part D: 按 segment 的 hs300 超额 (20d, 回答 c — 最强 segment)')
    lines.append('-' * 96)
    lines.append(f'{"layer":<18}{"segment":<28}{"n":<6}{"excess%":<12}{"win%":<10}{"t":<8}{"p":<10}')
    seg20 = []
    for (l, seg), _ in sorted(seg_layer.items(), key=lambda kv: LAYER_ORDER.index(kv[0][0])):
        x = by_seg_hold[(l, seg, 20)]
        if not x:
            continue
        m, t, p, wr = stat_line(x)
        seg20.append((l, seg, len(x), m, p, wr, t))
    for l, seg, n, m, p, wr, t in sorted(seg20, key=lambda r: -r[3]):
        lines.append(f'{l:<18}{seg[:27]:<28}{n:<6}{m*100:<12.3f}{wr*100:<10.2f}{t:<8.2f}{p:<10.4f}')
    lines.append('')

    # Part E: segment × CS × hold 全量明细
    lines.append('-' * 96)
    lines.append('Part E: segment × CS × hold hs300 超额 (全明细)')
    lines.append('-' * 96)
    lines.append(f'{"layer":<16}{"segment":<24}{"CS":<4}{"hold":<6}{"n":<5}{"excess%":<11}{"win%":<9}{"p":<9}')
    for (l, seg), _ in sorted(seg_layer.items(), key=lambda kv: (LAYER_ORDER.index(kv[0][0]), kv[0][1])):
        for cs in [5, 4, 3]:
            for h in HOLD:
                x = by_seg_cs_hold[(l, seg, cs, h)]
                if not x:
                    continue
                m, t, p, wr = stat_line(x)
                lines.append(f'{l:<16}{seg[:23]:<24}{cs:<4}{h:<6}{len(x):<5}{m*100:<11.3f}{wr*100:<9.2f}{p:<9.4f}')
    lines.append('')

    # Verdict
    lines.append('=' * 96)
    lines.append('Verdict')
    lines.append('=' * 96)

    # a) 显著 alpha 的 layer (20d)
    lines.append('(a) 各 layer 20d hs300 超额 + p + win:')
    for l in layers_present:
        if l in layer_20d:
            m, p, wr, n = layer_20d[l]
            verdict = 'supported' if (m > 0 and p < 0.05) else ('partial' if (m > 0 and p < 0.10) else 'unsupported')
            tag = 'NEW' if l in NEW_LAYERS else 'OLD'
            lines.append(f'  {l:<18} excess={m*100:>7.2f}%  p={p:.4f}  win={wr*100:>5.1f}%  n={n:<4} [{tag}] -> {verdict}')
    lines.append('')

    # b) 新增层 vs 老层
    new_x = [r['hs300_excess'] for r in detail_rows if r['layer'] in NEW_LAYERS and r['hold'] == 20]
    old_x = [r['hs300_excess'] for r in detail_rows if r['layer'] in OLD_LAYERS and r['hold'] == 20]
    nm, nt, np_, nwr = stat_line(new_x)
    om, ot, op_, owr = stat_line(old_x)
    lines.append('(b) 新增层 (1/4/5) vs 老层 (2/3), 20d:')
    lines.append(f'  NEW (L1+L4+L5): excess={nm*100:.2f}%  win={nwr*100:.1f}%  p={np_:.4f}  n={len(new_x)}')
    lines.append(f'  OLD (L2+L3):    excess={om*100:.2f}%  win={owr*100:.1f}%  p={op_:.4f}  n={len(old_x)}')
    lines.append(f'  -> {"NEW 更强" if nm > om else "OLD 更强"} (差 {(nm-om)*100:+.2f}pp)')
    lines.append('')

    # c) 最强 segment top5 (20d, n>=10)
    lines.append('(c) 最强 5 个 segment (20d, n>=10, 按超额排序):')
    top = [r for r in sorted(seg20, key=lambda r: -r[3]) if r[2] >= 10][:5]
    for l, seg, n, m, p, wr, t in top:
        lines.append(f'  {l:<18}{seg[:26]:<28} excess={m*100:>6.2f}%  win={wr*100:>5.1f}%  p={p:.4f}  n={n}')
    lines.append('')

    # d) CS 单调性
    lines.append('(d) CS 单调性 (20d, 期望 CS5 >= CS4 >= CS3):')
    broken = []
    for l in layers_present:
        means = cs_mono.get(l, {})
        present = [cs for cs in [5, 4, 3] if cs in means]
        seq = [(cs, means[cs]) for cs in present]
        desc = '  '.join(f'CS{cs}={v*100:.2f}%' for cs, v in seq)
        mono = all(seq[i][1] >= seq[i + 1][1] for i in range(len(seq) - 1)) if len(seq) >= 2 else None
        if mono is True:
            status = '单调 OK'
        elif mono is False:
            status = '破裂'
            broken.append(l)
        else:
            status = '层级不足'
        lines.append(f'  {l:<18} {desc:<48} -> {status}')
    lines.append('')
    lines.append(f'  CS 单调性破裂的 layer: {broken if broken else "无"}')

    with open(OUT_SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))

    print('\n'.join(lines))
    print(f'\n详细 -> {OUT_DETAIL}')
    print(f'汇总 -> {OUT_SUMMARY}')


if __name__ == '__main__':
    main()
