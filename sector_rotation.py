import datetime
import json

import historical_research
import market_regime


# ============================================================
# 曜衡 AI 投研台：行业轮动识别模块 v1
#
# 目标：
# 1. 比较行业 ETF 的趋势、收益、成交量和风险质量。
# 2. 判断当前值得重点铺垫、继续观察或保持谨慎的方向。
# 3. 结合市场状态，对进攻和防御方向进行轻度调整。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


DEFAULT_WINDOW_DAYS = 30


SECTOR_ETFS = {
    "XLK": {
        "name": "科技",
        "category": "growth"
    },

    "SOXX": {
        "name": "半导体",
        "category": "growth"
    },

    "XLF": {
        "name": "金融",
        "category": "cyclical"
    },

    "XLE": {
        "name": "能源",
        "category": "cyclical"
    },

    "XLV": {
        "name": "医疗保健",
        "category": "defensive"
    },

    "XLI": {
        "name": "工业",
        "category": "cyclical"
    },

    "XLY": {
        "name": "可选消费",
        "category": "growth"
    },

    "XLP": {
        "name": "必需消费",
        "category": "defensive"
    },

    "XLU": {
        "name": "公用事业",
        "category": "defensive"
    },

    "GLD": {
        "name": "黄金",
        "category": "defensive"
    },

    "IWM": {
        "name": "小盘股",
        "category": "cyclical"
    },

    "ARKK": {
        "name": "高弹性成长",
        "category": "growth"
    }
}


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


def clamp(
    value,
    lower=0.0,
    upper=100.0
):
    return max(
        lower,

        min(
            upper,
            value
        )
    )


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


# ============================================================
# 单项评分
# ============================================================

def score_return(
    row
):
    period_return_pct = safe_float(
        row.get(
            "period_return_pct"
        )
    )

    return round(
        clamp(
            50.0
            +
            period_return_pct
            *
            2.0
        ),
        2
    )


def score_volume(
    row
):
    recent_volume_ratio = safe_float(
        row.get(
            "recent_volume_ratio"
        ),
        1.0
    )

    return round(
        clamp(
            50.0
            +
            (
                recent_volume_ratio
                -
                1.0
            )
            *
            35.0
        ),
        2
    )


def score_risk_quality(
    row
):
    volatility_pct = safe_float(
        row.get(
            "annualized_volatility_pct"
        )
    )

    drawdown_pct = safe_float(
        row.get(
            "max_drawdown_pct"
        )
    )

    score = (
        100.0
        -
        volatility_pct
        *
        0.55
        -
        drawdown_pct
        *
        0.8
    )

    return round(
        clamp(
            score
        ),
        2
    )


def calculate_regime_adjustment(
    category,
    regime
):
    if regime in (
        "防御模式",
        "高波动风险"
    ):
        if category == "defensive":
            return 8.0

        if category in (
            "growth",
            "cyclical"
        ):
            return -8.0

    if regime == "趋势进攻":
        if category in (
            "growth",
            "cyclical"
        ):
            return 5.0

    return 0.0


# ============================================================
# 行业综合评分
# ============================================================

def build_sector_score(
    symbol,
    row,
    regime
):
    metadata = SECTOR_ETFS.get(
        symbol,
        {}
    )

    trend_score = (
        market_regime
        .calculate_trend_score(
            row
        )
    )

    return_score = score_return(
        row
    )

    volume_score = score_volume(
        row
    )

    risk_quality_score = score_risk_quality(
        row
    )

    regime_adjustment = (
        calculate_regime_adjustment(
            metadata.get(
                "category",
                "unknown"
            ),
            regime
        )
    )

    composite_score = (
        trend_score
        *
        0.35
        +
        return_score
        *
        0.30
        +
        volume_score
        *
        0.20
        +
        risk_quality_score
        *
        0.15
        +
        regime_adjustment
    )

    composite_score = round(
        clamp(
            composite_score
        ),
        2
    )

    return {
        "symbol":
            symbol,

        "name":
            metadata.get(
                "name",
                symbol
            ),

        "category":
            metadata.get(
                "category",
                "unknown"
            ),

        "composite_score":
            composite_score,

        "trend_score":
            round(
                trend_score,
                2
            ),

        "return_score":
            return_score,

        "volume_score":
            volume_score,

        "risk_quality_score":
            risk_quality_score,

        "regime_adjustment":
            regime_adjustment,

        "trend":
            row.get(
                "trend",
                "--"
            ),

        "period_return_pct":
            row.get(
                "period_return_pct",
                0.0
            ),

        "recent_volume_ratio":
            row.get(
                "recent_volume_ratio",
                0.0
            ),

        "annualized_volatility_pct":
            row.get(
                "annualized_volatility_pct",
                0.0
            ),

        "max_drawdown_pct":
            row.get(
                "max_drawdown_pct",
                0.0
            ),

        "coverage_pct":
            row.get(
                "coverage_pct",
                0.0
            )
    }


# ============================================================
# 分类与解释
# ============================================================

def classify_rotation_signal(
    item
):
    score = safe_float(
        item.get(
            "composite_score"
        )
    )

    period_return_pct = safe_float(
        item.get(
            "period_return_pct"
        )
    )

    recent_volume_ratio = safe_float(
        item.get(
            "recent_volume_ratio"
        )
    )

    volatility_pct = safe_float(
        item.get(
            "annualized_volatility_pct"
        )
    )

    if (
        period_return_pct >= 18

        or

        volatility_pct >= 75
    ):
        return {
            "signal":
                "强势但避免追高",

            "action":
                "观察回踩，等待风险收益比改善"
        }

    if (
        score >= 72

        and

        period_return_pct >= 0

        and

        recent_volume_ratio >= 1.0
    ):
        return {
            "signal":
                "重点铺垫",

            "action":
                "加入重点方向池，优先寻找行业内个股机会"
        }

    if score >= 62:
        return {
            "signal":
                "继续观察",

            "action":
                "保持跟踪，等待趋势或成交量进一步确认"
        }

    if score >= 50:
        return {
            "signal":
                "中性",

            "action":
                "暂不主动增加风险暴露"
        }

    return {
        "signal":
            "谨慎",

        "action":
            "降低优先级，避免逆势铺垫"
    }


def build_reasons(
    item
):
    reasons = []

    reasons.append(
        (
            f"近阶段收益 "
            f"{item.get('period_return_pct', 0)}%。"
        )
    )

    reasons.append(
        (
            f"近期成交量相对基准为 "
            f"{item.get('recent_volume_ratio', 0)} 倍。"
        )
    )

    reasons.append(
        (
            f"趋势评分为 "
            f"{item.get('trend_score', 0)} / 100。"
        )
    )

    reasons.append(
        (
            f"风险质量评分为 "
            f"{item.get('risk_quality_score', 0)} / 100。"
        )
    )

    if safe_float(
        item.get(
            "regime_adjustment"
        )
    ) != 0:
        reasons.append(
            (
                f"市场状态调整为 "
                f"{item.get('regime_adjustment')} 分。"
            )
        )

    return reasons


# ============================================================
# 行业轮动快照
# ============================================================

def build_sector_rotation_snapshot(
    window_days=
        DEFAULT_WINDOW_DAYS
):
    regime_snapshot = (
        market_regime
        .build_market_regime_snapshot(
            window_days=
                window_days
        )
    )

    if not regime_snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取市场状态",

            "detail":
                regime_snapshot
        }

    regime = regime_snapshot.get(
        "regime",
        "观望"
    )

    symbols = list(
        SECTOR_ETFS.keys()
    )

    research_snapshot = (
        historical_research
        .get_historical_research_snapshot(
            window_days=
                window_days,

            symbols=
                symbols,

            limit=
                100
        )
    )

    if not research_snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取行业历史指标",

            "detail":
                research_snapshot
        }

    row_map = {
        item.get(
            "symbol"
        ):
            item

        for item in research_snapshot.get(
            "rows",
            []
        )
    }

    rows = []

    excluded_symbols = []

    for symbol in symbols:
        row = row_map.get(
            symbol
        )

        if row is None:
            excluded_symbols.append({
                "symbol":
                    symbol,

                "reason":
                    "没有历史数据"
            })

            continue

        if not row.get(
            "rankable"
        ):
            excluded_symbols.append({
                "symbol":
                    symbol,

                "reason":
                    row.get(
                        "quality_status",
                        "数据不可用"
                    )
            })

            continue

        item = build_sector_score(
            symbol,
            row,
            regime
        )

        rotation_result = (
            classify_rotation_signal(
                item
            )
        )

        item[
            "signal"
        ] = rotation_result.get(
            "signal"
        )

        item[
            "action"
        ] = rotation_result.get(
            "action"
        )

        item[
            "reasons"
        ] = build_reasons(
            item
        )

        rows.append(
            item
        )

    rows.sort(
        key=lambda item:
            safe_float(
                item.get(
                    "composite_score"
                )
            ),

        reverse=
            True
    )

    for index, item in enumerate(
        rows,
        start=
            1
    ):
        item[
            "rank"
        ] = index

    focus_sectors = [
        item

        for item in rows

        if item.get(
            "signal"
        )
        in (
            "重点铺垫",
            "继续观察"
        )
    ]

    return {
        "ok":
            True,

        "message":
            "曜衡行业轮动识别完成",

        "generated_at":
            now_text(),

        "window_days":
            window_days,

        "market_regime":
            regime,

        "risk_budget":
            regime_snapshot.get(
                "risk_budget"
            ),

        "summary": {
            "sector_count":
                len(
                    rows
                ),

            "focus_sector_count":
                len(
                    focus_sectors
                ),

            "excluded_sector_count":
                len(
                    excluded_symbols
                ),

            "average_score":
                round(
                    average(
                        [
                            item.get(
                                "composite_score"
                            )

                            for item in rows
                        ]
                    ),
                    2
                )
        },

        "rows":
            rows,

        "focus_sectors":
            focus_sectors,

        "excluded_symbols":
            excluded_symbols
    }


# ============================================================
# 终端输出
# ============================================================

def print_sector_rotation_report(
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
        f"市场状态：{result.get('market_regime')}"
    )

    print(
        f"风险预算：{result.get('risk_budget')}"
    )

    print()

    print(
        "行业方向排名："
    )

    for item in result.get(
        "rows",
        []
    ):
        print(
            f"  {item.get('rank', 0):>2}. "
            f"{item.get('symbol', '--'):<6} "
            f"{item.get('name', '--'):<8} | "
            f"综合分={item.get('composite_score', 0):>6} | "
            f"信号={item.get('signal', '--'):<10} | "
            f"收益={item.get('period_return_pct', 0):>7}% | "
            f"量比={item.get('recent_volume_ratio', 0):>5}"
        )

    print()

    print(
        "当前重点方向："
    )

    focus_rows = result.get(
        "focus_sectors",
        []
    )

    if not focus_rows:
        print(
            "  暂无满足条件的重点方向。"
        )

    for item in focus_rows:
        print(
            f"  - {item.get('name')}（{item.get('symbol')}）："
            f"{item.get('signal')}。"
            f"{item.get('action')}。"
        )


if __name__ == "__main__":
    result = (
        build_sector_rotation_snapshot()
    )

    print_sector_rotation_report(
        result
    )
