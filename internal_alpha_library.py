import copy
import datetime
import json
import math
import re
from pathlib import Path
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


MODULE_VERSION = "1.2.0"

RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(
    __file__
).resolve().parent

DATA_DIR = (
    BASE_DIR
    /
    "data"
)

INTERNAL_ALPHA_DIR = (
    DATA_DIR
    /
    "internal_alpha_library"
)

ALPHA_RESEARCH_DIR = (
    DATA_DIR
    /
    "alpha_research"
)

LATEST_INTERNAL_ALPHA_FILE = (
    INTERNAL_ALPHA_DIR
    /
    "internal_alpha_library_latest.json"
)

WORLDQUANT_FORUM_ALPHA_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "worldquant_forum_alphas.json"
)

ALPHA_RESEARCH_BRIDGE_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "alpha_research_bridge_latest.json"
)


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
# Alpha 库扩展：统一 Alpha 定义、外部灵感与桥接结果
#
# 说明：
# - 这里不把 WorldQuant / Forum Alpha 直接变成买入信号。
# - 它们只作为外部 Alpha 灵感与研究证据。
# - 真正进入组合仓位前，仍需经过自有数据验证、回测和低回撤约束。
# ============================================================

def safe_text(
    value,
    fallback="--"
):
    text = str(
        value
        or
        ""
    ).strip()

    return text if text else fallback


def normalize_alpha_source(
    value
):
    text = str(
        value
        or
        ""
    ).strip().lower()

    if "forum" in text:
        return "worldquant_forum"

    if "brain" in text:
        return "worldquant_brain"

    if "bridge" in text:
        return "alpha_research_bridge"

    if "yaoheng" in text or "internal" in text:
        return "yaoheng_internal"

    return text or "unknown"


def alpha_library_expression_tokens(
    expression
):
    return set(
        re.findall(
            r"[a-zA-Z_][a-zA-Z0-9_]*",
            str(
                expression
                or
                ""
            ).lower()
        )
    )


def alpha_library_contains_any(
    tokens,
    words
):
    return any(
        word in tokens
        for word in words
    )


def infer_alpha_library_type(
    expression,
    category=None,
    name=None
):
    tokens = alpha_library_expression_tokens(
        expression
    )

    merged_text = (
        str(
            expression
            or
            ""
        )
        +
        " "
        +
        str(
            category
            or
            ""
        )
        +
        " "
        +
        str(
            name
            or
            ""
        )
    ).lower()

    if alpha_library_contains_any(
        tokens,
        [
            "returns",
            "delta",
            "ts_rank",
            "momentum",
            "sma",
            "rank"
        ]
    ) or "动量" in merged_text:
        return "动量 / 趋势"

    if alpha_library_contains_any(
        tokens,
        [
            "volume",
            "vwap",
            "adv",
            "turnover"
        ]
    ) or "量价" in merged_text:
        return "量价 / 流动性"

    if alpha_library_contains_any(
        tokens,
        [
            "revenue",
            "sales",
            "earnings",
            "income",
            "eps",
            "profit"
        ]
    ):
        return "基本面增长"

    if alpha_library_contains_any(
        tokens,
        [
            "dividend",
            "yield",
            "book",
            "value",
            "assets"
        ]
    ) or "估值" in merged_text:
        return "估值 / 股息"

    if alpha_library_contains_any(
        tokens,
        [
            "roe",
            "roa",
            "margin",
            "cashflow",
            "debt",
            "quality"
        ]
    ) or "质量" in merged_text:
        return "质量 / 财务稳健"

    if alpha_library_contains_any(
        tokens,
        [
            "volatility",
            "stddev",
            "beta",
            "drawdown"
        ]
    ) or "波动" in merged_text or "回撤" in merged_text:
        return "风险 / 波动率"

    if "reversal" in merged_text or "反转" in merged_text:
        return "反转 / 均值回归"

    if category:
        return str(
            category
        )

    return "未分类 Alpha"


def alpha_library_market_fit(
    alpha_type
):
    mapping = {
        "动量 / 趋势":
            "趋势市场、主线扩散、风险偏好改善阶段",

        "量价 / 流动性":
            "成交额集中、主题升温、资金活跃阶段",

        "基本面增长":
            "盈利改善、产业景气上行、中期主线确认阶段",

        "估值 / 股息":
            "防御市场、利率下行、低回撤配置阶段",

        "质量 / 财务稳健":
            "高波风险、防御模式、盈利确定性优先阶段",

        "风险 / 波动率":
            "市场不稳定、需要降低组合回撤和过滤高风险标的阶段",

        "反转 / 均值回归":
            "震荡市场、短线过度反应、非单边趋势阶段"
    }

    return mapping.get(
        alpha_type,
        "需要结合市场状态、主题强度和回测结果二次验证"
    )


def alpha_library_theme_tags(
    alpha_type
):
    mapping = {
        "动量 / 趋势": [
            "强主线",
            "趋势扩散",
            "高弹性"
        ],

        "量价 / 流动性": [
            "成交确认",
            "资金活跃",
            "短线主线"
        ],

        "基本面增长": [
            "盈利改善",
            "产业景气",
            "中期成长"
        ],

        "估值 / 股息": [
            "高股息",
            "防御资产",
            "低回撤"
        ],

        "质量 / 财务稳健": [
            "现金流质量",
            "防御配置",
            "低波质量"
        ],

        "风险 / 波动率": [
            "风控过滤",
            "回撤控制",
            "拥挤度观察"
        ],

        "反转 / 均值回归": [
            "震荡交易",
            "短线修复",
            "过度反应"
        ]
    }

    return mapping.get(
        alpha_type,
        [
            "待映射主题"
        ]
    )


def alpha_library_risk_notes(
    alpha_type,
    source
):
    notes = []

    if source in (
        "worldquant_forum",
        "worldquant_brain"
    ):
        notes.append(
            "外部 Alpha 不能直接作为曜衡买卖信号，需要迁移到自有数据并重新验证。"
        )

    if alpha_type in (
        "动量 / 趋势",
        "量价 / 流动性"
    ):
        notes.append(
            "趋势和量价类 Alpha 在拥挤交易和高波回撤中容易失效，需要叠加风控。"
        )

    if alpha_type in (
        "估值 / 股息",
        "质量 / 财务稳健",
        "风险 / 波动率"
    ):
        notes.append(
            "低回撤类 Alpha 更适合防御和组合稳定，但可能牺牲短期弹性。"
        )

    if alpha_type == "反转 / 均值回归":
        notes.append(
            "反转类 Alpha 在单边趋势中容易持续逆势，需要市场状态过滤。"
        )

    if not notes:
        notes.append(
            "该 Alpha 仍需补充回测、适用市场状态和风险边界。"
        )

    return notes


def alpha_library_status(
    source,
    quality_score=None,
    can_support_decision=False,
    can_support_portfolio=False
):
    if can_support_portfolio:
        return "可辅助组合仓位"

    if can_support_decision:
        return "可辅助决策单"

    score = safe_float(
        quality_score,
        0.0
    )

    if source == "yaoheng_internal":
        return "内部 Alpha 基础项"

    if score >= 55:
        return "进入观察池"

    return "仅作研究样本"


def load_json_payload(
    path
):
    try:
        target = Path(
            path
        )

        if not target.exists():
            return None

        return json.loads(
            target.read_text(
                encoding="utf-8"
            )
        )

    except Exception:
        return None


def extract_alpha_rows_from_payload(
    payload
):
    if isinstance(
        payload,
        list
    ):
        return [
            item
            for item in payload
            if isinstance(
                item,
                dict
            )
        ]

    if not isinstance(
        payload,
        dict
    ):
        return []

    rows = []

    for key in [
        "rows",
        "alphas",
        "items",
        "results",
        "candidates",
        "forum_alphas"
    ]:
        value = payload.get(
            key
        )

        if isinstance(
            value,
            list
        ):
            rows.extend(
                item
                for item in value
                if isinstance(
                    item,
                    dict
                )
            )

    return rows


def build_internal_alpha_definition_rows():
    rows = []

    for spec in ALPHA_REGISTRY:
        alpha_type = infer_alpha_library_type(
            expression="",
            category=spec.category,
            name=spec.name
        )

        rows.append({
            "alpha_id":
                spec.alpha_id,

            "name":
                spec.name,

            "source":
                "yaoheng_internal",

            "alpha_type":
                alpha_type,

            "category":
                spec.category,

            "expression":
                f"internal_feature::{spec.alpha_id}",

            "factor_idea":
                spec.description,

            "market_fit":
                alpha_library_market_fit(
                    alpha_type
                ),

            "theme_tags":
                alpha_library_theme_tags(
                    alpha_type
                ),

            "risk_notes":
                alpha_library_risk_notes(
                    alpha_type,
                    "yaoheng_internal"
                ),

            "status":
                "内部 Alpha 基础项",

            "weight":
                spec.weight,

            "current_version":
                spec.current_version,

            "can_support_decision":
                True,

            "can_support_portfolio":
                True,

            "usable_in_yaoheng":
                True,

            "migration_required":
                False,

            "reason":
                "曜衡内部 Alpha，基于自有历史研究指标计算。"
        })

    return rows


def normalize_external_alpha_row(
    item,
    index,
    default_source
):
    expression = safe_text(
        item.get(
            "expression",
            item.get(
                "alpha_expression",
                item.get(
                    "formula",
                    ""
                )
            )
        ),
        ""
    )

    source = normalize_alpha_source(
        item.get(
            "source",
            default_source
        )
    )

    name = safe_text(
        item.get(
            "research_name",
            item.get(
                "name",
                item.get(
                    "title",
                    f"{source}_alpha_{index + 1}"
                )
            )
        )
    )

    alpha_id = safe_text(
        item.get(
            "alpha_id",
            item.get(
                "id",
                f"{source}_{index + 1:03d}"
            )
        )
    )

    alpha_type = safe_text(
        item.get(
            "alpha_type",
            infer_alpha_library_type(
                expression,
                item.get(
                    "category"
                ),
                name
            )
        )
    )

    quality_score = safe_float(
        item.get(
            "quality_score",
            item.get(
                "score",
                item.get(
                    "fitness",
                    0.0
                )
            )
        ),
        0.0
    )

    can_support_decision = bool(
        item.get(
            "can_support_decision",
            quality_score >= 65
        )
    )

    can_support_portfolio = bool(
        item.get(
            "can_support_portfolio",
            quality_score >= 72
        )
    )

    return {
        "alpha_id":
            alpha_id,

        "name":
            name,

        "source":
            source,

        "alpha_type":
            alpha_type,

        "category":
            safe_text(
                item.get(
                    "category",
                    alpha_type
                )
            ),

        "expression":
            expression,

        "factor_idea":
            safe_text(
                item.get(
                    "factor_logic",
                    item.get(
                        "factor_idea",
                        item.get(
                            "description",
                            item.get(
                                "reason",
                                "外部 Alpha 样本，等待人工解释和自有数据验证。"
                            )
                        )
                    )
                )
            ),

        "where_it_works":
            safe_text(
                item.get(
                    "where_it_works",
                    "待确认作用位置"
                )
            ),

        "portfolio_use":
            safe_text(
                item.get(
                    "portfolio_use",
                    "可作为研究证据进入决策单，但不能单独触发模拟买入。"
                )
            ),

        "market_fit":
            safe_text(
                item.get(
                    "market_regime_fit",
                    item.get(
                        "market_fit",
                        alpha_library_market_fit(
                            alpha_type
                        )
                    )
                )
            ),

        "theme_tags":
            item.get(
                "theme_tags",
                alpha_library_theme_tags(
                    alpha_type
                )
            ),

        "theme_support":
            item.get(
                "theme_support",
                []
            ),

        "symbol_support":
            item.get(
                "symbol_support",
                item.get(
                    "symbols",
                    []
                )
            ),

        "risk_notes":
            item.get(
                "risk_notes",
                item.get(
                    "failure_modes",
                    alpha_library_risk_notes(
                        alpha_type,
                        source
                    )
                )
            ),

        "failure_modes":
            item.get(
                "failure_modes",
                []
            ),

        "status":
            alpha_library_status(
                source,
                quality_score,
                can_support_decision,
                can_support_portfolio
            ),

        "quality_score":
            round(
                quality_score,
                2
            ),

        "can_support_decision":
            can_support_decision,

        "can_support_portfolio":
            can_support_portfolio,

        "usable_in_yaoheng":
            source == "yaoheng_internal",

        "migration_required":
            source != "yaoheng_internal",

        "migration_plan":
            item.get(
                "yaoheng_migration_plan",
                item.get(
                    "migration_plan",
                    [
                        "先解释因子逻辑，再迁移到曜衡可计算字段，并用自有数据回测。"
                    ]
                )
            ),

        "raw_status":
            item.get(
                "status",
                item.get(
                    "decision_role",
                    "--"
                )
            ),

        "reason":
            safe_text(
                item.get(
                    "reason",
                    "该 Alpha 已进入曜衡 Alpha 库候选区，等待进一步验证。"
                )
            )
    }


def load_worldquant_forum_alpha_definitions():
    payload = load_json_payload(
        WORLDQUANT_FORUM_ALPHA_FILE
    )

    rows = extract_alpha_rows_from_payload(
        payload
    )

    return [
        normalize_external_alpha_row(
            item,
            index,
            "worldquant_forum"
        )
        for index, item in enumerate(
            rows
        )
    ]


def load_alpha_research_bridge_definitions():
    payload = load_json_payload(
        ALPHA_RESEARCH_BRIDGE_FILE
    )

    rows = extract_alpha_rows_from_payload(
        payload
    )

    return [
        normalize_external_alpha_row(
            item,
            index,
            "alpha_research_bridge"
        )
        for index, item in enumerate(
            rows
        )
    ]


def build_alpha_library_definitions():
    rows = []

    rows.extend(
        build_internal_alpha_definition_rows()
    )

    rows.extend(
        load_worldquant_forum_alpha_definitions()
    )

    rows.extend(
        load_alpha_research_bridge_definitions()
    )

    deduped = []
    seen = set()

    for item in rows:
        key = (
            item.get(
                "source"
            ),
            item.get(
                "alpha_id"
            ),
            item.get(
                "expression"
            )
        )

        if key in seen:
            continue

        seen.add(
            key
        )

        deduped.append(
            item
        )

    return deduped


def build_alpha_library_summary(
    alpha_definitions,
    symbol_rows
):
    source_counts = {}
    type_counts = {}

    for item in alpha_definitions:
        source = item.get(
            "source",
            "unknown"
        )

        alpha_type = item.get(
            "alpha_type",
            "未分类 Alpha"
        )

        source_counts[
            source
        ] = source_counts.get(
            source,
            0
        ) + 1

        type_counts[
            alpha_type
        ] = type_counts.get(
            alpha_type,
            0
        ) + 1

    return {
        "module_version":
            MODULE_VERSION,

        "alpha_definition_count":
            len(
                alpha_definitions
            ),

        "internal_alpha_count":
            source_counts.get(
                "yaoheng_internal",
                0
            ),

        "worldquant_forum_count":
            source_counts.get(
                "worldquant_forum",
                0
            ),

        "worldquant_brain_count":
            (
                source_counts.get(
                    "worldquant_brain",
                    0
                )
                +
                source_counts.get(
                    "worldquant_brain_submitted",
                    0
                )
            ),

        "bridge_candidate_count":
            (
                source_counts.get(
                    "alpha_research_bridge",
                    0
                )
                +
                source_counts.get(
                    "worldquant_brain",
                    0
                )
                +
                source_counts.get(
                    "worldquant_brain_submitted",
                    0
                )
            ),

        "symbol_alpha_score_count":
            len(
                symbol_rows
            ),

        "decision_support_count":
            sum(
                1
                for item in alpha_definitions
                if item.get(
                    "can_support_decision"
                )
            ),

        "portfolio_support_count":
            sum(
                1
                for item in alpha_definitions
                if item.get(
                    "can_support_portfolio"
                )
            ),

        "source_counts":
            source_counts,

        "type_counts":
            type_counts,

        "worldquant_forum_file":
            str(
                WORLDQUANT_FORUM_ALPHA_FILE
            ),

        "message":
            (
                f"内部 Alpha 库已生成：定义 {len(alpha_definitions)} 条，"
                f"个股评分 {len(symbol_rows)} 条。"
            )
    }


def build_internal_alpha_library_snapshot(
    window_days=
        DEFAULT_WINDOW_DAYS,

    limit=
        DEFAULT_LIMIT,

    persist=
        True
):
    """
    构建曜衡统一内部 Alpha 库快照。

    包含：
    - 内部 Alpha 定义；
    - WorldQuant Forum 手动样本；
    - alpha_research_bridge.py 输出候选；
    - 当前基于历史研究指标计算出的个股 Alpha 分数。
    """
    score_snapshot = build_internal_alpha_snapshot(
        window_days=
            window_days,

        limit=
            limit
    )

    symbol_rows = (
        score_snapshot.get(
            "rows",
            []
        )
        if score_snapshot.get(
            "ok"
        )
        else []
    )

    alpha_definitions = build_alpha_library_definitions()

    report = {
        "ok":
            score_snapshot.get(
                "ok",
                True
            ),

        "module":
            "internal_alpha_library",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            "曜衡内部 Alpha 库快照已生成",

        "generated_at":
            now_text(),

        "window_days":
            window_days,

        "limit":
            limit,

        "summary":
            build_alpha_library_summary(
                alpha_definitions,
                symbol_rows
            ),

        "registry":
            score_snapshot.get(
                "registry",
                [
                    asdict(
                        item
                    )
                    for item in ALPHA_REGISTRY
                ]
            ),

        "alpha_definitions":
            alpha_definitions,

        "symbol_alpha_scores":
            symbol_rows,

        "source_snapshot":
            {
                "internal_score_snapshot":
                    score_snapshot.get(
                        "summary",
                        {}
                    ),

                "worldquant_forum_file":
                    str(
                        WORLDQUANT_FORUM_ALPHA_FILE
                    ),

                "alpha_research_bridge_file":
                    str(
                        ALPHA_RESEARCH_BRIDGE_FILE
                    )
            },

        "notes": [
            "内部 Alpha 库是曜衡自己的研究资产库。",
            "WorldQuant Forum / Brain Alpha 只能作为外部灵感，不能直接作为买入信号。",
            "Alpha 进入组合仓位前，需要经过自有数据验证、回测、风险约束和低回撤过滤。",
            "symbol_alpha_scores 是当前个股层面的内部 Alpha 计算结果。",
            "alpha_definitions 是可展示、可管理、可继续迁移的 Alpha 研究资产。"
        ]
    }

    if persist:
        INTERNAL_ALPHA_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        LATEST_INTERNAL_ALPHA_FILE.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

    return report


def get_internal_alpha_library_latest():
    payload = load_json_payload(
        LATEST_INTERNAL_ALPHA_FILE
    )

    if payload:
        return payload

    return build_internal_alpha_library_snapshot(
        persist=True
    )


def print_internal_alpha_library_report(
    report
):
    print(
        report.get(
            "message",
            "--"
        )
    )

    print()

    summary = report.get(
        "summary",
        {}
    )

    print(
        "Alpha 定义数:",
        summary.get(
            "alpha_definition_count",
            0
        )
    )

    print(
        "内部 Alpha:",
        summary.get(
            "internal_alpha_count",
            0
        )
    )

    print(
        "WorldQuant Forum:",
        summary.get(
            "worldquant_forum_count",
            0
        )
    )

    print(
        "WorldQuant Brain:",
        summary.get(
            "worldquant_brain_count",
            0
        )
    )

    print(
        "Bridge 候选:",
        summary.get(
            "bridge_candidate_count",
            0
        )
    )

    print(
        "个股 Alpha 评分:",
        summary.get(
            "symbol_alpha_score_count",
            0
        )
    )

    print()

    print(
        "Alpha 定义前 10："
    )

    for item in report.get(
        "alpha_definitions",
        []
    )[
        :
        10
    ]:
        print(
            f"{item.get('alpha_id', '--'):<32} | "
            f"{item.get('source', '--'):<22} | "
            f"{item.get('alpha_type', '--'):<16} | "
            f"{item.get('status', '--')}"
        )

    print()

    print(
        "快照已保存："
    )

    print(
        LATEST_INTERNAL_ALPHA_FILE
    )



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

    print()
    print(
        "="
        *
        72
    )
    print()

    library_report = build_internal_alpha_library_snapshot(
        persist=True
    )

    print_internal_alpha_library_report(
        library_report
    )
