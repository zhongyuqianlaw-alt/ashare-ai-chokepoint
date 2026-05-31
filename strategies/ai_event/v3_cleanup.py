import csv
import json
import os
import re
from collections import defaultdict
from statistics import mean

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event')
MAP_IN = f'{ROOT}/supply_chain_map_v3_calibrated.json'
MAP_OUT = f'{ROOT}/supply_chain_map_v3_clean.json'
REPORT = f'{ROOT}/v3_cleanup_report.md'

HOLD = 20
MIN_SEG = 3

# 按 (layer, segment, code) 精确移除错配实例。珠海冠宇在 edge_ai_devices 是合理端侧电池, 保留。
REMOVE = {
    ('1_energy', 'gas_turbine', '688772'):
        '珠海冠宇 消费锂电池厂, 错配到 1_energy/gas_turbine 燃机叶片段',
    ('1_energy', 'datacenter_distribution', '688617'):
        '惠泰医疗 医疗器械(电生理/血管介入), 错配到 1_energy/datacenter_distribution 配电段',
}

# (code, name) -> (final_cs, verdict, reason)。瑞芯微数据带错码688041, 按名匹配。
VERDICTS = {
    ('601985', '中国核电'): (3, 'demoted', 'AI直供无实质进展, 仅试点'),
    ('601611', '中国核建'): (3, 'demoted', 'AI收入<3%, 间接受益'),
    ('000400', '许继电气'): (3, 'demoted', '直流输电仅6.8%且同比-29.5%, JSON夸大约5倍'),
    ('600406', '国电南瑞'): (4, 'partial', '年报无数据中心独立分部, 电网调度间接受益'),
    ('300274', '阳光电源'): (4, 'partial', 'AIDC电源产品2026才发布, 当前主业为光伏逆变/储能'),
    ('002518', '科士达'): (5, 'confirmed', '数据中心业务实测占59.4%, 原CS4反而低估, 上调CS5'),
    ('300229', '拓尔思'): (3, 'demoted', '2025营收-34%, 亏损扩大'),
    ('601360', '三六零'): (3, 'demoted', 'AI安全实际占19%<30%阈值'),
    ('688088', '虹软科技'): (3, 'demoted', '主体是见顶的手机CV, 错配到models层'),
    ('000681', '视觉中国'): (3, 'demoted', '图片版权主业, AI收入占比低'),
    ('002230', '科大讯飞'): (4, 'confirmed', 'L4唯一硬标的, AI即主营本体, 维持高CS'),
    ('688787', '海天瑞声'): (4, 'partial', 'AI训练数据主业, weight高但段内排名靠后'),
    ('603259', '药明康德'): (3, 'demoted', '管理层明说不用AI开发新药, AI收入=0, 剥离AI标签'),
    ('688246', '嘉和美康'): (3, 'demoted', 'EMR市占仅15-17%, 2025营收-31%亏损'),
    ('688271', '联影医疗'): (3, 'demoted', 'AI无独立收入, GE/飞利浦/西门子4家竞争'),
    ('002415', '海康威视'): (3, 'demoted', 'AI占40%自报不可核验, 主业停滞'),
    ('688777', '中控技术'): (3, 'demoted', '工业AI收入<2%'),
    ('300496', '中科创达'): (3, 'demoted', '智驾增速仅7.85%'),
    ('002920', '德赛西威'): (4, 'confirmed', 'AI收入最实但非单一垄断'),
    ('瑞芯微_keep', '瑞芯微'): (5, 'confirmed', 'AI即主营本体, 端侧AI最硬, 维持CS5'),
}

# Layer 实盘白名单 (按 (code,name) 或 名称)
L1_TRADEABLE = {('002518', '科士达'), ('300750', '宁德时代'), ('600875', '东方电气')}
L4_TRADEABLE_NAMES = {'科大讯飞'}  # 002230

# 常识错配扫描: 行业关键词 vs layer 是否相容
SUSPECT_RULES = [
    ('医疗', '医药', '制药', '医械', '康德', '美康', '联影', '迪西', '凯莱英', '泓博', '万东', '卫宁', '东软', '创业慧康', '思创医惠'),
]
MED_KW = ('医疗', '医药', '制药', '康德', '美康', '联影', '迪西', '凯莱英', '泓博', '万东')
ENERGY_OK_KW = ()


def vkey(code, name):
    if name == '瑞芯微':
        return ('瑞芯微_keep', '瑞芯微')
    return (str(code).zfill(6), name)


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
    weight = (pct / 100.0 * discount) / 0.5
    return round(weight, 3)


def recalc_segment(seg, weight_floor):
    enriched = []
    for s in seg['stocks']:
        excess = s.get('avg_20d_excess_imp5_v3')
        w = s.get('ai_revenue_weight_v3')
        if w is None:
            w = parse_ai_revenue_weight(s.get('ai_revenue_estimate', ''))
        enriched.append({'s': s, 'code': str(s['code']).zfill(6),
                         'excess': excess, 'w': w})

    rankable = [e for e in enriched if e['excess'] is not None]
    too_small = len(rankable) < MIN_SEG
    rank_map = {}
    if not too_small:
        rankable.sort(key=lambda x: x['excess'], reverse=True)
        total = len(rankable)
        p25 = max(1, int(total * 0.25))
        p60 = max(p25 + 1, int(total * 0.60))
        for i, e in enumerate(rankable):
            tier = 'top25' if i < p25 else ('mid' if i < p60 else 'bot40')
            rank_map[e['code']] = (tier, i + 1, total)

    out = {}
    for e in enriched:
        s = e['s']
        orig = int(s['chokepoint_score'])
        w = e['w']
        excess = e['excess']
        if too_small:
            out[e['code']] = (orig, f'段内可排名<{MIN_SEG}, 保留先验CS={orig}')
        elif excess is None:
            out[e['code']] = (min(orig, 3), '无价格数据封顶CS3')
        else:
            tier, rank, total = rank_map[e['code']]
            exp = excess * 100
            if w < weight_floor:
                out[e['code']] = (3, f'weight={w:.2f}<{weight_floor}地板 封顶CS3 (段内{rank}/{total})')
            elif tier == 'top25':
                if w >= 1.0:
                    out[e['code']] = (5, f'前25%({rank}/{total})+weight>=1.0 CS5')
                else:
                    out[e['code']] = (4, f'前25%({rank}/{total})但weight<1.0 CS4')
            elif tier == 'mid':
                out[e['code']] = (4, f'25-60%({rank}/{total}) CS4')
            else:
                out[e['code']] = (3, f'后40%({rank}/{total}) CS3')
    return out


def monotonicity(rows, cs_field):
    by_cs = defaultdict(list)
    for r in rows:
        ex = r.get('avg_20d_excess_imp5_v3')
        if ex is not None:
            by_cs[r[cs_field]].append(ex)
    means = {cs: mean(v) for cs, v in by_cs.items()}
    seq = [means[cs] for cs in (5, 4, 3) if cs in means]
    mono = all(seq[i] >= seq[i + 1] for i in range(len(seq) - 1)) if len(seq) >= 2 else None
    return means, mono


def scan_suspects(d):
    suspects = []
    # code collision
    suspects.append({
        'code': '688041', 'name': '瑞芯微/海光信息',
        'where': '2_chips/domestic_compute_ascend(海光信息) + 5_applications/edge_ai_devices(瑞芯微)',
        'issue': '代码冲突: 688041 实为海光信息(Hygon); 瑞芯微真实代码应为603893(Rockchip)。'
                 '5_applications 的"瑞芯微"条目挂了错误代码688041, 会与海光信息价格数据串台。建议改码603893。'})
    # medical/consumer/auto in non-app layers
    med = ('医疗', '医药', '制药', '康德', '美康', '联影', '迪西', '凯莱英', '泓博', '万东',
           '卫宁', '东软', '慧康', '医惠')
    for lid, lv in d['layers'].items():
        for sid, seg in lv['segments'].items():
            for s in seg['stocks']:
                c = str(s['code']).zfill(6)
                nm = s['name']
                if (lid, sid, c) in REMOVE:
                    continue
                if lid in ('1_energy', '2_chips', '3_infrastructure', '4_models'):
                    if any(k in nm for k in med):
                        suspects.append({'code': c, 'name': nm, 'where': f'{lid}/{sid}',
                                         'issue': '医疗/医药名称出现在非应用层, 疑似错配'})
    # 珠海冠宇 edge 实例: 保留但提示存疑
    suspects.append({
        'code': '688772', 'name': '珠海冠宇',
        'where': '5_applications/edge_ai_devices',
        'issue': '消费锂电池厂。能源层(gas_turbine)实例已移除; 此处描述为钢壳/AI眼镜电池, '
                 '勉强可作端侧电池增量但AI占比<10%且2025刚量产, 保留待查, 建议人工确认是否够格。'})
    return suspects


def main():
    d = json.load(open(MAP_IN))

    removed = []
    recal_l4 = {}
    for lid, lv in d['layers'].items():
        if lid == '4_models':
            for sid, seg in lv['segments'].items():
                recal_l4[sid] = recalc_segment(seg, weight_floor=0.5)

    verdict_applied = []
    tradeable_rows = []
    flat = []

    for lid, lv in d['layers'].items():
        for sid, seg in lv['segments'].items():
            kept = []
            for s in seg['stocks']:
                c = str(s['code']).zfill(6)
                nm = s['name']
                if (lid, sid, c) in REMOVE:
                    removed.append({'code': c, 'name': nm, 'layer': lid, 'segment': sid,
                                    'reason': REMOVE[(lid, sid, c)]})
                    continue

                base_v3 = s.get('data_driven_chokepoint_score_v3')
                vk = vkey(c, nm)
                orig_cs = s.get('original_chokepoint_score', s.get('chokepoint_score'))
                if vk in VERDICTS:
                    final_cs, verdict, reason = VERDICTS[vk]
                    s['final_chokepoint_score'] = final_cs
                    s['adversarial_verdict'] = verdict
                    s['verdict_reason'] = reason
                    verdict_applied.append({'code': c, 'name': nm, 'layer': lid,
                                            'orig': orig_cs, 'base': base_v3, 'final': final_cs,
                                            'verdict': verdict, 'reason': reason})
                else:
                    if lid == '4_models':
                        l4_cs, l4_note = recal_l4[sid][c]
                        s['data_driven_chokepoint_score_v3_l4floor05'] = l4_cs
                        s['calibration_note_l4floor05'] = l4_note
                        s['final_chokepoint_score'] = l4_cs
                        s['adversarial_verdict'] = 'confirmed'
                        s['verdict_reason'] = f'未点名, 采用L4 weight地板0.5重校准: {l4_note}'
                    else:
                        s['final_chokepoint_score'] = base_v3
                        s['adversarial_verdict'] = 'confirmed'
                        s['verdict_reason'] = '未点名, 沿用 data_driven_chokepoint_score_v3'

                # tradeable
                tradeable = False
                fcs = s['final_chokepoint_score']
                av = s['adversarial_verdict']
                if lid in ('2_chips', '3_infrastructure'):
                    tradeable = True
                elif lid == '5_applications':
                    tradeable = (fcs is not None and fcs >= 4 and av in ('confirmed', 'partial'))
                elif lid == '4_models':
                    tradeable = (nm in L4_TRADEABLE_NAMES)
                elif lid == '1_energy':
                    tradeable = ((c, nm) in L1_TRADEABLE)
                s['final_tradeable'] = tradeable
                if tradeable:
                    tradeable_rows.append({'code': c, 'name': nm, 'layer': lid,
                                           'segment': sid, 'final_cs': fcs})
                flat.append({'layer': lid, 'segment': sid, 'code': c, 'name': nm,
                             'final_chokepoint_score': fcs,
                             'avg_20d_excess_imp5_v3': s.get('avg_20d_excess_imp5_v3')})
                kept.append(s)
            seg['stocks'] = kept

    suspects = scan_suspects(d)

    # L4 单调性: 重校准前(v3) vs 放宽后(final)
    l4_flat = [r for r in flat if r['layer'] == '4_models']
    # before: data_driven_chokepoint_score_v3 from original map
    d_orig = json.load(open(MAP_IN))
    l4_before = []
    for sid, seg in d_orig['layers']['4_models']['segments'].items():
        for s in seg['stocks']:
            l4_before.append({'data_driven_chokepoint_score_v3': s.get('data_driven_chokepoint_score_v3'),
                              'avg_20d_excess_imp5_v3': s.get('avg_20d_excess_imp5_v3')})
    m_before, mono_before = monotonicity(l4_before, 'data_driven_chokepoint_score_v3')
    # after: final (named verdicts + floor0.5 recal mixed) — also pure floor0.5 view
    l4_pure = []
    for lid, lv in d['layers'].items():
        if lid != '4_models':
            continue
        for sid, seg in lv['segments'].items():
            cs_map = recal_l4[sid]
            for s in seg['stocks']:
                c = str(s['code']).zfill(6)
                l4_pure.append({'cs': cs_map[c][0],
                                'avg_20d_excess_imp5_v3': s.get('avg_20d_excess_imp5_v3')})
    m_pure, mono_pure = monotonicity(l4_pure, 'cs')
    m_final, mono_final = monotonicity(l4_flat, 'final_chokepoint_score')

    d['meta']['v3_cleanup'] = {
        'source': 'supply_chain_map_v3_calibrated.json',
        'removed': len(removed),
        'verdicts_applied': len(verdict_applied),
        'tradeable_true': len(tradeable_rows),
        'l4_weight_floor': 0.5,
        'new_fields': ['final_chokepoint_score', 'adversarial_verdict', 'verdict_reason',
                       'final_tradeable', 'data_driven_chokepoint_score_v3_l4floor05'],
        'note': '对抗性验证后实盘版。final_chokepoint_score 为最终采用分; 原 v3 字段保留不动。',
    }
    json.dump(d, open(MAP_OUT, 'w'), ensure_ascii=False, indent=2)

    write_report(removed, verdict_applied, tradeable_rows, suspects,
                 (m_before, mono_before), (m_pure, mono_pure), (m_final, mono_final))
    print_summary(removed, verdict_applied, tradeable_rows, suspects,
                  mono_before, mono_pure, mono_final, m_before, m_pure, m_final)


def fmt_means(m):
    return ' '.join(f'CS{cs}={m[cs]*100:+.2f}%' for cs in (5, 4, 3) if cs in m)


def write_report(removed, verdicts, tradeable, suspects, before, pure, final):
    m_before, mono_before = before
    m_pure, mono_pure = pure
    m_final, mono_final = final
    L = ['# v3 数据治理报告 (对抗性验证实盘版)\n']
    L.append('源: supply_chain_map_v3_calibrated.json -> supply_chain_map_v3_clean.json\n')

    L.append('\n## A) 移除清单 (代码-段位硬伤)\n')
    L.append('| 代码 | 名称 | layer | segment | 原因 |')
    L.append('|------|------|-------|---------|------|')
    for r in removed:
        L.append(f'| {r["code"]} | {r["name"]} | {r["layer"]} | {r["segment"]} | {r["reason"]} |')
    L.append(f'\n移除共 **{len(removed)}** 条记录\n')

    L.append('\n## B) 对抗性降级/上调清单\n')
    L.append('原始分=分析师先验CS; v3基准=数据驱动校准分; final=对抗性验证终值\n')
    L.append('| 代码 | 名称 | layer | 原始CS | v3基准 | final | verdict | 理由 |')
    L.append('|------|------|-------|-------|-------|-------|---------|------|')
    for r in sorted(verdicts, key=lambda x: (x['layer'], x['code'])):
        L.append(f'| {r["code"]} | {r["name"]} | {r["layer"]} | {r["orig"]} | {r["base"]} | '
                 f'{r["final"]} | {r["verdict"]} | {r["reason"]} |')
    by_v = defaultdict(int)
    for r in verdicts:
        by_v[r['verdict']] += 1
    n_dem_o = sum(1 for r in verdicts if r['final'] < (r['orig'] or 0))
    n_up_o = sum(1 for r in verdicts if r['final'] > (r['orig'] or 0))
    n_same_o = sum(1 for r in verdicts if r['final'] == (r['orig'] or 0))
    L.append(f'\n按 verdict 标签: demoted {by_v["demoted"]} | partial {by_v["partial"]} | '
             f'confirmed {by_v["confirmed"]}\n')
    L.append(f'\n相对**原始分析师CS**方向: 降级 {n_dem_o} | 上调 {n_up_o} | 维持 {n_same_o} '
             f'(点名共 {len(verdicts)} 只)\n')

    L.append('\n## C) Tradeable 实盘白名单统计\n')
    by_layer = defaultdict(list)
    for r in tradeable:
        by_layer[r['layer']].append(r)
    L.append('| layer | tradeable数 |')
    L.append('|-------|------------|')
    for lid in sorted(by_layer.keys()):
        L.append(f'| {lid} | {len(by_layer[lid])} |')
    L.append(f'| **合计** | **{len(tradeable)}** |')
    L.append('\n### 各层明细\n')
    for lid in sorted(by_layer.keys()):
        L.append(f'\n**{lid}** ({len(by_layer[lid])} 只):\n')
        L.append('| 代码 | 名称 | segment | final CS |')
        L.append('|------|------|---------|---------|')
        for r in sorted(by_layer[lid], key=lambda x: (-(x['final_cs'] or 0), x['code'])):
            L.append(f'| {r["code"]} | {r["name"]} | {r["segment"]} | {r["final_cs"]} |')

    L.append('\n## D) Layer 4 weight 地板 0.8->0.5 单调性\n')
    L.append('| 视角 | CS分组平均20d超额 | 单调(CS5>=CS4>=CS3) |')
    L.append('|------|-------------------|---------------------|')
    L.append(f'| 放宽前 (v3 地板0.8) | {fmt_means(m_before)} | {verdict_str(mono_before)} |')
    L.append(f'| 纯地板0.5重校准 | {fmt_means(m_pure)} | {verdict_str(mono_pure)} |')
    L.append(f'| final (地板0.5+点名verdict) | {fmt_means(m_final)} | {verdict_str(mono_final)} |')
    L.append(f'\n结论: L4 weight 放宽后单调性 **{"已修复" if mono_pure else "仍破裂"}** '
             f'(纯地板0.5视角)\n')

    L.append('\n## E) 可疑错配待查项 (列出不自动删)\n')
    L.append('| 代码 | 名称 | 位置 | 问题 |')
    L.append('|------|------|------|------|')
    for s in suspects:
        L.append(f'| {s["code"]} | {s["name"]} | {s["where"]} | {s["issue"]} |')
    L.append(f'\n可疑共 **{len(suspects)}** 项\n')

    open(REPORT, 'w', encoding='utf-8').write('\n'.join(L))


def verdict_str(m):
    return '成立' if m else ('破裂' if m is False else 'n/a')


def print_summary(removed, verdicts, tradeable, suspects,
                  mono_before, mono_pure, mono_final, m_before, m_pure, m_final):
    print('=== A) 移除 ===')
    for r in removed:
        print(f'  {r["code"]} {r["name"]} @ {r["layer"]}/{r["segment"]}')
    print(f'  共 {len(removed)} 条')

    by_v = defaultdict(int)
    for r in verdicts:
        by_v[r['verdict']] += 1
    n_dem = sum(1 for r in verdicts if r['final'] < (r['orig'] or 0))
    n_up = sum(1 for r in verdicts if r['final'] > (r['orig'] or 0))
    n_same = sum(1 for r in verdicts if r['final'] == (r['orig'] or 0))
    print(f'\n=== B) 点名 {len(verdicts)} 只 ===')
    print(f'  verdict标签: demoted {by_v["demoted"]} | partial {by_v["partial"]} | confirmed {by_v["confirmed"]}')
    print(f'  相对原始分析师CS: 降级 {n_dem} | 上调 {n_up} | 维持 {n_same}')

    by_layer = defaultdict(int)
    for r in tradeable:
        by_layer[r['layer']] += 1
    print(f'\n=== C) tradeable=true 共 {len(tradeable)} ===')
    for lid in sorted(by_layer.keys()):
        print(f'  {lid}: {by_layer[lid]}')

    print(f'\n=== D) L4 单调性 ===')
    print(f'  放宽前(0.8): {fmt_means(m_before)} -> {verdict_str(mono_before)}')
    print(f'  纯地板0.5:  {fmt_means(m_pure)} -> {verdict_str(mono_pure)}')
    print(f'  final:      {fmt_means(m_final)} -> {verdict_str(mono_final)}')

    print(f'\n=== E) 可疑错配 {len(suspects)} 项 ===')
    for s in suspects:
        print(f'  {s["code"]} {s["name"]} @ {s["where"]}: {s["issue"][:50]}')

    print(f'\n输出: {MAP_OUT}')
    print(f'输出: {REPORT}')


if __name__ == '__main__':
    main()
