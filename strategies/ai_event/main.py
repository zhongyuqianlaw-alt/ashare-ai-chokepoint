#!/usr/bin/env python3
"""
AI事件驱动策略 - 主入口

用法:
    python main.py collect          # 采集板块历史数据 + 成分股
    python main.py build            # 构建事件时间线 + 清洁数据集
    python main.py backtest         # 运行事件驱动回测
    python main.py scan             # 扫描当前AI事件机会
    python main.py scan 30          # 扫描近30天的事件
    python main.py notify           # 扫描并推送微信通知
    python main.py monthly          # 推送上月复盘
    python main.py monthly 2026-04  # 推送指定月份复盘
    python main.py review           # 推送季度复盘
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cmd_collect():
    from data_collector import run_all
    run_all()


def cmd_build():
    from event_parser import build_event_timeline
    from data_collector import build_clean_dataset
    build_event_timeline()
    build_clean_dataset()


def cmd_backtest():
    from backtest import run_backtest
    run_backtest()


def cmd_scan(days=14):
    from screener import scan
    scan(days_back=days)


def cmd_notify(days=3):
    from screener import get_recent_events, check_board_momentum, _build_board_signals
    from notifier import notify_daily
    from roadmap_signals import detect_scheduled_window

    events = get_recent_events(days)

    candidates = []
    board_signals = {}
    try:
        from screener import scan
        candidates = scan(days_back=days) or []
    except Exception as e:
        print(f"scan 失败, 降级输出: {e}")

    try:
        bm = check_board_momentum()
        if bm is not None and not bm.empty:
            board_signals = _build_board_signals(bm)
    except Exception as e:
        print(f"板块行情拉取失败, 板块块降级为空: {e}")

    try:
        active_windows = detect_scheduled_window()
    except Exception as e:
        print(f"路线图窗口检测失败: {e}")
        active_windows = []

    notify_daily(candidates, events=events,
                 board_signals=board_signals,
                 active_windows=active_windows)


def cmd_monthly(args):
    from monthly_summary import generate_monthly_report
    month = args[0] if args else None
    generate_monthly_report(month)


def cmd_review(args):
    from strategy_review import quarterly_review
    quarterly_review()


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1]
    if cmd == "collect":
        cmd_collect()
    elif cmd == "build":
        cmd_build()
    elif cmd == "backtest":
        cmd_backtest()
    elif cmd == "scan":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 14
        cmd_scan(days)
    elif cmd == "notify":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 14
        cmd_notify(days)
    elif cmd == "monthly":
        cmd_monthly(sys.argv[2:])
    elif cmd == "review":
        cmd_review(sys.argv[2:])
    else:
        print(f"未知命令: {cmd}")
        print(__doc__)


if __name__ == "__main__":
    main()
