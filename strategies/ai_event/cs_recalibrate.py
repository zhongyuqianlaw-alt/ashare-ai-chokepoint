import csv
import json
import os
import re
from collections import defaultdict
from statistics import mean

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
MAP_IN = f'{ROOT}/supply_chain_map.json'
MAP_OUT = f'{ROOT}/supply_chain_map_v2.json'
REPORT = f'{ROOT}/cs_recalibration_report.md'
EVENTS = f'{ROOT}/events.csv'
STOCK_DIR = f'{ROOT}/stock_prices'
HS300 = f'{ROOT}/board_history/hs300.csv'

HOLD = 20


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


def fwd_return(prices, start_date, n):
    dates = sorted(prices.keys())
    if start_date in dates:
        idx = dates.index(start_date)
    else:
        idx = next((i for i, d in enumerate(dates) if d > start_date), None)
        if idx is None:
            return None
    if idx + n >= len(dates):
        return None
    p0 = prices[dates[idx]]
    p1 = prices[dates[idx + n]]
    if p0 <= 0:
        return None
    return p1 / p0 - 1


def parse_ai_revenue_weight(s):
    if not s:
        return 0.0
    s = str(s).strip()
    if re.search(r'占比[小尚个位数微]|占比甚小|占比极小', s):
        return 0.2
    m_range = re.search(r'(\d+\.?\d*)\s*[-~]\s*(\d+\.?\d*)\s*%', s)
    m_gt = re.search(r'[>＞]\s*(\d+\.?\d*)\s*%', s)
    m_lt = re.search(r'[<＜]\s*(\d+\.?\d*)\s*%', s)
    near = re.search(r'(?:占|占比|占营收|占收入|占比约)[^0-9%]{0,8}([><＞＜]?)\s*(\d+\.?\d*)\s*%', s)
    m_eq = re.search(r'(\d+\.?\d*)\s*%', s)
    if near:
        op = near.group(1)
        val = float(near.group(2)) / 100.0
        if op in ('<', '＜'):
            return round(val * 0.6 / 0.5, 3)
        return round(val / 0.5, 3)
    if m_range:
        pct = (float(m_range.group(1)) + float(m_range.group(2))) / 2
        discount = 1.0
    elif m_gt:
        pct = float(m_gt.group(1))
        discount = 1.0
    elif m_lt:
        pct = float(m_lt.group(1))
        discount = 0.6
    elif m_eq:
        pct = float(m_eq.group(1))
        discount = 1.0
    else:
        return 0.0
    pct = pct / 100.0
    weight = (pct * discount) / 0.5
    return round(weight, 3)


def load_imp5_dates():
    rows = list(csv.DictReader(open(EVENTS, encoding='utf-8-sig')))
    return [r['date'] for r in rows if r['importance'] == '5']


def compute_excess_returns(codes, dates, hs300):
    out = {}
    for code in codes:
        p = f'{STOCK_DIR}/{code}.csv'
        if not os.path.exists(p):
            out[code] = (None, 0)
            continue
        prices = load_price(p, 'date', 'close')
        excess = []
        for d in dates:
            s = fwd_return(prices, d, HOLD)
            b = fwd_return(hs300, d, HOLD)
            if s is None or b is None:
                continue
            excess.append(s - b)
        if excess:
            out[code] = (mean(excess), len(excess))
        else:
            out[code] = (None, 0)
    return out


def assign_new_cs(seg_stocks, excess_map):
    enriched = []
    for s in seg_stocks:
        code = str(s['code']).zfill(6)
        excess, n = excess_map.get(code, (None, 0))
        w = parse_ai_revenue_weight(s.get('ai_revenue_estimate', ''))
        enriched.append({'stock': s, 'code': code, 'excess': excess, 'n': n, 'weight': w})

    rankable = [e for e in enriched if e['excess'] is not None]
    rankable.sort(key=lambda x: x['excess'], reverse=True)
    total = len(rankable)
    p25 = max(1, int(total * 0.25))
    p60 = max(p25 + 1, int(total * 0.60))

    rank_map = {}
    for i, e in enumerate(rankable):
        if i < p25:
            tier = 'top25'
        elif i < p60:
            tier = 'mid'
        else:
            tier = 'bot40'
        rank_map[e['code']] = (tier, i + 1, total)

    results = []
    for e in enriched:
        s = e['stock']
        orig = int(s['chokepoint_score'])
        w = e['weight']
        excess = e['excess']
        rank_info = rank_map.get(e['code'])

        if rank_info is None:
            new_cs = min(orig, 3)
            note = f'无足够价格数据(n={e["n"]}) -> 封顶CS=3'
        else:
            tier, rank, total = rank_info
            excess_pct = excess * 100
            if w < 0.8:
                new_cs = 3
                note = f'ai_revenue_weight={w:.2f}<0.8 业务边缘 -> 封顶CS=3 (实测20d超额{excess_pct:+.2f}% 段内{rank}/{total})'
            elif tier == 'top25':
                if w >= 1.0:
                    new_cs = 5
                    note = f'段内前25%(排名{rank}/{total}) 且weight={w:.2f}>=1.0 -> CS=5 (实测20d超额{excess_pct:+.2f}%)'
                else:
                    new_cs = 4
                    note = f'段内前25%(排名{rank}/{total}) 但weight={w:.2f}<1.0 -> CS=4 (实测20d超额{excess_pct:+.2f}%)'
            elif tier == 'mid':
                new_cs = 4
                note = f'段内25-60%(排名{rank}/{total}) -> CS=4 (实测20d超额{excess_pct:+.2f}%)'
            else:
                new_cs = 3
                note = f'段内后40%(排名{rank}/{total}) -> CS=3 (实测20d超额{excess_pct:+.2f}%)'

        delta = new_cs - orig
        change = '升级' if delta > 0 else ('降级' if delta < 0 else '保持')
        results.append({
            'code': e['code'],
            'name': s['name'],
            'orig_cs': orig,
            'new_cs': new_cs,
            'change': change,
            'delta': delta,
            'excess_20d': excess,
            'n_events': e['n'],
            'weight': w,
            'note': note,
        })

    return results


def main():
    d = json.load(open(MAP_IN))
    hs300 = load_price(HS300, 'date', 'close')
    dates = load_imp5_dates()
    print(f'imp=5 events: {len(dates)}')

    all_codes = []
    for seg in d['segments']:
        for s in seg['stocks']:
            all_codes.append(str(s['code']).zfill(6))
    all_codes = list(set(all_codes))
    print(f'unique stocks: {len(all_codes)}')

    excess_map = compute_excess_returns(all_codes, dates, hs300)

    seg_results = {}
    new_d = {'meta': dict(d['meta']), 'segments': []}
    new_d['meta']['calibration'] = {
        'method': '数据驱动重打分: segment内20日hs300超额收益排名 + ai_revenue_weight硬性条件',
        'hold_days': HOLD,
        'imp5_events': len(dates),
        'rules': {
            'new_CS_5': 'segment前25% + weight>=1.0',
            'new_CS_4': 'segment 25-60%, 或前25%但weight<1.0',
            'new_CS_3': 'segment后40%, 或weight<0.8封顶, 或无价格数据封顶',
        },
    }

    up_total, down_total, keep_total = 0, 0, 0
    for seg in d['segments']:
        results = assign_new_cs(seg['stocks'], excess_map)
        seg_name = seg['segment']
        seg_results[seg_name] = results

        new_stocks = []
        for r, orig_stock in zip(results, seg['stocks']):
            ns = dict(orig_stock)
            ns['original_chokepoint_score'] = r['orig_cs']
            ns['data_driven_chokepoint_score'] = r['new_cs']
            ns['chokepoint_score'] = r['new_cs']
            ns['avg_20d_excess_imp5'] = round(r['excess_20d'], 4) if r['excess_20d'] is not None else None
            ns['ai_revenue_weight'] = r['weight']
            ns['calibration_note'] = r['note']
            new_stocks.append(ns)

        new_seg = dict(seg)
        new_seg['stocks'] = new_stocks
        new_d['segments'].append(new_seg)

        for r in results:
            if r['change'] == '升级':
                up_total += 1
            elif r['change'] == '降级':
                down_total += 1
            else:
                keep_total += 1

    json.dump(new_d, open(MAP_OUT, 'w'), ensure_ascii=False, indent=2)

    flat = []
    for seg_name, results in seg_results.items():
        for r in results:
            r['segment'] = seg_name
            flat.append(r)

    flat_change = sorted([r for r in flat if r['delta'] != 0], key=lambda x: abs(x['delta']), reverse=True)

    lines = []
    lines.append('# CS Recalibration Report (数据驱动 v2)\n')
    lines.append(f'**事件样本**: importance=5 共 {len(dates)} 个\n')
    lines.append(f'**持有期**: {HOLD} 交易日 hs300 超额收益\n')
    lines.append(f'**规则**: 段内前25% + weight>=1.0 → CS=5; 25-60% → CS=4; 后40% → CS=3; weight<0.8 一律封顶 CS=3\n\n')

    lines.append('## 总览\n')
    lines.append(f'- 升级: {up_total} 只')
    lines.append(f'- 降级: {down_total} 只')
    lines.append(f'- 保持: {keep_total} 只\n')

    lines.append('\n## 变化最大 Top10\n')
    lines.append('| 代码 | 名称 | segment | 原CS | 新CS | Δ | 实测20d超额 | weight | 说明 |')
    lines.append('|------|------|---------|------|------|---|-------------|--------|------|')
    for r in flat_change[:10]:
        ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
        seg_short = r['segment'][:18]
        lines.append(f'| {r["code"]} | {r["name"]} | {seg_short} | {r["orig_cs"]} | {r["new_cs"]} | {r["delta"]:+d} | {ex} | {r["weight"]:.2f} | {r["note"]} |')

    lines.append('\n## 按 Segment 新分布\n')
    lines.append('| segment | 股数 | 新CS=5 | 新CS=4 | 新CS=3 | 升级 | 降级 | 保持 |')
    lines.append('|---------|------|--------|--------|--------|------|------|------|')
    for seg_name, results in seg_results.items():
        c5 = sum(1 for r in results if r['new_cs'] == 5)
        c4 = sum(1 for r in results if r['new_cs'] == 4)
        c3 = sum(1 for r in results if r['new_cs'] == 3)
        up = sum(1 for r in results if r['change'] == '升级')
        dn = sum(1 for r in results if r['change'] == '降级')
        kp = sum(1 for r in results if r['change'] == '保持')
        lines.append(f'| {seg_name[:30]} | {len(results)} | {c5} | {c4} | {c3} | {up} | {dn} | {kp} |')

    lines.append('\n## 段内详细变更\n')
    for seg_name, results in seg_results.items():
        lines.append(f'\n### {seg_name}\n')
        lines.append('| 代码 | 名称 | 原CS | 新CS | Δ | 20d超额 | weight | 说明 |')
        lines.append('|------|------|------|------|---|---------|--------|------|')
        sorted_r = sorted(results, key=lambda x: x['excess_20d'] if x['excess_20d'] is not None else -999, reverse=True)
        for r in sorted_r:
            ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
            lines.append(f'| {r["code"]} | {r["name"]} | {r["orig_cs"]} | {r["new_cs"]} | {r["delta"]:+d} | {ex} | {r["weight"]:.2f} | {r["note"]} |')

    open(REPORT, 'w', encoding='utf-8').write('\n'.join(lines))

    print(f'\n=== 总览 ===')
    print(f'升级 {up_total} 降级 {down_total} 保持 {keep_total}')
    print(f'\n=== 变化最大 Top5 ===')
    for r in flat_change[:5]:
        ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
        print(f'  {r["code"]} {r["name"]:8s} {r["segment"][:14]:14s} CS {r["orig_cs"]}->{r["new_cs"]} (Δ{r["delta"]:+d}) 20d超额{ex}')

    print(f'\n=== Segment 新 CS 分布 ===')
    for seg_name, results in seg_results.items():
        c5 = sum(1 for r in results if r['new_cs'] == 5)
        c4 = sum(1 for r in results if r['new_cs'] == 4)
        c3 = sum(1 for r in results if r['new_cs'] == 3)
        print(f'  {seg_name[:24]:24s} CS5={c5} CS4={c4} CS3={c3}')

    print(f'\n=== 单调性检查 (新CS分组平均20d超额) ===')
    by_cs = defaultdict(list)
    for r in flat:
        if r['excess_20d'] is not None:
            by_cs[r['new_cs']].append(r['excess_20d'])
    for cs in sorted(by_cs.keys(), reverse=True):
        vals = by_cs[cs]
        print(f'  new_CS={cs}: n={len(vals)} 平均20d超额={mean(vals)*100:+.2f}%')
    print()
    print(f'对比 原CS分组:')
    by_orig = defaultdict(list)
    for r in flat:
        if r['excess_20d'] is not None:
            by_orig[r['orig_cs']].append(r['excess_20d'])
    for cs in sorted(by_orig.keys(), reverse=True):
        vals = by_orig[cs]
        print(f'  orig_CS={cs}: n={len(vals)} 平均20d超额={mean(vals)*100:+.2f}%')

    print(f'\n输出: {MAP_OUT}')
    print(f'输出: {REPORT}')


if __name__ == '__main__':
    main()
