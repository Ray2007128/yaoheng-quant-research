import copy
import datetime
import math
from dataclasses import asdict, dataclass

import historical_research


# ============================================================
# 曜衡 AI 投研台：内部 Alpha 库
#
# 目标：
# 1. 只使用曜衡系统自身可以持续获得的数据。
# 2. 每一个 Alpha 都能够解释、计算、验证和回测。
# 3. Brain 作为外部实验室，不作为内部 Alpha 的直接依赖。
# 4. 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


DEFAULT_WINDOW_DAYS = 30

DEFAULT_LIMIT = 100

MIN_COMPOSITE_SCORE = 0.0

MAX_COMPOSITE_SCORE = 100.0


# ============================================================
# Alpha 元数据
# ============================================================

@dataclass(frozen=True)
class AlphaSpec:
    alpha_id: str
    name: str
    category: str
    description: str
    weight: float
    current_version: str


ALPHA_REGISTRY = [
    AlphaSpec(
        alpha_id=
            "YAOHENG_MOMENTUM_20D",

        name=
            "中期动量",

        category=
            "price_momentum",

        description=(
            "使用最近约 20 个交易日的区间收益，"
            "识别持续走强或持续走弱的标的。"
        ),

        weight=
            0.25,

        current_version=
            "v1"
    ),

    AlphaSpec(
        alpha_id=
            "YAOHENG_VOLUME_CONFIRMATION",

        name=
            "量价确认",

        category=
            "price_volume",

        description=(
            "比较近期成交量与基准成交量，"
            "判断价格走势是否获得成交量确认。"
        ),

        weight=
            0.20,

        current_version=
            "v1"
    ),

    AlphaSpec(
        alpha_id=
            "YAOHENG_RELATIVE_STRENGTH",

        name=
            "横截面相对强度",

        category=
            "cross_sectional",

        description=(
            "将个股区间收益与当前可研究股票池进行横截面对比。"
            "后续版本会升级为行业相对强度。"
        ),

        weight=
            0.25,

        current_version=
            "v1"
    ),

    AlphaSpec(
        alpha_id=
            "YAOHENG_VOLATILITY_QUALITY",

        name=
            "波动率质量",

        category=
            "risk_quality",

        description=(
            "惩罚极端波动和风险失控，"
            "避免仅因为剧烈波动而误判为高质量机会。"
        ),

        weight=
            0.15,

        current_version=
            "v1"
    ),

    AlphaSpec(
        alpha_id=
            "YAOHENG_TREND_ALIGNMENT",

        name=
            "短中期趋势一致性",

        category=
            "trend_structure",

        description=(
            "比较最新价格、20 日均线和 60 日均线，"
            "识别短中期趋势是否一致。"
        ),

        weight=
            0.15,

        current_version=
            "v1"
    )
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
        if value in [
            None,
            "",
            "--"
        ]:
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


def round_score(
    value
):
    return round(
        clamp(
            safe_float(
                value
            )
        ),
        2
    )


def percentile_rank(
    value,
    values
):
    clean_values = sorted(
        safe_float(
            item
        )

        for item in values
    )

    if not clean_values:
        return 50.0

    clean_value = safe_float(
        value
    )

    below_count = sum(
        1

        for item in clean_values

        if item < clean_value
    )

    equal_count = sum(
        1

        for item in clean_values

        if item == clean_value
    )

    rank_position = (
        below_count
        +
        0.5
        *
        equal_count
    )

    return (
        rank_position
        /
        len(
            clean_values
        )
        *
        100
    )


# ============================================================
# Alpha 评分函数
# ============================================================

def score_momentum_20d(
    row
):
    period_return_pct = safe_float(
        row.get(
            "period_return_pct"
        )
    )

    return round_score(
        50.0
        +
        period_return_pct
        *
        1.5
    )


def score_volume_confirmation(
    row
):
    recent_volume_ratio = safe_float(
        row.get(
            "recent_volume_ratio"
        ),
        1.0
    )

    if recent_volume_ratio <= 0:
        return 0.0

    if recent_volume_ratio <= 1.0:
        score = (
            50.0
            *
            recent_volume_ratio
        )

    else:
        score = (
            50.0
            +
            min(
                50.0,

                (
                    recent_volume_ratio
                    -
                    1.0
                )
                *
                35.0
            )
        )

    return round_score(
        score
    )


def score_relative_strength(
    row,
    eligible_rows
):
    universe_returns = [
        safe_float(
            item.get(
                "period_return_pct"
            )
        )

        for item in eligible_rows
    ]

    return round_score(
        percentile_rank(
            row.get(
                "period_return_pct"
            ),
            universe_returns
        )
    )


def score_volatility_quality(
    row
):
    annualized_volatility_pct = safe_float(
        row.get(
            "annualized_volatility_pct"
        )
    )

    max_drawdown_pct = safe_float(
        row.get(
            "max_drawdown_pct"
        )
    )

    if annualized_volatility_pct <= 0:
        volatility_score = 40.0

    elif annualized_volatility_pct <= 25:
        volatility_score = 80.0

    elif annualized_volatility_pct <= 55:
        volatility_score = (
            80.0
            -
            (
                annualized_volatility_pct
                -
                25.0
            )
            *
            0.8
        )

    elif annualized_volatility_pct <= 100:
        volatility_score = (
            56.0
            -
            (
                annualized_volatility_pct
                -
                55.0
            )
            *
            0.9
        )

    else:
        volatility_score = 10.0

    drawdown_penalty = min(
        45.0,

        max_drawdown_pct
        *
        0.8
    )

    return round_score(
        volatility_score
        -
        drawdown_penalty
    )


def score_trend_alignment(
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

    if (
        last_close > 0

        and

        sma_20 > 0

        and

        sma_60 > 0

        and

        last_close
        >=
        sma_20
        >=
        sma_60
    ):
        return 100.0

    if (
        last_close > 0

        and

        sma_20 > 0

        and

        last_close
        >=
        sma_20
    ):
        return 75.0

    if (
        last_close > 0

        and

        sma_20 > 0

        and

        sma_60 > 0

        and

        last_close
        <=
        sma_20
        <=
        sma_60
    ):
        return 10.0

    if (
        last_close > 0

        and

        sma_20 > 0

        and

        last_close
        <=
        sma_20
    ):
        return 30.0

    return 50.0


# ============================================================
# 综合评分
# ============================================================

def build_alpha_scores(
    row,
    eligible_rows
):
    return {
        "YAOHENG_MOMENTUM_20D":
            score_momentum_20d(
                row
            ),

        "YAOHENG_VOLUME_CONFIRMATION":
            score_volume_confirmation(
                row
            ),

        "YAOHENG_RELATIVE_STRENGTH":
            score_relative_strength(
                row,
                eligible_rows
            ),

        "YAOHENG_VOLATILITY_QUALITY":
            score_volatility_quality(
                row
            ),

        "YAOHENG_TREND_ALIGNMENT":
            score_trend_alignment(
                row
            )
    }


def calculate_composite_score(
    alpha_scores
):
    weighted_score = 0.0

    total_weight = 0.0

    for spec in ALPHA_REGISTRY:
        score = safe_float(
            alpha_scores.get(
                spec.alpha_id
            )
        )

        weighted_score += (
            score
            *
            spec.weight
        )

        total_weight += (
            spec.weight
        )

    if total_weight <= 0:
        return 0.0

    return round_score(
        weighted_score
        /
        total_weight
    )


def classify_alpha_grade(
    composite_score
):
    score = safe_float(
        composite_score
    )

    if score >= 80:
        return "高优先级观察"

    if score >= 65:
        return "可关注"

    if score >= 50:
        return "中性观察"

    if score >= 35:
        return "偏弱"

    return "风险较高"


# ============================================================
# 内部 Alpha 快照
# ============================================================

def build_internal_alpha_snapshot(
    window_days=
        DEFAULT_WINDOW_DAYS,

    limit=
        DEFAULT_LIMIT
):
    historical_snapshot = (
        historical_research
        .get_historical_research_snapshot(
            window_days=
                window_days,

            limit=
                limit
        )
    )

    if not historical_snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取历史研究指标",

            "detail":
                historical_snapshot,

            "rows":
                []
        }

    raw_rows = (
        historical_snapshot
        .get(
            "rows",
            []
        )
    )

    eligible_rows = [
        item

        for item in raw_rows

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

    output_rows = []

    for row in eligible_rows:
        alpha_scores = (
            build_alpha_scores(
                row,
                eligible_rows
            )
        )

        composite_score = (
            calculate_composite_score(
                alpha_scores
            )
        )

        output_rows.append({
            "symbol":
                row.get(
                    "symbol",
                    "--"
                ),

            "composite_score":
                composite_score,

            "grade":
                classify_alpha_grade(
                    composite_score
                ),

            "alpha_scores":
                alpha_scores,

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

            "max_drawdown_pct":
                row.get(
                    "max_drawdown_pct",
                    0.0
                ),

            "annualized_volatility_pct":
                row.get(
                    "annualized_volatility_pct",
                    0.0
                ),

            "recent_volume_ratio":
                row.get(
                    "recent_volume_ratio",
                    0.0
                ),

            "coverage_pct":
                row.get(
                    "coverage_pct",
                    0.0
                ),

            "quality_status":
                row.get(
                    "quality_status",
                    "--"
                )
        })

    output_rows.sort(
        key=lambda item:
            safe_float(
                item.get(
                    "composite_score"
                )
            ),

        reverse=
            True
    )

    summary = {
        "window_days":
            window_days,

        "raw_symbol_count":
            len(
                raw_rows
            ),

        "eligible_symbol_count":
            len(
                eligible_rows
            ),

        "excluded_symbol_count":
            (
                len(
                    raw_rows
                )
                -
                len(
                    eligible_rows
                )
            ),

        "high_priority_count":
            sum(
                1

                for item in output_rows

                if safe_float(
                    item.get(
                        "composite_score"
                    )
                ) >= 80
            ),

        "watchlist_count":
            sum(
                1

                for item in output_rows

                if (
                    safe_float(
                        item.get(
                            "composite_score"
                        )
                    ) >= 65

                    and

                    safe_float(
                        item.get(
                            "composite_score"
                        )
                    ) < 80
                )
            ),

        "generated_at":
            now_text()
    }

    return {
        "ok":
            True,

        "message": (
            f"曜衡内部 Alpha 评分完成，"
            f"窗口 {window_days} 天，"
            f"可研究标的 {len(eligible_rows)} 只"
        ),

        "registry":
            [
                asdict(
                    item
                )

                for item in ALPHA_REGISTRY
            ],

        "summary":
            summary,

        "rows":
            copy.deepcopy(
                output_rows
            )
    }


def get_alpha_registry():
    return {
        "ok":
            True,

        "registry":
            [
                asdict(
                    item
                )

                for item in ALPHA_REGISTRY
            ]
    }


if __name__ == "__main__":
    result = (
        build_internal_alpha_snapshot()
    )

    print(
        result.get(
            "message",
            "--"
        )
    )

    print()

    for item in result.get(
        "rows",
        []
    )[:20]:
        print(
            f"{item.get('symbol', '--'):<8} | "
            f"综合分={item.get('composite_score', 0):>6} | "
            f"评级={item.get('grade', '--'):<10} | "
            f"趋势={item.get('trend', '--'):<8} | "
            f"区间收益={item.get('period_return_pct', 0):>8}% | "
            f"量比={item.get('recent_volume_ratio', 0):>5}"
        )
