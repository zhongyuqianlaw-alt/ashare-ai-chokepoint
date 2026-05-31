import csv
import json
import os
import re
from collections import defaultdict
from statistics import mean

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
MAP_IN = f'{ROOT}/supply_chain_map_v3.json'
MAP_OUT = f'{ROOT}/supply_chain_map_v3_calibrated.json'
REPORT = f'{ROOT}/cs_recalibration_v3_report.md'
EVENTS = f'{ROOT}/events.csv'
H1V3 = f'{ROOT}/h1_v3_results.csv'
STOCK_DIR = f'{ROOT}/stock_prices'
HS300 = f'{ROOT}/board_history/hs300.csv'

HOLD = 20
MIN_SEG = 3

LAYER_NEW = {'1_energy', '4_models', '5_applications'}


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
        out[code] = (mean(excess), len(excess)) if excess else (None, 0)
    return out


def load_h1v3_excess():
    rows = list(csv.DictReader(open(H1V3, encoding='utf-8-sig')))
    agg = defaultdict(list)
    for r in rows:
        if r['hold'] == str(HOLD) and r['hs300_excess'] not in ('', 'None'):
            agg[r['code'].zfill(6)].append(float(r['hs300_excess']))
    return {k: mean(v) for k, v in agg.items()}


def iter_segments(d):
    for layer_id, lv in d['layers'].items():
        for seg_id, seg in lv['segments'].items():
            yield layer_id, seg_id, seg


def assign_seg_cs(layer_id, seg_id, seg, excess_map):
    enriched = []
    for s in seg['stocks']:
        code = str(s['code']).zfill(6)
        excess, n = excess_map.get(code, (None, 0))
        w = parse_ai_revenue_weight(s.get('ai_revenue_estimate', ''))
        enriched.append({'stock': s, 'code': code, 'excess': excess, 'n': n, 'weight': w})

    rankable = [e for e in enriched if e['excess'] is not None]
    seg_too_small = len(rankable) < MIN_SEG

    rank_map = {}
    if not seg_too_small:
        rankable.sort(key=lambda x: x['excess'], reverse=True)
        total = len(rankable)
        p25 = max(1, int(total * 0.25))
        p60 = max(p25 + 1, int(total * 0.60))
        for i, e in enumerate(rankable):
            tier = 'top25' if i < p25 else ('mid' if i < p60 else 'bot40')
            rank_map[e['code']] = (tier, i + 1, total)

    results = []
    for e in enriched:
        s = e['stock']
        orig = int(s['chokepoint_score'])
        w = e['weight']
        excess = e['excess']

        if seg_too_small:
            new_cs = orig
            ex_str = f'{excess*100:+.2f}%' if excess is not None else 'n/a'
            note = f'段内可排名样本 {len(rankable)}<{MIN_SEG} 只, 样本不足保留先验 CS={orig} (实测20d超额{ex_str})'
            cal_note = '样本不足保留先验'
        elif excess is None:
            new_cs = min(orig, 3)
            note = f'无足够价格数据(n={e["n"]}) -> 封顶CS=3'
            cal_note = '无价格数据封顶CS3'
        else:
            tier, rank, total = rank_map[e['code']]
            ex_pct = excess * 100
            if w < 0.8:
                new_cs = 3
                note = f'ai_revenue_weight={w:.2f}<0.8 业务边缘 -> 封顶CS=3 (实测20d超额{ex_pct:+.2f}% 段内{rank}/{total})'
                cal_note = 'weight<0.8封顶CS3'
            elif tier == 'top25':
                if w >= 1.0:
                    new_cs = 5
                    note = f'段内前25%(排名{rank}/{total}) 且weight={w:.2f}>=1.0 -> CS=5 (实测20d超额{ex_pct:+.2f}%)'
                    cal_note = '前25%+weight>=1.0 CS5'
                else:
                    new_cs = 4
                    note = f'段内前25%(排名{rank}/{total}) 但weight={w:.2f}<1.0 -> CS=4 (实测20d超额{ex_pct:+.2f}%)'
                    cal_note = '前25%但weight<1.0 CS4'
            elif tier == 'mid':
                new_cs = 4
                note = f'段内25-60%(排名{rank}/{total}) -> CS=4 (实测20d超额{ex_pct:+.2f}%)'
                cal_note = '25-60% CS4'
            else:
                new_cs = 3
                note = f'段内后40%(排名{rank}/{total}) -> CS=3 (实测20d超额{ex_pct:+.2f}%)'
                cal_note = '后40% CS3'

        delta = new_cs - orig
        change = '升级' if delta > 0 else ('降级' if delta < 0 else '保持')
        results.append({
            'layer': layer_id,
            'segment': seg_id,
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
            'cal_note': cal_note,
            'seg_too_small': seg_too_small,
        })
    return results


def main():
    d = json.load(open(MAP_IN))
    hs300 = load_price(HS300, 'date', 'close')
    dates = load_imp5_dates()
    print(f'imp=5 events: {len(dates)}')

    all_codes = sorted({str(s['code']).zfill(6)
                        for _, _, seg in iter_segments(d) for s in seg['stocks']})
    print(f'unique stocks: {len(all_codes)}')

    excess_map = compute_excess_returns(all_codes, dates, hs300)
    h1v3_map = load_h1v3_excess()
    diffs = [abs(excess_map[c][0] - h1v3_map[c]) for c in all_codes
             if excess_map[c][0] is not None and c in h1v3_map]
    if diffs:
        print(f'cross-check vs h1_v3 (hold=20): max abs diff={max(diffs)*100:.3f}% mean={mean(diffs)*100:.4f}%')

    # 计算并写回
    flat = []
    up_t = down_t = keep_t = small_t = 0
    for layer_id, lv in d['layers'].items():
        for seg_id, seg in lv['segments'].items():
            results = assign_seg_cs(layer_id, seg_id, seg, excess_map)
            new_stocks = []
            for r, st in zip(results, seg['stocks']):
                ns = dict(st)
                ns['data_driven_chokepoint_score_v3'] = r['new_cs']
                ns['avg_20d_excess_imp5_v3'] = round(r['excess_20d'], 4) if r['excess_20d'] is not None else None
                ns['ai_revenue_weight_v3'] = r['weight']
                ns['calibration_note_v3'] = r['note']
                ns['n_imp5_events_v3'] = r['n_events']
                new_stocks.append(ns)
            seg['stocks'] = new_stocks
            flat.extend(results)
            for r in results:
                if r['seg_too_small']:
                    small_t += 1
                elif r['change'] == '升级':
                    up_t += 1
                elif r['change'] == '降级':
                    down_t += 1
                else:
                    keep_t += 1

    d['meta']['calibration_v3'] = {
        'method': '数据驱动重打分(全181只): segment内imp5事件后20日hs300超额排名 + ai_revenue_weight硬条件',
        'hold_days': HOLD,
        'imp5_events': len(dates),
        'min_segment_size': MIN_SEG,
        'rules': {
            'new_CS_5': 'segment前25% + ai_revenue_weight>=1.0',
            'new_CS_4': 'segment 25-60%, 或前25%但weight<1.0',
            'new_CS_3': 'segment后40%, 或weight<0.8封顶, 或无价格数据封顶',
            'fallback': f'段内可排名样本<{MIN_SEG}只时保留原始CS(样本不足保留先验)',
        },
        'new_fields': ['data_driven_chokepoint_score_v3', 'avg_20d_excess_imp5_v3',
                       'calibration_note_v3', 'ai_revenue_weight_v3', 'n_imp5_events_v3'],
    }
    json.dump(d, open(MAP_OUT, 'w'), ensure_ascii=False, indent=2)

    write_report(flat, dates, up_t, down_t, keep_t, small_t)
    print_summary(flat, up_t, down_t, keep_t, small_t)
    print(f'\n输出: {MAP_OUT}\n输出: {REPORT}')


def layer_cs_dist(flat):
    by_layer = defaultdict(lambda: defaultdict(int))
    for r in flat:
        by_layer[r['layer']][r['new_cs']] += 1
    return by_layer


def monotonicity(rows):
    by_cs = defaultdict(list)
    for r in rows:
        if r['excess_20d'] is not None:
            by_cs[r['new_cs']].append(r['excess_20d'])
    means = {cs: mean(v) for cs, v in by_cs.items()}
    seq = [means.get(cs) for cs in (5, 4, 3) if cs in means]
    mono = all(seq[i] >= seq[i + 1] for i in range(len(seq) - 1)) if len(seq) >= 2 else None
    return means, by_cs, mono


def write_report(flat, dates, up_t, down_t, keep_t, small_t):
    L = []
    L.append('# CS Recalibration Report v3 (全181只数据驱动校准)\n')
    L.append(f'**事件样本**: importance=5 共 {len(dates)} 个 (2023-2026)\n')
    L.append(f'**持有期**: {HOLD} 交易日 hs300 超额收益 (直连腾讯qfq价格计算, 已与 h1_v3_results 交叉验证)\n')
    L.append('**规则**: 段内前25% + ai_revenue_weight>=1.0 -> CS=5; 25-60% -> CS=4; 后40% -> CS=3; '
             f'weight<0.8 封顶 CS=3; 段内可排名样本<{MIN_SEG} 只保留先验\n')

    L.append('\n## A) 总览\n')
    L.append('| 类别 | 数量 |')
    L.append('|------|------|')
    L.append(f'| 升级 | {up_t} |')
    L.append(f'| 降级 | {down_t} |')
    L.append(f'| 保持 | {keep_t} |')
    L.append(f'| 样本不足(保留先验) | {small_t} |')
    L.append(f'| **合计 entry** | {len(flat)} |')

    L.append('\n## B) 各 Layer 校准后 CS 分布\n')
    L.append('| layer | entry数 | CS5 | CS4 | CS3 | 升级 | 降级 | 保持 | 样本不足 |')
    L.append('|-------|--------|-----|-----|-----|------|------|------|---------|')
    bl = layer_cs_dist(flat)
    for layer_id in sorted(bl.keys()):
        sub = [r for r in flat if r['layer'] == layer_id]
        c5 = bl[layer_id].get(5, 0)
        c4 = bl[layer_id].get(4, 0)
        c3 = bl[layer_id].get(3, 0)
        up = sum(1 for r in sub if not r['seg_too_small'] and r['change'] == '升级')
        dn = sum(1 for r in sub if not r['seg_too_small'] and r['change'] == '降级')
        kp = sum(1 for r in sub if not r['seg_too_small'] and r['change'] == '保持')
        sm = sum(1 for r in sub if r['seg_too_small'])
        tag = ' (NEW)' if layer_id in LAYER_NEW else ' (OLD)'
        L.append(f'| {layer_id}{tag} | {len(sub)} | {c5} | {c4} | {c3} | {up} | {dn} | {kp} | {sm} |')

    L.append('\n## C) 单调性检查 (校准后 new_CS 分组平均 20d 超额)\n')
    L.append('### 全样本\n')
    means, _, mono = monotonicity(flat)
    L.append('| new_CS | n | 平均20d超额 |')
    L.append('|--------|---|-------------|')
    for cs in (5, 4, 3):
        if cs in means:
            n = sum(1 for r in flat if r['new_cs'] == cs and r['excess_20d'] is not None)
            L.append(f'| {cs} | {n} | {means[cs]*100:+.2f}% |')
    L.append(f'\n全样本单调性 (CS5>=CS4>=CS3): **{"成立" if mono else "破裂"}**\n')

    L.append('\n### 按 Layer 单调性\n')
    L.append('| layer | CS5超额 | CS4超额 | CS3超额 | 单调 |')
    L.append('|-------|---------|---------|---------|------|')
    for layer_id in sorted(bl.keys()):
        sub = [r for r in flat if r['layer'] == layer_id]
        m, _, mono_l = monotonicity(sub)
        def fmt(cs):
            return f'{m[cs]*100:+.2f}%' if cs in m else 'n/a'
        verdict = '成立' if mono_l else ('破裂' if mono_l is False else 'n/a(单档)')
        tag = ' (NEW)' if layer_id in LAYER_NEW else ' (OLD)'
        L.append(f'| {layer_id}{tag} | {fmt(5)} | {fmt(4)} | {fmt(3)} | {verdict} |')

    L.append('\n## D) 变化最大 Top10\n')
    changed = sorted([r for r in flat if r['delta'] != 0],
                     key=lambda x: (abs(x['delta']), abs(x['excess_20d'] or 0)), reverse=True)
    L.append('| 代码 | 名称 | layer | segment | 原CS | 新CS | Δ | 实测20d超额 | weight | 说明 |')
    L.append('|------|------|-------|---------|------|------|---|-------------|--------|------|')
    for r in changed[:10]:
        ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
        L.append(f'| {r["code"]} | {r["name"]} | {r["layer"]} | {r["segment"]} | '
                 f'{r["orig_cs"]} | {r["new_cs"]} | {r["delta"]:+d} | {ex} | {r["weight"]:.2f} | {r["cal_note"]} |')

    L.append('\n## E) 段内详细变更\n')
    by_seg = defaultdict(list)
    for r in flat:
        by_seg[(r['layer'], r['segment'])].append(r)
    for (layer_id, seg_id), rs in by_seg.items():
        L.append(f'\n### {layer_id} / {seg_id}\n')
        L.append('| 代码 | 名称 | 原CS | 新CS | Δ | 20d超额 | weight | 说明 |')
        L.append('|------|------|------|------|---|---------|--------|------|')
        for r in sorted(rs, key=lambda x: x['excess_20d'] if x['excess_20d'] is not None else -999, reverse=True):
            ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
            L.append(f'| {r["code"]} | {r["name"]} | {r["orig_cs"]} | {r["new_cs"]} | '
                     f'{r["delta"]:+d} | {ex} | {r["weight"]:.2f} | {r["cal_note"]} |')

    open(REPORT, 'w', encoding='utf-8').write('\n'.join(L))


def print_summary(flat, up_t, down_t, keep_t, small_t):
    print(f'\n=== A) 总览 ===')
    print(f'升级 {up_t} | 降级 {down_t} | 保持 {keep_t} | 样本不足(保留先验) {small_t} | 合计 {len(flat)}')

    print(f'\n=== B) 各 Layer 校准后 CS 分布 ===')
    bl = layer_cs_dist(flat)
    for layer_id in sorted(bl.keys()):
        c5 = bl[layer_id].get(5, 0)
        c4 = bl[layer_id].get(4, 0)
        c3 = bl[layer_id].get(3, 0)
        tag = 'NEW' if layer_id in LAYER_NEW else 'OLD'
        print(f'  {layer_id:18s} [{tag}] CS5={c5} CS4={c4} CS3={c3}')

    print(f'\n=== C) 单调性 (按 layer, 校准后) ===')
    all_ok = True
    for layer_id in sorted(bl.keys()):
        sub = [r for r in flat if r['layer'] == layer_id]
        m, _, mono_l = monotonicity(sub)
        def fmt(cs):
            return f'{m[cs]*100:+.2f}%' if cs in m else 'n/a'
        verdict = '成立' if mono_l else ('破裂' if mono_l is False else 'n/a')
        if mono_l is False:
            all_ok = False
        print(f'  {layer_id:18s} CS5={fmt(5):>8s} CS4={fmt(4):>8s} CS3={fmt(3):>8s} -> {verdict}')
    m_all, _, mono_all = monotonicity(flat)
    print(f'  {"全样本":18s} CS5={m_all.get(5,0)*100:+.2f}% CS4={m_all.get(4,0)*100:+.2f}% CS3={m_all.get(3,0)*100:+.2f}% -> {"成立" if mono_all else "破裂"}')
    print(f'  全 layer 单调性是否全部修复: {"是" if all_ok else "否"}')

    print(f'\n=== D) 变化最大 Top8 ===')
    changed = sorted([r for r in flat if r['delta'] != 0],
                     key=lambda x: (abs(x['delta']), abs(x['excess_20d'] or 0)), reverse=True)
    for r in changed[:8]:
        ex = f'{r["excess_20d"]*100:+.2f}%' if r['excess_20d'] is not None else 'n/a'
        print(f'  {r["code"]} {r["name"]:10s} {r["layer"]:16s}/{r["segment"]:24s} CS {r["orig_cs"]}->{r["new_cs"]} (Δ{r["delta"]:+d}) 20d超额{ex} w={r["weight"]:.2f}')


if __name__ == '__main__':
    main()
