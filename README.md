# A-Share AI Chokepoint Strategy

> 事件驱动 + 供应链「咽喉点」(chokepoint) 选股的 A 股 AI 产业链量化研究框架。
> An event-driven, supply-chain *chokepoint* stock-selection framework for the China A-share AI value chain.

把一个海外交易员的「供应链咽喉点」选股思路，**完整移植到 A 股并用历史数据严格验证**，再按黄仁勋 (Jensen Huang) 的「AI 五层蛋糕」框架组织成 181 只覆盖能源→芯片→基建→模型→应用全链条的卡位标的库。

> ⚠️ **本项目仅供研究与教育，不构成投资建议。** 请先阅读 [DISCLAIMER.md](DISCLAIMER.md)。

---

## 起源 / Origin

灵感来自 X 上的交易员 **Serenity** ([@aleabitoreddit](https://x.com/aleabitoreddit))。他用「供应链咽喉点理论」(chokepoint theory) —— *不买英伟达这种显眼大票，而是反向拆解 AI 算力供应链，找被忽视但卡脖子的单一/双寡头供应商，在机构轮动之前埋伏* —— 在 2025–2026 AI 光通信行情中跑出极高的自报回报（$AXTI、$SIVE、$AAOI 等）。

本项目做了三件事：

1. **解构方法论**：拆解他的胜利/失败 call，提炼可复用的决策框架，并批判性审查不可复制的部分（自报无审计、路径依赖、反身性）。
2. **移植到 A 股**：A 股有等价的 chokepoint（云南锗业之于磷化铟、源杰科技之于光芯片 EML、中际旭创之于光模块），测绘出真实卡位标的库。
3. **用历史数据验证**：而不是讲故事。见下「验证结果」。

## 核心方法论 / Methodology

```
AI 事件 (importance=5)  →  板块放量确认 (量比≥1.5)  →  chokepoint 打分排序  →  买卖建议
   event_parser              board_quote                  ranking              notifier
```

三个经过验证的支柱：

| 支柱 | 结论 | 证据 |
|---|---|---|
| **事件重要性阈值** | `importance=5` 才有效，`=4` 全程不显著 | imp5 vs imp4 在 20 日 t 检验 p=0.002, gap +6.89% |
| **放量确认** | 量比是最强单点信号 | 板块量比 >2.0 → 10 日超额 +4.05%，胜率 75% (n=7802) |
| **chokepoint 打分** | 段内卡位强度 × AI 收入占比，数据驱动校准 | 见下 H1 |

### 黄仁勋「AI 五层蛋糕」框架 / Jensen's 5-Layer Cake

标的库按 [NVIDIA 官方的 5 层框架](https://blogs.nvidia.com/blog/ai-5-layer-cake/) (2026-03) 组织，避免只盯硬件的工程师视角偏见：

| Layer | 内容 | 标的数 | H1 验证 (20d hs300 超额) |
|---|---|---|---|
| 1 Energy | 核电 / UHV / 储能 / 数据中心配电 | 23 | +1.96% (慢热) |
| 2 Chips | 算力 / HBM / EDA / 晶圆 / 设备 / 材料 | 38 | **+7.62%** ✓ |
| 3 Infrastructure | CPO / 液冷 / PCB / 电源 / IDC / 交换机 | 63 | **+8.59%** ✓ |
| 4 Models | 大模型 / 训练数据 / 视觉 | 11 | +8.00% ✓ |
| 5 Applications | 医疗 / 制药 / 驾驶 / 工业 / 机器人 / 边缘 | 55 | +7.53% ✓ |

## 验证结果 / Validation (H1)

核心假设 **H1**：*经验证的卡位股，在 importance=5 事件后的涨幅 > 大盘 (hs300)*。

以 hs300 为基准（消除「板块指数包含卡位股自身」的 self-inclusion 偏差）后，**H1 在全部 5 层成立**：

| chokepoint_score | 20 日超额 | 胜率 | p 值 |
|---|---|---|---|
| CS=5 | +16.11% | 66% | <0.001 |
| CS=4 | +8.77% | 65% | <0.001 |
| CS=3 | +5.93% | 62% | <0.001 |

单调性成立（CS5 > CS4 > CS3），且经对抗性验证剔除挂名概念股（如「不用 AI 开发新药」的标的）。完整方法与逐 segment 明细见 [`docs/`](docs/)。

## 目录结构 / Layout

```
strategies/ai_event/
├── main.py                 # CLI 统一入口
├── config.py               # 参数 + .env 加载
├── event_parser.py         # 多源 AI 事件采集 + segment 分类
├── roadmap_signals.py      # 路线图日历 (GTC/HDC/台积电法说 等前瞻信号)
├── board_quote.py          # 板块行情 (腾讯成分股聚合, 绕开东财断流)
├── ranking.py              # chokepoint 综合打分引擎
├── screener.py             # 实时扫描出单
├── backtest.py             # 事件驱动回测 (时序止损止盈)
├── h1_verify*.py           # H1 假设检验 (三版迭代)
├── cs_recalibrate*.py      # chokepoint_score 数据驱动校准
├── recommendation_tracker.py  # 推荐跟踪日志 (模拟交易)
├── monthly_summary.py      # 月度复盘
├── strategy_review.py      # 季度复盘
├── notifier.py             # PushPlus 微信推送
└── stock_collector*.py     # 腾讯/新浪 K 线采集

data/ai_event/
├── supply_chain_map_v3_clean.json  # ★ 核心：181 只 5 层卡位标的库
├── events.csv                       # AI 事件时间线
├── board_constituents.json          # 板块成分股
├── board_history/                   # 板块指数 K 线 (回测基准)
└── stock_prices/                    # 个股 K 线 (运行 collect 自动生成)

docs/                                # 验证报告与方法论
```

## 快速开始 / Quick Start

```bash
# 1. 依赖
pip3 install -r requirements.txt

# 2. 配置 (可选, 用于微信推送)
cp .env.example .env   # 填入 PUSHPLUS_TOKEN

# 3. 采集个股 K 线 (标的库已含, 仅需补价格)
python3 strategies/ai_event/stock_collector_v3.py

# 4. 跑回测确认信号
python3 strategies/ai_event/backtest.py

# 5. 复现 H1 验证
python3 strategies/ai_event/h1_verify_v3.py

# 6. 扫描当前机会
python3 strategies/ai_event/main.py scan 7
```

### CLI 命令

| 命令 | 作用 |
|---|---|
| `main.py collect` | 采集历史数据 |
| `main.py backtest` | 运行回测 |
| `main.py scan [N]` | 扫描未来 N 天机会 |
| `main.py notify [N]` | 扫描并推送微信 |
| `main.py monthly [YYYY-MM]` | 月度复盘 |
| `main.py review` | 季度复盘 |

每日自动推送（买入/持仓观察/卖出/板块状态/路线图预警）部署见 [`strategies/ai_event/README_DEPLOY.md`](strategies/ai_event/README_DEPLOY.md) + `crontab.example`。

## 网络说明 / Networking

A 股金融 API 优先级：**腾讯行情 → 新浪 → akshare**。东财在部分环境有 TLS 握手问题，板块行情已改用腾讯成分股聚合绕开。如本机有代理，代码已 `session.trust_env = False` 直连。

## 致谢 / Acknowledgements

- **Serenity** ([@aleabitoreddit](https://x.com/aleabitoreddit)) — chokepoint 方法论灵感来源
- **Jensen Huang / NVIDIA** — [AI 5-Layer Cake](https://blogs.nvidia.com/blog/ai-5-layer-cake/) 框架
- **[akshare](https://github.com/akfamily/akshare)** — A 股数据接口

## License

[MIT](LICENSE) · 研究教育用途 · 使用前必读 [免责声明](DISCLAIMER.md)
