# AI 事件驱动策略 — 上线操作手册

本文档为 `ai_event` 策略的生产部署手册。完整端到端链路已验证通过（见文末验证记录）。

---

## 1. 环境要求

- 解释器：**`python3`**（系统自带 3.9，crontab 中已硬编码绝对路径，避免 PATH 问题）
- 依赖包（均已安装，勿重复安装）：

  | 包 | 已验证版本 | 用途 |
  |---|---|---|
  | pandas | 2.3.3 | 数据处理 |
  | requests | 已装 | 行情/新闻拉取（`trust_env=False` 绕过 Clash 代理） |
  | tabulate | 0.9.0 | 月报/季报 `to_markdown` 表格 |
  | akshare | 1.18.35 | 板块行情最后 fallback（东财） |

- 缺包时安装（阿里云镜像，勿用清华源——Clash 代理下超时）：

  ```bash
  python3 -m pip install -i https://mirrors.aliyun.com/pypi/simple/ pandas requests tabulate akshare
  ```

- 网络：本机 Clash 代理 (127.0.0.1:7890)。所有金融 API 调用已在代码内 `session.trust_env = False` 直连，akshare 调用前清除 `*proxy*` 环境变量。**无需** 额外配置。

---

## 2. 数据文件依赖

全部位于 `<REPO_DIR>/data/ai_event/`：

| 文件/目录 | 当前规模 | 作用 | 缺失后果 |
|---|---|---|---|
| `supply_chain_map_v3_clean.json` | 5 层 / 37 段 / 180 代码 | **核心**：实盘选股池（对抗性验证后版本，含 `final_chokepoint_score` / `final_tradeable`） | ranking 自动回退到 calibrated→v3→v2→legacy |
| `board_constituents.json` | 16 板块成分股 | 板块行情成分股聚合（腾讯/新浪报价等权） | 板块行情断流 → notify 出 0 买入 |
| `board_history/*.csv` | 17 个 | 板块量比 / 5 日动量计算 | 量比=0 → 无法通过放量确认 |
| `stock_prices/*.csv` | 181 个 | 持仓收益跟踪 / 回测 | 持仓评估收益显示 0 |
| `events.csv` | — | 历史事件时间线 | scan 退化为仅实时事件 |
| `recommendations_log.csv` | — | 推荐跟踪台账（notify 自动追加，monthly/review 读取） | 首次运行自动创建 |

> **加载优先级**（`ranking.load_supply_chain_map`）：
> `clean → calibrated → v3 → v2 → legacy`。生产应始终以 `*_clean.json` 为准。

---

## 3. CLI 命令说明

入口：`python3 <REPO_DIR>/strategies/ai_event/main.py <cmd>`

| 命令 | 说明 | 生产调度 |
|---|---|---|
| `collect` | 采集板块历史数据 + 成分股（重建 `board_history/` `board_constituents.json`） | 可选，周日维护 |
| `build` | 构建事件时间线 + 清洁数据集（`events.csv` / `clean_data.csv`） | 可选，周日维护 |
| `backtest` | 运行事件驱动回测（人工分析用） | 手动 |
| `scan [N]` | 扫描近 N 天事件机会（默认 14），仅终端输出，**人工实盘前核验用** | 手动 |
| `notify [N]` | 扫描 + 评估持仓 + 推送 PushPlus 日报（默认 14 天） | **交易日 16:30** |
| `monthly [YYYY-MM]` | 生成上月（或指定月）复盘 → `monthly_reports/<月>.md` | **每月 1 日 09:00** |
| `review` | 生成季度复盘 → `quarterly_review.md` | **季度首月 1 日 10:00** |

调度链路只依赖 `notify` / `monthly` / `review` 三条；`collect` / `build` 为可选维护任务。

### 选股门槛（生产硬约束，已验证）

`notify` / `scan` 只输出满足全部条件的标的：
1. `final_tradeable == True`（对抗性验证后剔除挂名/错配股）
2. `final_chokepoint_score >= 4`（CS<4 全部过滤）
3. 事件 `importance == 5`（importance≤4 全程不显著，不触发）
4. 所属 segment 至少一个映射板块 `volume_ratio >= 1.5`（放量确认）

降级为 CS=3 + 非 tradeable 的股票（中国核电、许继电气、拓尔思、药明康德、海康威视、中控技术、中科创达等）以及错配剔除股（珠海冠宇 Layer1 燃机段、惠泰医疗）**不会**出现在推送中。Layer4 仅 002230 科大讯飞（CS=4 tradeable）、Layer5 仅 688041 瑞芯微（CS=5）等硬标的保留。

---

## 4. PushPlus Token 配置

- 读取位置：`config.PUSHPLUS_TOKEN = os.getenv("PUSHPLUS_TOKEN", "")`
- 实际来源：项目根 **`<REPO_DIR>/.env`**（config.py 启动时自动轻量加载，`.env` 值优先于空环境变量）
- `.env` 格式（**勿提交 git**，已是 600 权限）：

  ```
  PUSHPLUS_TOKEN=你的32位token
  ```

- 当前状态：已配置（32 位）。
- 未配置时：notify 不报错，降级为仅终端打印日报内容。
- **演练不真推**：命令前加 `DRY_RUN=1`，例如 `DRY_RUN=1 python3 main.py notify`，跳过 HTTP 推送只打印组装好的 markdown。

---

## 5. crontab 安装步骤

1. 确认日志目录存在（已创建）：

   ```bash
   mkdir -p <REPO_DIR>/strategies/ai_event/logs
   ```

2. 安装方式二选一：

   - **整表覆盖**（当前无其他 cron 任务时）：

     ```bash
     crontab <REPO_DIR>/strategies/ai_event/crontab.example
     ```

   - **追加粘贴**（已有其他任务时）：执行 `crontab -e`，把 `crontab.example` 的 `CRON_TZ` / 变量定义 / 三条任务行复制进去。

3. 校验：

   ```bash
   crontab -l
   ```

4. crontab 内容（`crontab.example`）：

   ```cron
   CRON_TZ=Asia/Shanghai
   PYTHON=python3
   AI_EVENT_DIR=<REPO_DIR>/strategies/ai_event
   LOG_DIR=<REPO_DIR>/strategies/ai_event/logs

   # 每个交易日 16:30 推日报 (周一至周五)
   30 16 * * 1-5 $PYTHON $AI_EVENT_DIR/main.py notify >> $LOG_DIR/notify.log 2>&1
   # 每月 1 日 09:00 推上月复盘
   0 9 1 * * $PYTHON $AI_EVENT_DIR/main.py monthly >> $LOG_DIR/monthly.log 2>&1
   # 每季度首月 (1/4/7/10) 1 日 10:00 推季度复盘
   0 10 1 1,4,7,10 * $PYTHON $AI_EVENT_DIR/main.py review >> $LOG_DIR/review.log 2>&1
   ```

> **时区**：`CRON_TZ=Asia/Shanghai` 已写在表头，确保 16:30 为北京时间收盘后半小时。
> **周末/假日**：`1-5` 仅过滤周末。法定节假日 A 股休市，notify 会因无 importance=5 事件或板块量比不足而自然出 0 买入，无需额外日历过滤；如需精确停推可在脚本内接入交易日历。
> **变量展开**：macOS/vixie-cron 通过 `/bin/sh -c` 执行命令行，`$PYTHON` 等表头变量会被正确展开。

---

## 6. 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| notify 日报「建议买入 0 只」但确有 importance=5 事件 | 当日全板块 `volume_ratio < 1.5`（如周末、普跌日）——这是**正常放量门槛**，非故障 | 看「板块状态」段确认量比；交易日放量自然触发 |
| 「获取板块行情失败 (腾讯/新浪/东财均不可用)」 | 网络断 / 三源全挂 | 1) 确认 `trust_env=False` 生效（代码已设）；2) 手动跑 `board_quote.py` 看拉到几/16；3) 检查 `board_constituents.json` 是否存在 |
| 板块行情拉到 0/16 | `board_constituents.json` 缺失或被清空 | 重新 `main.py collect` 重建成分股 |
| 量比恒为 0 / 无法过放量确认 | `board_history/*.csv` 不足 20 行或缺 `成交量` 列 | 重新 `main.py collect` 补板块历史 |
| `command not found: python3` 或包 ImportError | cron 的 PATH 不含 `/usr/bin` 或用了错误解释器 | crontab 已硬编码 `python3`；勿改成裸 `python`/`python3` |
| 月报/季报报 `No module named tabulate` | tabulate 未装 | `python3 -m pip install -i https://mirrors.aliyun.com/pypi/simple/ tabulate` |
| 推送失败但终端有内容 | PushPlus token 失效/限流 | 看 `logs/notify.log` 中 `推送失败:` 后的响应；更新 `.env` 内 token |
| `NotOpenSSLWarning`（LibreSSL） | 系统 Python 用 LibreSSL，仅警告 | 忽略，不影响功能 |
| akshare 与东财 TLS 握手失败 | 已知问题（即使绕代理） | 已规避：板块行情主路径走腾讯/新浪成分股聚合，东财仅最后 fallback |

### 上线后首日自检

```bash
# 1) 板块行情通不通 (应 16/16)
python3 <REPO_DIR>/strategies/ai_event/board_quote.py

# 2) 选股池正确 (tradeable 池 101, CS>=4 36 只)
python3 <REPO_DIR>/strategies/ai_event/ranking.py

# 3) 推送链路演练 (不真推)
DRY_RUN=1 python3 <REPO_DIR>/strategies/ai_event/main.py notify

# 4) 确认 cron 已装
crontab -l
```

---

## 验证记录（2026-05-30）

- `ranking.py`：加载 `supply_chain_map_v3_clean.json`，总 180 只 / tradeable 101 只 / CS>=4 36 只 ✓
- mock importance=5 + 全板块放量 → screener 出 27 只，**全部 tradeable + CS>=4**，降级/错配股零泄漏 ✓
- `board_quote.py`：腾讯成分股聚合 **16/16** 板块 ✓
- `main.py monthly 2026-05` / `review`：月报、季报正常生成 ✓
- `DRY_RUN=1 main.py notify`：完整日报（事件 12 条 imp5 / 持仓 5 / 板块 / 路线图）成功组装 ✓
