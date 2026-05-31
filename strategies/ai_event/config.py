"""配置文件 - AI事件驱动策略"""
import os

# 数据目录
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_env(env_path):
    """轻量 .env 加载（无第三方依赖）；.env 值优先于继承的空环境变量"""
    if not os.path.exists(env_path):
        return
    with open(env_path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if " #" in v:
                v = v.split(" #", 1)[0].rstrip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if os.environ.get(k, "") == "":
                os.environ[k] = v


_load_env(os.path.join(PROJECT_ROOT, ".env"))
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "ai_event")
os.makedirs(DATA_DIR, exist_ok=True)

BOARD_HISTORY_DIR = os.path.join(DATA_DIR, "board_history")
os.makedirs(BOARD_HISTORY_DIR, exist_ok=True)

STOCK_PRICES_DIR = os.path.join(DATA_DIR, "stock_prices")
os.makedirs(STOCK_PRICES_DIR, exist_ok=True)

EVENTS_FILE = os.path.join(DATA_DIR, "events.csv")
CLEAN_DATA_FILE = os.path.join(DATA_DIR, "clean_data.csv")
BACKTEST_REPORT_FILE = os.path.join(DATA_DIR, "backtest_report.txt")
SUPPLY_CHAIN_MAP_FILE = os.path.join(DATA_DIR, "supply_chain_map.json")

# Weekly Report 数据路径（可选的外部 AI 新闻周报源；留空则跳过该信号源）
WEEKLY_REPORT_DIR = os.getenv("WEEKLY_REPORT_DIR", "")
WEEKLY_REPORT_OUTPUT = os.path.join(WEEKLY_REPORT_DIR, "data", "output")
WEEKLY_REPORT_HISTORY = os.path.join(WEEKLY_REPORT_DIR, "data", "history.json")

# AI概念板块 → 事件类型映射
# 注: "人工智能"主板块 n=15 excess +0.01% 为噪声桶, industry/policy 不回退
BOARD_MAPPING = {
    "llm": ["人工智能", "ChatGPT概念", "AIGC概念", "AI智能体"],
    "multimodal": ["多模态AI", "AI眼镜"],
    "product": ["AI应用", "AI手机", "AIPC"],
    "research": ["AI芯片", "算力概念"],
    "open_source": ["DeepSeek概念", "智谱AI"],
    "robotics": ["机器人概念", "人形机器人", "机器人执行器"],
    "industry": ["AIGC概念", "AI应用", "算力概念"],
    "policy": ["AIGC概念", "AI应用"],
}

# 所有需要跟踪的板块（去重）
ALL_BOARDS = sorted(set(b for boards in BOARD_MAPPING.values() for b in boards))

# 数据采集参数
COLLECT_START_DATE = "20230101"
COLLECT_END_DATE = "20261231"

# 信号参数
MIN_EVENT_IMPORTANCE = 5              # 验证: importance=4 全程不显著, 上调到 5
BOARD_VOLUME_RATIO = 1.5              # 放量确认倍数(与 screener 统一)
MOMENTUM_DAYS = 5                     # 动量计算天数
VOLUME_MA_DAYS = 20                   # 成交量均线天数

# 供应链筛选
MIN_CHOKEPOINT_SCORE = 4              # CS>=4 入场池 (67 只)
IMPORTANCE_WEIGHTS = {5: 2.0, 4: 1.0, 3: 0.5}
AI_REVENUE_WEIGHTS = {">50%": 1.5, "20-50%": 1.0, "10-20%": 0.8, "<10%": 0.6}

# 风控参数
STOP_LOSS = -0.08
TAKE_PROFIT = 0.20
HOLD_DAYS = [5, 10, 20]              # 回测持有期 (时序触发, 非事后截断)

# 未使用参数 (保留备查)
# BOARD_EXCESS_RETURN_THRESHOLD = 2.0  # 旧板块择时阈值, 新策略改用 chokepoint × vol_ratio 排序
# MAX_POSITIONS = 5                    # 仓位由 chokepoint_score 排序决定, 不固定上限
# POSITION_SIZE = 0.10                 # 等权或按 score 加权, 由 screener 决定

# 微信推送
PUSHPLUS_TOKEN = os.getenv("PUSHPLUS_TOKEN", "")
