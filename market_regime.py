import datetime
import json

import historical_research


# ============================================================
# 曜衡 AI 投研台：市场状态识别模块 v1
#
# 目标：
# 1. 判断当前市场处于进攻、防守、结构轮动还是观望状态。
# 2. 使用曜衡系统自身保存的历史数据。
# 3. 为后续个股评分、仓位配置和行业轮动提供总开关。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


DEFAULT_WINDOW_DAYS = 30

BROAD_MARKET_SYMBOLS = [
    "SPY",
    "QQQ",
    "IWM"
]

RISK_ON_SYMBOLS = [
    "QQQ",
    "IWM",
    "SOXX",
    "ARKK",
    "XLY"
]

DEFENSIVE_SYMBOLS = [
    "XLV",
    "XLP",
    "XLU",
    "GLD"
]

SECTOR_SYMBOLS = [
    "XLK",
    "XLF",
    "XLE",
    "XLV",
    "XLI",
    "XLY",
    "XLP",
    "XLU",
    "SOXX"
]


# ============================================================
# 通用工具
# ============================================================

def now_text():
    return (
        datetime.datetime.now()
        .strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    )


def safe_float(
    value,
    default=0.0
):
    try:
        if value in (
            None,
            "",
            "--"
        ):
            return default

        return float(
            value
        )

    except Exception:
        return default


def average(
    values
):
    clean_values = [
        safe_float(
            value
        )

        for value in values

        if value is not None
    ]

    return (
        sum(
            clean_values
        )
        /
        len(
            clean_values
        )

        if clean_values

        else 0.0
    )


def unique_symbols(
    symbols
):
    result = []

    seen = set()

    for symbol in symbols:
        clean = str(
            symbol
        ).strip().upper()

        if (
            clean

            and

            clean not in seen
        ):
            result.append(
                clean
            )

            seen.add(
                clean
            )

    return result


# ============================================================
# 单标的趋势评分
# ============================================================

def calculate_trend_score(
    row
):
    last_close = safe_float(
        row.get(
            "last_close"
        )
    )

    sma_20 = safe_float(
        row.get(
            "sma_20"
        )
    )

    sma_60 = safe_float(
        row.get(
            "sma_60"
        )
    )

    period_return_pct = safe_float(
        row.get(
            "period_return_pct"
        )
    )

    score = 50.0

    if (
        last_close > 0

        and

        sma_20 > 0

        and

        last_close >= sma_20
    ):
        score += 15.0

    else:
        score -= 15.0

    if (
        sma_20 > 0

        and

        sma_60 > 0

        and

        sma_20 >= sma_60
    ):
        score += 15.0

    else:
        score -= 15.0

    if period_return_pct >= 5:
        score += 20.0

    elif period_return_pct >= 0:
        score += 8.0

    elif period_return_pct <= -5:
        score -= 20.0

    else:
        score -= 8.0

    return max(
        0.0,

        min(
            100.0,
            score
        )
    )


# ============================================================
# 市场状态分类
# ============================================================

def classify_regime(
    benchmark_score,
    breadth_positive_pct,
    risk_on_relative_strength_pct
):
    if (
        benchmark_score >= 68

        and

        breadth_positive_pct >= 55

        and

        risk_on_relative_strength_pct >= 0
    ):
        return {
            "regime":
                "趋势进攻",

            "risk_budget":
                "偏积极",

            "suggested_equity_exposure_pct":
                70,

            "description":
                "主要指数趋势较强，市场广度较好，风险偏好资产表现占优。"
        }

    if (
        benchmark_score <= 38

        and

        breadth_positive_pct <= 45
    ):
        return {
            "regime":
                "防御模式",

            "risk_budget":
                "偏保守",

            "suggested_equity_exposure_pct":
                30,

            "description":
                "主要指数趋势较弱，市场广度承压，应优先控制风险暴露。"
        }

    if (
        risk_on_relative_strength_pct < -1.0

        and

        breadth_positive_pct < 50
    ):
        return {
            "regime":
                "高波动风险",

            "risk_budget":
                "降低仓位",

            "suggested_equity_exposure_pct":
                25,

            "description":
                "风险偏好资产明显弱于防御资产，市场可能处于风险收缩阶段。"
        }

    if (
        breadth_positive_pct >= 50

        and

        benchmark_score >= 45
    ):
        return {
            "regime":
                "结构轮动",

            "risk_budget":
                "中性",

            "suggested_equity_exposure_pct":
                50,

            "description":
                "指数没有形成一致趋势，但部分行业仍具备结构性机会。"
        }

    return {
        "regime":
            "观望",

        "risk_budget":
            "谨慎",

        "suggested_equity_exposure_pct":
            40,

        "description":
            "市场信号尚未形成明确共识，适合等待更多确认。"
    }


# ============================================================
# 市场状态快照
# ============================================================

def build_market_regime_snapshot(
    window_days=
        DEFAULT_WINDOW_DAYS
):
    required_symbols = unique_symbols(
        BROAD_MARKET_SYMBOLS
        +
        RISK_ON_SYMBOLS
        +
        DEFENSIVE_SYMBOLS
        +
        SECTOR_SYMBOLS
    )

    snapshot = (
        historical_research
        .get_historical_research_snapshot(
            window_days=
                window_days,

            symbols=
                required_symbols,

            limit=
                100
        )
    )

    if not snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取历史研究指标",

            "detail":
                snapshot
        }

    rows = snapshot.get(
        "rows",
        []
    )

    row_map = {
        item.get(
            "symbol"
        ):
            item

        for item in rows
    }

    valid_rows = [
        item

        for item in rows

        if (
            item.get(
                "rankable"
            )

            and

            item.get(
                "quality_status"
            )
            ==
            "可用"
        )
    ]

    benchmark_rows = [
        row_map[
            symbol
        ]

        for symbol in BROAD_MARKET_SYMBOLS

        if symbol in row_map
    ]

    benchmark_scores = [
        calculate_trend_score(
            row
        )

        for row in benchmark_rows
    ]

    benchmark_score = average(
        benchmark_scores
    )

    positive_count = sum(
        1

        for row in valid_rows

        if safe_float(
            row.get(
                "period_return_pct"
            )
        ) > 0
    )

    breadth_positive_pct = (
        positive_count
        /
        len(
            valid_rows
        )
        *
        100

        if valid_rows

        else 0.0
    )

    risk_on_returns = [
        safe_float(
            row_map[
                symbol
            ].get(
                "period_return_pct"
            )
        )

        for symbol in RISK_ON_SYMBOLS

        if symbol in row_map
    ]

    defensive_returns = [
        safe_float(
            row_map[
                symbol
            ].get(
                "period_return_pct"
            )
        )

        for symbol in DEFENSIVE_SYMBOLS

        if symbol in row_map
    ]

    risk_on_average_return_pct = average(
        risk_on_returns
    )

    defensive_average_return_pct = average(
        defensive_returns
    )

    risk_on_relative_strength_pct = (
        risk_on_average_return_pct
        -
        defensive_average_return_pct
    )

    regime_result = classify_regime(
        benchmark_score,
        breadth_positive_pct,
        risk_on_relative_strength_pct
    )

    benchmark_details = []

    for row in benchmark_rows:
        benchmark_details.append({
            "symbol":
                row.get(
                    "symbol"
                ),

            "trend":
                row.get(
                    "trend"
                ),

            "period_return_pct":
                row.get(
                    "period_return_pct"
                ),

            "trend_score":
                round(
                    calculate_trend_score(
                        row
                    ),
                    2
                )
        })

    reasons = [
        (
            f"主要指数平均趋势评分为 "
            f"{round(benchmark_score, 2)} / 100。"
        ),

        (
            f"可研究 ETF 中上涨比例为 "
            f"{round(breadth_positive_pct, 2)}%。"
        ),

        (
            f"风险偏好资产相对防御资产强度为 "
            f"{round(risk_on_relative_strength_pct, 2)}%。"
        )
    ]

    return {
        "ok":
            True,

        "message":
            "曜衡市场状态识别完成",

        "generated_at":
            now_text(),

        "window_days":
            window_days,

        "regime":
            regime_result.get(
                "regime"
            ),

        "risk_budget":
            regime_result.get(
                "risk_budget"
            ),

        "suggested_equity_exposure_pct":
            regime_result.get(
                "suggested_equity_exposure_pct"
            ),

        "description":
            regime_result.get(
                "description"
            ),

        "metrics": {
            "benchmark_score":
                round(
                    benchmark_score,
                    2
                ),

            "breadth_positive_pct":
                round(
                    breadth_positive_pct,
                    2
                ),

            "risk_on_average_return_pct":
                round(
                    risk_on_average_return_pct,
                    2
                ),

            "defensive_average_return_pct":
                round(
                    defensive_average_return_pct,
                    2
                ),

            "risk_on_relative_strength_pct":
                round(
                    risk_on_relative_strength_pct,
                    2
                ),

            "valid_symbol_count":
                len(
                    valid_rows
                )
        },

        "benchmark_details":
            benchmark_details,

        "reasons":
            reasons
    }


# ============================================================
# 终端输出
# ============================================================

def print_market_regime_report(
    result
):
    print(
        result.get(
            "message",
            "--"
        )
    )

    print()

    if not result.get(
        "ok"
    ):
        print(
            json.dumps(
                result,
                ensure_ascii=
                    False,
                indent=
                    2
            )
        )

        return

    print(
        f"市场状态：{result.get('regime')}"
    )

    print(
        f"风险预算：{result.get('risk_budget')}"
    )

    print(
        "建议模拟权益仓位："
        f"{result.get('suggested_equity_exposure_pct')}%"
    )

    print(
        f"解释：{result.get('description')}"
    )

    print()

    print(
        "判断依据："
    )

    for reason in result.get(
        "reasons",
        []
    ):
        print(
            f"  - {reason}"
        )

    print()

    print(
        "主要指数："
    )

    for item in result.get(
        "benchmark_details",
        []
    ):
        print(
            f"  {item.get('symbol', '--'):<6} | "
            f"趋势={item.get('trend', '--'):<8} | "
            f"区间收益={item.get('period_return_pct', 0):>8}% | "
            f"趋势评分={item.get('trend_score', 0):>6}"
        )


if __name__ == "__main__":
    result = (
        build_market_regime_snapshot()
    )

    print_market_regime_report(
        result
    )
