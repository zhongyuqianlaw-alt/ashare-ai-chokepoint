import json
import os
import re
from typing import Optional

DEFAULT_MAP_PATH_V3_CLEAN = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event', 'supply_chain_map_v3_clean.json')
DEFAULT_MAP_PATH_V3_CALIBRATED = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event', 'supply_chain_map_v3_calibrated.json')
DEFAULT_MAP_PATH_V3 = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event', 'supply_chain_map_v3.json')
DEFAULT_MAP_PATH_V2 = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event', 'supply_chain_map_v2.json')
DEFAULT_MAP_PATH_LEGACY = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'data', 'ai_event', 'supply_chain_map.json')
DEFAULT_MAP_PATH = DEFAULT_MAP_PATH_V3_CLEAN

SEGMENT_BOARDS = {
    "CPO/硅光光通信": ["算力概念", "AI芯片", "人工智能"],
    "数据中心液冷": ["算力概念", "人工智能"],
    "边缘AI/AI硬件": ["AI眼镜", "AI手机", "AIPC", "多模态AI", "AI应用"],
    "国产算力/华为昇腾产业链": ["算力概念", "AI芯片", "DeepSeek概念", "人工智能"],
    "AI服务器PCB/CCL/铜箔/IC载板/电子布": ["算力概念", "AI芯片", "人工智能"],
    "A股AI数据中心电源": ["算力概念", "人工智能"],
    "A股人形机器人执行器卡位标的": ["机器人概念", "人形机器人", "机器人执行器"],
    'A股HBM/先进封装"卡位"标的测绘': ["AI芯片", "算力概念", "人工智能"],
}

V3_SEGMENT_BOARDS = {
    "nuclear_baseload": ["算力概念", "人工智能"],
    "gas_turbine": ["算力概念", "人工智能"],
    "uhv_grid": ["算力概念", "人工智能"],
    "energy_storage_ups": ["算力概念", "人工智能"],
    "datacenter_distribution": ["算力概念", "人工智能"],
    "domestic_compute_ascend": ["算力概念", "AI芯片", "DeepSeek概念", "人工智能"],
    "hbm_advanced_packaging": ["AI芯片", "算力概念", "人工智能"],
    "cpo_silicon_photonics": ["算力概念", "AI芯片", "人工智能"],
    "liquid_cooling": ["算力概念", "人工智能"],
    "pcb_ccl_substrate": ["算力概念", "AI芯片", "人工智能"],
    "datacenter_power": ["算力概念", "人工智能"],
    "aidc_operation": ["算力概念", "人工智能"],
    "network_switch": ["算力概念", "AI芯片", "人工智能"],
    "idc_operation": ["算力概念", "人工智能"],
    "aic_compute_rental": ["算力概念", "AI芯片", "人工智能"],
    "ai_server_oem": ["算力概念", "AI芯片", "人工智能"],
    "fiber_cable": ["算力概念", "人工智能"],
    "llm_platform": ["人工智能", "ChatGPT概念", "DeepSeek概念", "AI应用"],
    "training_data": ["人工智能", "AI应用", "DeepSeek概念"],
    "vision_multimodal": ["人工智能", "多模态AI", "AI应用"],
    "edge_ai_devices": ["AI眼镜", "AI手机", "AIPC", "多模态AI", "AI应用"],
    "humanoid_robotics": ["机器人概念", "人形机器人", "机器人执行器"],
    "ai_healthcare": ["人工智能", "AI应用", "医疗器械"],
    "ai_drug_discovery": ["人工智能", "AI应用", "CXO"],
    "autonomous_driving": ["智能驾驶", "无人驾驶", "汽车智能化"],
    "ai_legal_govsaas": ["人工智能", "AI应用"],
    "ai_fin_office_saas": ["人工智能", "AI应用"],
    "industrial_ai_cv": ["人工智能", "AI应用", "工业互联网"],
    "ai_education": ["人工智能", "AI应用", "AI眼镜"],
    "ai_marketing": ["人工智能", "AIGC", "AI应用"],
    "aigc_media": ["AIGC", "人工智能", "AI应用"],
    "ai_smart_terminal": ["AI眼镜", "AI手机", "AIPC", "AR", "VR"],
}

IMPORTANCE_WEIGHT = {5: 2.0, 4: 1.0, 3: 0.5, 2: 0.0, 1: 0.0, 0: 0.0}


def load_supply_chain_map(path: Optional[str] = None) -> dict:
    candidates = [path] if path else [DEFAULT_MAP_PATH_V3_CLEAN, DEFAULT_MAP_PATH_V3_CALIBRATED, DEFAULT_MAP_PATH_V3, DEFAULT_MAP_PATH_V2, DEFAULT_MAP_PATH_LEGACY]
    raw = None
    used = None
    for p in candidates:
        if p and os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            used = p
            break
    if raw is None:
        raise FileNotFoundError(f"supply_chain_map not found in: {candidates}")

    out = {}
    if "layers" in raw:
        for layer_id, layer in raw["layers"].items():
            for seg_key, seg in (layer.get("segments") or {}).items():
                seg_name = seg.get("title", seg_key)
                matched_key = seg_key if seg_key in V3_SEGMENT_BOARDS else _match_segment_key(seg_name)
                for st in seg.get("stocks", []):
                    if not st.get("is_primary", True):
                        continue
                    code = str(st["code"]).zfill(6)
                    if code in out:
                        continue
                    out[code] = {
                        "code": code,
                        "name": st.get("name", ""),
                        "segment": seg_name,
                        "segment_key": matched_key,
                        "layer": layer_id,
                        "sub_link": st.get("sub_link", ""),
                        "chokepoint_score": _effective_cs(st),
                        "final_tradeable": _effective_tradeable(st),
                        "adversarial_verdict": st.get("adversarial_verdict", ""),
                        "ai_revenue_estimate": st.get("ai_revenue_estimate", ""),
                        "key_customers": st.get("key_customers", []),
                        "reason": st.get("reason", ""),
                        "risk": st.get("risk", ""),
                        "verified": bool(st.get("verified", False)),
                    }
    else:
        for seg in raw.get("segments", []):
            seg_name = seg["segment"]
            seg_key = _match_segment_key(seg_name)
            for st in seg.get("stocks", []):
                code = str(st["code"]).zfill(6)
                out[code] = {
                    "code": code,
                    "name": st.get("name", ""),
                    "segment": seg_name,
                    "segment_key": seg_key,
                    "layer": None,
                    "sub_link": st.get("sub_link", ""),
                    "chokepoint_score": _effective_cs(st),
                    "final_tradeable": _effective_tradeable(st),
                    "adversarial_verdict": st.get("adversarial_verdict", ""),
                    "ai_revenue_estimate": st.get("ai_revenue_estimate", ""),
                    "key_customers": st.get("key_customers", []),
                    "reason": st.get("reason", ""),
                    "risk": st.get("risk", ""),
                    "verified": bool(st.get("verified", False)),
                }
    return out


def _match_segment_key(seg_name: str) -> str:
    for key in SEGMENT_BOARDS:
        if seg_name.startswith(key) or key in seg_name:
            return key
    return seg_name


def _effective_cs(st: dict) -> int:
    if st.get("final_chokepoint_score") is not None:
        return int(st["final_chokepoint_score"])
    return int(st.get("chokepoint_score", 0) or 0)


def _effective_tradeable(st: dict) -> bool:
    if "final_tradeable" in st:
        return bool(st["final_tradeable"])
    return True


def parse_ai_revenue_weight(estimate_str: str) -> float:
    if not estimate_str:
        return 0.6
    s = str(estimate_str)
    bonus = 0.2 if "放量" in s else 0.0

    pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", s)]
    has_gt = ">" in s or "超" in s or "以上" in s
    has_lt = "<" in s or "低于" in s or "不到" in s

    pct = None
    if pcts:
        if has_gt and not has_lt:
            pct = max(pcts)
        elif has_lt and not has_gt:
            pct = min(pcts)
        elif len(pcts) >= 2:
            pct = sum(pcts) / len(pcts)
        else:
            pct = pcts[0]

    if pct is None:
        if any(k in s for k in ["主业", "核心", "占比高", "为核心", "占公司总营收"]):
            base = 1.0
        elif any(k in s for k in ["小", "微小", "早期", "前夜", "初期", "尚低", "<5", "个位数"]):
            base = 0.6
        elif any(k in s for k in ["放量", "拐点", "爬坡", "增量"]):
            base = 0.8
        else:
            base = 0.8
        return base + bonus

    if pct > 50:
        base = 1.5
    elif pct >= 20:
        base = 1.0
    elif pct >= 10:
        base = 0.8
    else:
        base = 0.6
    return base + bonus


def compute_stock_score(stock: dict, importance: int, volume_ratio: float) -> dict:
    cs = float(stock.get("chokepoint_score", 0))
    vr_clip = min(max(float(volume_ratio), 0.8), 3.0)
    imp_w = IMPORTANCE_WEIGHT.get(int(importance), 0.0)
    rev_w = parse_ai_revenue_weight(stock.get("ai_revenue_estimate", ""))
    score = cs * vr_clip * imp_w * rev_w
    return {
        "score": round(score, 4),
        "cs": cs,
        "vr_clip": round(vr_clip, 3),
        "imp_w": imp_w,
        "rev_w": round(rev_w, 3),
    }


def _segment_boards(segment_key: str) -> list:
    if segment_key in V3_SEGMENT_BOARDS:
        return V3_SEGMENT_BOARDS[segment_key]
    return SEGMENT_BOARDS.get(segment_key, [])


def _segment_passes(segment_key: str, board_signals: dict, vr_threshold: float = 1.5) -> tuple:
    boards = _segment_boards(segment_key)
    best_vr = 0.0
    best_board = None
    for b in boards:
        sig = board_signals.get(b)
        if not sig:
            continue
        vr = float(sig.get("volume_ratio", 0) or 0)
        if vr > best_vr:
            best_vr = vr
            best_board = b
    return best_vr >= vr_threshold, best_vr, best_board


def rank_supply_chain(event: dict, board_signals: dict, top_n: int = 10,
                      stock_map: Optional[dict] = None,
                      tradeable_only: bool = True) -> list:
    stock_map = stock_map if stock_map is not None else load_supply_chain_map()
    importance = int(event.get("importance", 0))
    if IMPORTANCE_WEIGHT.get(importance, 0.0) <= 0:
        return []

    results = []
    for code, stock in stock_map.items():
        if tradeable_only and not stock.get("final_tradeable", True):
            continue
        if stock["chokepoint_score"] < 4:
            continue
        passed, board_vr, board_name = _segment_passes(stock["segment_key"], board_signals)
        if not passed:
            continue
        br = compute_stock_score(stock, importance, board_vr)
        if br["score"] <= 0:
            continue
        breakdown = {
            **br,
            "board": board_name,
            "board_vr": round(board_vr, 3),
            "segment": stock["segment_key"],
            "layer": stock.get("layer"),
            "sub_link": stock["sub_link"],
            "ai_revenue_estimate": stock["ai_revenue_estimate"],
            "final_tradeable": stock.get("final_tradeable", True),
            "adversarial_verdict": stock.get("adversarial_verdict", ""),
        }
        results.append((code, stock["name"], br["score"], breakdown))

    results.sort(key=lambda x: x[2], reverse=True)
    return results[:top_n]


if __name__ == "__main__":
    sm = load_supply_chain_map()
    tradeable = {c: s for c, s in sm.items() if s.get("final_tradeable", True)}
    cs5 = [s for s in sm.values() if s["chokepoint_score"] == 5]
    cs4 = [s for s in sm.values() if s["chokepoint_score"] == 4]
    cs3 = [s for s in sm.values() if s["chokepoint_score"] == 3]
    print(f"总股票数: {len(sm)}")
    print(f"tradeable 池大小 (final_tradeable=True): {len(tradeable)}")
    from collections import Counter as _C
    print(f"tradeable 按层分布: {dict(sorted(_C(s.get('layer') for s in tradeable.values()).items()))}")
    print(f"CS=5: {len(cs5)} 只")
    print(f"CS=4: {len(cs4)} 只")
    print(f"CS=3: {len(cs3)} 只")
    print(f"CS>=4: {len(cs5) + len(cs4)} 只")

    print("\n--- 示例打分 (importance=5, vr=2.0) ---")
    samples = (cs5 + cs4)[:3]
    for st in samples:
        br = compute_stock_score(st, importance=5, volume_ratio=2.0)
        print(f"{st['code']} {st['name']} | CS={st['chokepoint_score']} | "
              f"rev={st['ai_revenue_estimate'][:30]}")
        print(f"  -> score={br['score']} (cs={br['cs']} × vr={br['vr_clip']} "
              f"× imp={br['imp_w']} × rev={br['rev_w']})")

    print("\n--- 示例 rank_supply_chain ---")
    event = {"importance": 5, "event_type": "research"}
    board_signals = {
        "算力概念": {"volume_ratio": 2.1, "momentum_5d": 0.06, "change_pct": 0.03},
        "AI芯片": {"volume_ratio": 1.8, "momentum_5d": 0.05, "change_pct": 0.025},
        "人工智能": {"volume_ratio": 1.6, "momentum_5d": 0.04, "change_pct": 0.02},
        "机器人概念": {"volume_ratio": 1.9, "momentum_5d": 0.05, "change_pct": 0.03},
        "AI眼镜": {"volume_ratio": 1.7, "momentum_5d": 0.04, "change_pct": 0.025},
    }
    top = rank_supply_chain(event, board_signals, top_n=10, stock_map=sm,
                            tradeable_only=True)
    print(f"top {len(top)} ranked (tradeable_only=True):")
    for code, name, score, bd in top:
        print(f"  {code} {name:10s} score={score:7.3f} L={bd.get('layer')} "
              f"[{bd['segment'][:20]}] board={bd['board']}({bd['board_vr']})")
