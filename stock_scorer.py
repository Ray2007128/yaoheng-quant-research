import datetime
import json

import internal_alpha_library
import market_regime
import sector_rotation


# ============================================================
# 曜衡 AI 投研台：个股评分模块 v1
#
# 目标：
# 1. 汇总内部 Alpha、市场状态和行业轮动结果。
# 2. 为可研究个股生成综合评分、模拟动作、依据和失效条件。
# 3. 区分“值得研究”和“立即交易”；当前仅用于研究模拟。
# ============================================================

DEFAULT_WINDOW_DAYS = 30
DEFAULT_LIMIT = 100

ETF_SYMBOLS = {
    "SPY", "QQQ", "IWM", "XLK", "XLF", "XLE", "XLV", "XLI",
    "XLY", "XLP", "XLU", "SOXX", "ARKK", "GLD"
}

# 第一版仅维护核心观察池的行业映射。
# 后续会接入统一证券主数据，把动态股票池自动映射到行业。
STOCK_SECTOR_MAP = {
    "NVDA": "SOXX", "AMD": "SOXX", "AVGO": "SOXX", "SMCI": "SOXX",
    "MSFT": "XLK", "AAPL": "XLK", "GOOGL": "XLK", "META": "XLK",
    "NFLX": "XLK", "PLTR": "XLK", "AMZN": "XLY", "TSLA": "XLY",
    "COIN": "ARKK", "MSTR": "ARKK"
}


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def safe_float(value, default=0.0):
    try:
        if value in (None, "", "--"):
            return default
        return float(value)
    except Exception:
        return default


def clamp(value, lower=0.0, upper=100.0):
    return max(lower, min(upper, value))


def get_sector_context(symbol, sector_row_map):
    sector_symbol = STOCK_SECTOR_MAP.get(symbol)
    if not sector_symbol:
        return {
            "sector_symbol": None,
            "sector_name": "尚未映射",
            "sector_score": 50.0,
            "sector_signal": "中性",
            "sector_action": "等待行业映射补齐",
        }
    row = sector_row_map.get(sector_symbol, {})
    return {
        "sector_symbol": sector_symbol,
        "sector_name": row.get("name", sector_symbol),
        "sector_score": safe_float(row.get("composite_score"), 50.0),
        "sector_signal": row.get("signal", "中性"),
        "sector_action": row.get("action", "继续观察"),
    }


def calculate_stock_score(alpha_score, sector_score, regime):
    score = safe_float(alpha_score) * 0.75 + safe_float(sector_score, 50.0) * 0.25
    if regime == "趋势进攻":
        score += 4.0
    elif regime in ("防御模式", "高波动风险"):
        score -= 8.0
    return round(clamp(score), 2)


def classify_action(stock_score, alpha_row, sector_context, regime):
    score = safe_float(stock_score)
    alpha_score = safe_float(alpha_row.get("composite_score"))
    sector_score = safe_float(sector_context.get("sector_score"), 50.0)

    if regime in ("防御模式", "高波动风险"):
        if score >= 72:
            return "持有观察"
        if score < 45:
            return "减仓观察"
        return "观察"

    if score >= 78 and alpha_score >= 75 and sector_score >= 65:
        return "模拟买入候选"
    if score >= 68:
        return "提前铺垫"
    if score >= 52:
        return "观察"
    if score >= 38:
        return "减仓观察"
    return "暂时回避"


def build_reasons(alpha_row, sector_context, regime, risk_budget):
    alpha_scores = alpha_row.get("alpha_scores", {})
    return [
        f"内部 Alpha 综合分为 {alpha_row.get('composite_score', 0)} / 100。",
        (
            f"20 日动量评分为 {alpha_scores.get('YAOHENG_MOMENTUM_20D', 0)}，"
            f"量价确认评分为 {alpha_scores.get('YAOHENG_VOLUME_CONFIRMATION', 0)}。"
        ),
        (
            f"横截面相对强度评分为 {alpha_scores.get('YAOHENG_RELATIVE_STRENGTH', 0)}，"
            f"波动率质量评分为 {alpha_scores.get('YAOHENG_VOLATILITY_QUALITY', 0)}。"
        ),
        (
            f"所属方向为 {sector_context.get('sector_name')}，"
            f"行业评分为 {sector_context.get('sector_score', 0)} / 100，"
            f"行业信号为 {sector_context.get('sector_signal')}。"
        ),
        f"当前市场状态为 {regime}，风险预算为 {risk_budget}。",
    ]


def build_invalidation_conditions(sector_context, regime):
    conditions = [
        "内部 Alpha 综合分跌破 55。",
        "短中期趋势一致性明显转弱。",
        "成交量确认消失，近期量比持续低于 0.8。",
        "股票触发低价、异常跳变、低流动性或极端回撤过滤。",
    ]
    if sector_context.get("sector_symbol"):
        conditions.append(f"{sector_context.get('sector_name')}方向评分跌破 50，或行业信号转为谨慎。")
    if regime not in ("防御模式", "高波动风险"):
        conditions.append("市场状态转入防御模式或高波动风险。")
    return conditions


def build_stock_score_snapshot(window_days=DEFAULT_WINDOW_DAYS, limit=DEFAULT_LIMIT):
    alpha_snapshot = internal_alpha_library.build_internal_alpha_snapshot(
        window_days=window_days,
        limit=limit,
    )
    if not alpha_snapshot.get("ok"):
        return {"ok": False, "message": "无法读取内部 Alpha 评分", "detail": alpha_snapshot}

    regime_snapshot = market_regime.build_market_regime_snapshot(window_days=window_days)
    if not regime_snapshot.get("ok"):
        return {"ok": False, "message": "无法读取市场状态", "detail": regime_snapshot}

    rotation_snapshot = sector_rotation.build_sector_rotation_snapshot(window_days=window_days)
    if not rotation_snapshot.get("ok"):
        return {"ok": False, "message": "无法读取行业轮动结果", "detail": rotation_snapshot}

    regime = regime_snapshot.get("regime", "观望")
    risk_budget = regime_snapshot.get("risk_budget", "谨慎")
    suggested_equity_exposure_pct = regime_snapshot.get("suggested_equity_exposure_pct", 40)
    sector_row_map = {item.get("symbol"): item for item in rotation_snapshot.get("rows", [])}

    rows = []
    for alpha_row in alpha_snapshot.get("rows", []):
        symbol = str(alpha_row.get("symbol", "")).strip().upper()
        if not symbol or symbol in ETF_SYMBOLS:
            continue

        sector_context = get_sector_context(symbol, sector_row_map)
        stock_score = calculate_stock_score(
            alpha_row.get("composite_score"),
            sector_context.get("sector_score"),
            regime,
        )
        action = classify_action(stock_score, alpha_row, sector_context, regime)

        rows.append({
            "symbol": symbol,
            "stock_score": stock_score,
            "action": action,
            "alpha_score": alpha_row.get("composite_score", 0.0),
            "alpha_grade": alpha_row.get("grade", "--"),
            "alpha_scores": alpha_row.get("alpha_scores", {}),
            "trend": alpha_row.get("trend", "--"),
            "period_return_pct": alpha_row.get("period_return_pct", 0.0),
            "max_drawdown_pct": alpha_row.get("max_drawdown_pct", 0.0),
            "annualized_volatility_pct": alpha_row.get("annualized_volatility_pct", 0.0),
            "recent_volume_ratio": alpha_row.get("recent_volume_ratio", 0.0),
            "coverage_pct": alpha_row.get("coverage_pct", 0.0),
            **sector_context,
            "reasons": build_reasons(alpha_row, sector_context, regime, risk_budget),
            "invalidation_conditions": build_invalidation_conditions(sector_context, regime),
        })

    rows.sort(key=lambda item: safe_float(item.get("stock_score")), reverse=True)
    for index, item in enumerate(rows, start=1):
        item["rank"] = index

    action_counts = {}
    for item in rows:
        action = item.get("action", "未知")
        action_counts[action] = action_counts.get(action, 0) + 1

    focus_rows = [
        item for item in rows
        if item.get("action") in ("模拟买入候选", "提前铺垫")
    ]

    return {
        "ok": True,
        "message": "曜衡个股综合评分完成",
        "generated_at": now_text(),
        "window_days": window_days,
        "market_regime": regime,
        "risk_budget": risk_budget,
        "suggested_equity_exposure_pct": suggested_equity_exposure_pct,
        "summary": {
            "stock_count": len(rows),
            "focus_stock_count": len(focus_rows),
            "action_counts": action_counts,
        },
        "rows": rows,
        "focus_rows": focus_rows,
    }


def print_stock_score_report(result):
    print(result.get("message", "--"))
    print()
    if not result.get("ok"):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    print(f"市场状态：{result.get('market_regime')}")
    print(f"风险预算：{result.get('risk_budget')}")
    print(f"建议模拟权益仓位上限：{result.get('suggested_equity_exposure_pct')}%")
    print()
    print("个股候选排名：")
    for item in result.get("rows", []):
        print(
            f"  {item.get('rank', 0):>2}. "
            f"{item.get('symbol', '--'):<6} | "
            f"总分={item.get('stock_score', 0):>6} | "
            f"动作={item.get('action', '--'):<10} | "
            f"Alpha={item.get('alpha_score', 0):>6} | "
            f"方向={item.get('sector_name', '--'):<8} | "
            f"行业分={item.get('sector_score', 0):>6}"
        )

    print()
    print("重点候选：")
    focus_rows = result.get("focus_rows", [])
    if not focus_rows:
        print("  暂无满足条件的重点个股。")
    for item in focus_rows:
        print(f"  - {item.get('symbol')}：{item.get('action')}，总分 {item.get('stock_score')}。")


if __name__ == "__main__":
    result = build_stock_score_snapshot()
    print_stock_score_report(result)
