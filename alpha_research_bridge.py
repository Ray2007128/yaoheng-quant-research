import datetime
import json
import math
import re
from pathlib import Path


# ============================================================
# 曜衡 AI 投研台：Alpha 研究桥接层
#
# 版本：v1.0.0
#
# 目标：
# 1. 把 WorldQuant Brain / 内部 Alpha 研究结果转化为决策单可用的研究证据。
# 2. 不把 Alpha 直接当成买入信号。
# 3. 识别 Alpha 类型：动量、反转、量价、基本面、质量、估值、风险等。
# 4. 输出 Alpha 对主题、个股、组合仓位的“辅助贡献”。
# 5. 为后续 internal_alpha_library.py、decision_engine.py、portfolio_allocator.py 提供统一结构。
#
# 注意：
# - 本模块只用于研究模拟。
# - 不执行真实交易。
# - 不构成投资建议。
# ============================================================


MODULE_VERSION = "1.1.0"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 路径
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

DATA_DIR = (
    BASE_DIR
    /
    "data"
)

ALPHA_RESEARCH_DIR = (
    DATA_DIR
    /
    "alpha_research"
)

LATEST_BRIDGE_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "alpha_research_bridge_latest.json"
)

WORLDQUANT_BRAIN_ALPHA_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "worldquant_brain_alphas_latest.json"
)

WORLDQUANT_FORUM_ALPHA_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "worldquant_forum_alphas.json"
)


# ============================================================
# 默认参数
# ============================================================

MAX_ALPHA_ROWS = 200

MAX_BRIDGE_ROWS = 80

MAX_SYMBOL_HINTS = 20

MIN_USABLE_ALPHA_SCORE = 55.0

MIN_DECISION_SUPPORT_SCORE = 65.0

MIN_PORTFOLIO_SUPPORT_SCORE = 72.0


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


def today_text():
    return (
        datetime.datetime.now()
        .strftime(
            "%Y-%m-%d"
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

        number = float(
            value
        )

        if not math.isfinite(
            number
        ):
            return default

        return number

    except Exception:
        return default


def safe_int(
    value,
    default=0
):
    try:
        if value in (
            None,
            "",
            "--"
        ):
            return default

        return int(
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


def round_number(
    value,
    digits=2
):
    return round(
        safe_float(
            value
        ),
        digits
    )


def as_list(
    value
):
    if isinstance(
        value,
        list
    ):
        return value

    return []


def clean_text(
    value,
    fallback="--"
):
    text = str(
        value
        or
        ""
    ).strip()

    return text if text else fallback


def normalize_symbol(
    value
):
    return str(
        value
        or
        ""
    ).strip().upper()


def unique_list(
    values
):
    seen = set()
    output = []

    for value in values or []:
        clean = str(
            value
            or
            ""
        ).strip()

        if not clean:
            continue

        if clean in seen:
            continue

        seen.add(
            clean
        )

        output.append(
            clean
        )

    return output


# ============================================================
# Alpha 来源读取
# ============================================================

def load_json_file(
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


def discover_alpha_source_files():
    candidates = [
        WORLDQUANT_BRAIN_ALPHA_FILE,
        WORLDQUANT_FORUM_ALPHA_FILE,
        DATA_DIR / "alphas" / "alpha_classifier_latest.json",
        DATA_DIR / "alphas" / "brain_alphas_latest.json",
        DATA_DIR / "alpha_classifier_latest.json",
        DATA_DIR / "brain_alphas_latest.json",
        DATA_DIR / "alpha_factory" / "alpha_factory_latest.json",
        DATA_DIR / "mutations" / "alpha_mutations_latest.json"
    ]

    existing = []

    for path in candidates:
        if path.exists():
            existing.append(
                path
            )

    return existing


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

    possible_keys = [
        "alphas",
        "rows",
        "items",
        "results",
        "classified_alphas",
        "latest_alphas",
        "latest_mutations",
        "candidates",
        "forum_alphas"
    ]

    rows = []

    for key in possible_keys:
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

    summary = payload.get(
        "summary"
    )

    if isinstance(
        summary,
        dict
    ):
        for key in possible_keys:
            value = summary.get(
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


def deduplicate_alpha_rows(
    rows
):
    """
    去重 Alpha 来源。

    说明：
    - worldquant_brain_alphas_latest.json 里可能同时有 rows 和 alphas；
    - 两个字段内容可能完全相同；
    - 这里用 source + alpha_id + expression 作为主去重键；
    - 如果 expression 为空，则用 source + alpha_id 去重。
    """
    output = []

    seen = set()

    for item in rows or []:
        if not isinstance(
            item,
            dict
        ):
            continue

        source = str(
            item.get(
                "source",
                ""
            )
            or
            ""
        ).strip()

        item_alpha_id = str(
            item.get(
                "alpha_id",
                item.get(
                    "id",
                    ""
                )
            )
            or
            ""
        ).strip()

        expression = str(
            item.get(
                "expression",
                item.get(
                    "alpha_expression",
                    item.get(
                        "formula",
                        ""
                    )
                )
            )
            or
            ""
        ).strip()

        if expression:
            key = (
                source,
                item_alpha_id,
                expression
            )
        else:
            key = (
                source,
                item_alpha_id
            )

        if key in seen:
            continue

        seen.add(
            key
        )

        output.append(
            item
        )

    return output


def load_alpha_rows(
    alpha_rows=None
):
    if isinstance(
        alpha_rows,
        list
    ):
        return deduplicate_alpha_rows(
            [
                item
                for item in alpha_rows
                if isinstance(
                    item,
                    dict
                )
            ]
        )[
            :
            MAX_ALPHA_ROWS
        ]

    rows = []

    for path in discover_alpha_source_files():
        payload = load_json_file(
            path
        )

        rows.extend(
            extract_alpha_rows_from_payload(
                payload
            )
        )

    return deduplicate_alpha_rows(
        rows
    )[
        :
        MAX_ALPHA_ROWS
    ]


# ============================================================
# Alpha 表达式解析
# ============================================================

def alpha_expression(
    item
):
    return clean_text(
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


def alpha_id(
    item,
    index=0
):
    return clean_text(
        item.get(
            "id",
            item.get(
                "alpha_id",
                item.get(
                    "name",
                    f"alpha_{index + 1}"
                )
            )
        )
    )


def alpha_status(
    item
):
    return clean_text(
        item.get(
            "status",
            item.get(
                "category",
                item.get(
                    "recommendation",
                    "unknown"
                )
            )
        )
    )


def expression_tokens(
    expression
):
    text = str(
        expression
        or
        ""
    ).lower()

    return set(
        re.findall(
            r"[a-zA-Z_][a-zA-Z0-9_]*",
            text
        )
    )


def contains_any(
    tokens,
    words
):
    return any(
        word in tokens
        for word in words
    )


def infer_alpha_type(
    expression,
    item=None
):
    tokens = expression_tokens(
        expression
    )

    text = str(
        expression
        or
        ""
    ).lower()

    if contains_any(
        tokens,
        [
            "ts_rank",
            "rank",
            "delta",
            "returns",
            "momentum",
            "adv"
        ]
    ):
        if (
            "delta" in tokens
            or
            "returns" in tokens
            or
            "ts_rank" in tokens
        ):
            return "动量 / 趋势"

    if contains_any(
        tokens,
        [
            "volume",
            "vwap",
            "adv20",
            "adv60",
            "turnover"
        ]
    ):
        return "量价 / 流动性"

    if contains_any(
        tokens,
        [
            "earnings",
            "eps",
            "income",
            "sales",
            "revenue",
            "profit",
            "operating"
        ]
    ):
        return "基本面增长"

    if contains_any(
        tokens,
        [
            "book",
            "value",
            "dividend",
            "yield",
            "assets",
            "liabilities"
        ]
    ):
        return "估值 / 股息"

    if contains_any(
        tokens,
        [
            "debt",
            "quality",
            "margin",
            "roe",
            "roa",
            "cashflow"
        ]
    ):
        return "质量 / 财务稳健"

    if contains_any(
        tokens,
        [
            "stddev",
            "volatility",
            "beta",
            "drawdown"
        ]
    ):
        return "风险 / 波动率"

    if (
        "-" in text
        and
        contains_any(
            tokens,
            [
                "close",
                "open",
                "high",
                "low"
            ]
        )
    ):
        return "反转 / 均值回归"

    category = str(
        (item or {}).get(
            "category",
            ""
        )
    )

    if "value" in category.lower():
        return "估值 / 股息"

    if "momentum" in category.lower():
        return "动量 / 趋势"

    return "未分类 Alpha"


def infer_alpha_horizon(
    expression
):
    text = str(
        expression
        or
        ""
    ).lower()

    windows = [
        safe_int(
            item,
            0
        )
        for item in re.findall(
            r"\b(\d{1,3})\b",
            text
        )
    ]

    windows = [
        item
        for item in windows
        if item > 0
    ]

    if not windows:
        return "未知周期"

    max_window = max(
        windows
    )

    if max_window <= 10:
        return "短周期"

    if max_window <= 60:
        return "中周期"

    return "长周期"


def infer_market_fit(
    alpha_type
):
    mapping = {
        "动量 / 趋势":
            "趋势市场、风险偏好改善、主线扩散阶段",

        "量价 / 流动性":
            "成交量放大、资金集中、主题轮动活跃阶段",

        "基本面增长":
            "盈利改善、产业景气上行、估值仍可接受阶段",

        "估值 / 股息":
            "防御市场、利率下行、高波回撤控制阶段",

        "质量 / 财务稳健":
            "高波风险、防御模式、盈利确定性优先阶段",

        "风险 / 波动率":
            "市场不稳定、需要过滤高回撤或高拥挤标的阶段",

        "反转 / 均值回归":
            "震荡市场、短线过度反应、非单边趋势阶段"
    }

    return mapping.get(
        alpha_type,
        "需要结合市场状态二次验证"
    )


def infer_theme_tags(
    alpha_type,
    expression
):
    text = str(
        expression
        or
        ""
    ).lower()

    tags = []

    if alpha_type in (
        "动量 / 趋势",
        "量价 / 流动性"
    ):
        tags.extend(
            [
                "强主线",
                "高成交",
                "趋势扩散"
            ]
        )

    if alpha_type in (
        "估值 / 股息",
        "质量 / 财务稳健"
    ):
        tags.extend(
            [
                "低回撤",
                "防御资产",
                "现金流质量"
            ]
        )

    if alpha_type == "基本面增长":
        tags.extend(
            [
                "盈利改善",
                "产业景气",
                "中期主线"
            ]
        )

    if alpha_type == "风险 / 波动率":
        tags.extend(
            [
                "风控过滤",
                "回撤控制",
                "拥挤度观察"
            ]
        )

    if "dividend" in text or "yield" in text:
        tags.append(
            "高股息"
        )

    if "volume" in text or "vwap" in text:
        tags.append(
            "成交确认"
        )

    return unique_list(
        tags
    )


# ============================================================
# Alpha 质量评分
# ============================================================

def score_metric_component(
    value,
    positive_threshold,
    max_threshold,
    negative_allowed=True
):
    number = safe_float(
        value,
        0.0
    )

    if not negative_allowed and number < 0:
        return 0.0

    if number <= 0:
        return 35.0

    if number >= max_threshold:
        return 100.0

    if number >= positive_threshold:
        return 70.0 + (
            number
            -
            positive_threshold
        ) / max(
            0.0001,
            max_threshold
            -
            positive_threshold
        ) * 30.0

    return clamp(
        35.0
        +
        number
        /
        max(
            0.0001,
            positive_threshold
        )
        *
        35.0,
        0.0,
        70.0
    )


def turnover_component(
    value
):
    turnover = safe_float(
        value,
        0.0
    )

    if turnover <= 0:
        return 50.0

    if 0.02 <= turnover <= 0.35:
        return 90.0

    if 0.35 < turnover <= 0.70:
        return 70.0

    if turnover > 0.70:
        return 45.0

    return 60.0


def infer_alpha_quality_score(
    item
):
    sharpe = item.get(
        "sharpe"
    )

    fitness = item.get(
        "fitness"
    )

    turnover = item.get(
        "turnover"
    )

    sharpe_component = score_metric_component(
        sharpe,
        positive_threshold=1.0,
        max_threshold=2.5
    )

    fitness_component = score_metric_component(
        fitness,
        positive_threshold=0.8,
        max_threshold=2.0
    )

    turnover_score = turnover_component(
        turnover
    )

    status_text = alpha_status(
        item
    )

    status_bonus = 0.0

    status_text_lower = str(
        status_text
        or
        ""
    ).lower()

    if (
        "可提交" in status_text
        or
        "可用" in status_text
        or
        "active" in status_text_lower
        or
        "submitted" in status_text_lower
        or
        "approved" in status_text_lower
    ):
        status_bonus += 8.0

    if "潜力" in status_text:
        status_bonus += 3.0

    if "失败" in status_text or "回避" in status_text:
        status_bonus -= 12.0

    score = (
        sharpe_component
        *
        0.38
        +
        fitness_component
        *
        0.38
        +
        turnover_score
        *
        0.18
        +
        50.0
        *
        0.06
        +
        status_bonus
    )

    return clamp(
        score,
        0.0,
        100.0
    )


def alpha_confidence_level(
    score
):
    score = safe_float(
        score
    )

    if score >= 78:
        return "high"

    if score >= 62:
        return "medium"

    return "low"


def alpha_decision_role(
    score
):
    score = safe_float(
        score
    )

    if score >= MIN_PORTFOLIO_SUPPORT_SCORE:
        return "可作为组合仓位辅助证据"

    if score >= MIN_DECISION_SUPPORT_SCORE:
        return "可作为决策单辅助观察"

    if score >= MIN_USABLE_ALPHA_SCORE:
        return "可进入内部 Alpha 观察池"

    return "暂不进入决策"


def alpha_portfolio_effect(
    score,
    alpha_type
):
    score = safe_float(
        score
    )

    if score < MIN_DECISION_SUPPORT_SCORE:
        return {
            "can_boost_position":
                False,

            "position_score_adjustment":
                0.0,

            "risk_adjustment":
                0.0,

            "message":
                "Alpha 质量分不足，暂不影响组合仓位。"
        }

    boost = clamp(
        (
            score
            -
            MIN_DECISION_SUPPORT_SCORE
        )
        /
        35.0
        *
        8.0,
        0.0,
        8.0
    )

    risk_adjustment = 0.0

    if alpha_type in (
        "质量 / 财务稳健",
        "估值 / 股息",
        "风险 / 波动率"
    ):
        risk_adjustment = 3.0

    if alpha_type in (
        "动量 / 趋势",
        "量价 / 流动性"
    ):
        risk_adjustment = -1.5

    return {
        "can_boost_position":
            score >= MIN_PORTFOLIO_SUPPORT_SCORE,

        "position_score_adjustment":
            round_number(
                boost
            ),

        "risk_adjustment":
            round_number(
                risk_adjustment
            ),

        "message":
            "Alpha 可作为组合仓位辅助项，但不能单独触发买入。"
    }


# ============================================================
# 个股 / 主题映射占位
# ============================================================

def extract_symbol_hints_from_expression(
    expression
):
    text = str(
        expression
        or
        ""
    )

    symbols = re.findall(
        r"\b[A-Z]{1,5}\b",
        text
    )

    blocked = {
        "AND",
        "OR",
        "NOT",
        "IF",
        "RANK",
        "SUM",
        "MAX",
        "MIN",
        "STD",
        "EPS",
        "ROE",
        "ROA"
    }

    return [
        item
        for item in unique_list(
            symbols
        )
        if item not in blocked
    ][
        :
        MAX_SYMBOL_HINTS
    ]


def infer_symbol_support(
    item,
    expression
):
    explicit = []

    for key in (
        "symbols",
        "symbol",
        "tickers",
        "related_symbols"
    ):
        value = item.get(
            key
        )

        if isinstance(
            value,
            list
        ):
            explicit.extend(
                value
            )

        elif value:
            explicit.append(
                value
            )

    expression_hints = extract_symbol_hints_from_expression(
        expression
    )

    return unique_list(
        [
            normalize_symbol(
                item
            )
            for item in explicit
        ]
        +
        expression_hints
    )[
        :
        MAX_SYMBOL_HINTS
    ]


def infer_theme_support(
    alpha_type,
    theme_tags
):
    if alpha_type == "动量 / 趋势":
        return [
            "AI / 科技",
            "半导体 / 电子",
            "加密 / 数字",
            "强趋势主线"
        ]

    if alpha_type == "量价 / 流动性":
        return [
            "成交额集中方向",
            "主线扩散方向",
            "短线资金活跃主题"
        ]

    if alpha_type == "估值 / 股息":
        return [
            "高股息",
            "电力 / 公用",
            "防御资产"
        ]

    if alpha_type == "质量 / 财务稳健":
        return [
            "低回撤质量股",
            "现金流稳定方向",
            "防御配置"
        ]

    if alpha_type == "基本面增长":
        return [
            "盈利改善方向",
            "产业景气主线",
            "中期成长"
        ]

    if alpha_type == "风险 / 波动率":
        return [
            "风控过滤",
            "拥挤度判断",
            "高波动约束"
        ]

    if theme_tags:
        return theme_tags

    return [
        "待映射主题"
    ]




# ============================================================
# Alpha 研究命名与解释
# ============================================================

def normalize_alpha_source(
    item
):
    source = str(
        item.get(
            "source",
            ""
        )
        or
        ""
    ).strip().lower()

    status = str(
        item.get(
            "status",
            ""
        )
        or
        ""
    ).strip().lower()

    if source == "worldquant_brain" and status == "active":
        return "worldquant_brain_submitted"

    if "worldquant_brain" in source:
        return "worldquant_brain"

    if "forum" in source:
        return "worldquant_forum"

    if "yaoheng" in source or "internal" in source:
        return "yaoheng_internal"

    return source or "worldquant_or_internal_alpha"


def expression_has(
    expression,
    keyword
):
    return (
        keyword.lower()
        in
        str(
            expression
            or
            ""
        ).lower()
    )


def detect_expression_features(
    expression
):
    text = str(
        expression
        or
        ""
    ).lower()

    features = {
        "uses_group_rank":
            "group_rank" in text,

        "uses_industry_neutral_logic":
            "industry" in text or "subindustry" in text or "sector" in text,

        "uses_ts_delta":
            "ts_delta" in text or "delta(" in text,

        "uses_returns":
            "returns" in text,

        "uses_volume":
            "volume" in text or "adv" in text,

        "uses_vwap":
            "vwap" in text,

        "uses_ts_rank":
            "ts_rank" in text,

        "uses_ts_zscore":
            "ts_zscore" in text or "zscore" in text,

        "uses_rank":
            "rank" in text,

        "uses_close":
            "close" in text,

        "uses_open_high_low":
            (
                "open" in text
                or
                "high" in text
                or
                "low" in text
            )
    }

    return features


def infer_research_name(
    expression,
    alpha_type,
    item=None
):
    item = item or {}

    explicit_name = str(
        item.get(
            "research_name",
            item.get(
                "name",
                ""
            )
        )
        or
        ""
    ).strip()

    if explicit_name and not explicit_name.lower().startswith("brain alpha"):
        return explicit_name

    features = detect_expression_features(
        expression
    )

    scope = "行业内" if features["uses_industry_neutral_logic"] else "横截面"

    if features["uses_ts_delta"] and features["uses_close"]:
        if features["uses_group_rank"]:
            return f"{scope}中期价格变化 Alpha"

        return "中期价格变化 Alpha"

    if features["uses_returns"] and features["uses_group_rank"]:
        return f"{scope}收益相对强度 Alpha"

    if features["uses_volume"] and features["uses_ts_zscore"]:
        return f"{scope}成交量异常确认 Alpha"

    if features["uses_volume"]:
        return f"{scope}量价活跃度 Alpha"

    if features["uses_vwap"] and features["uses_ts_rank"]:
        return "VWAP 价格位置 Alpha"

    if features["uses_vwap"]:
        return "成交均价结构 Alpha"

    if alpha_type == "动量 / 趋势":
        return f"{scope}趋势动量 Alpha"

    if alpha_type == "量价 / 流动性":
        return f"{scope}量价确认 Alpha"

    if alpha_type == "反转 / 均值回归":
        return f"{scope}均值修复 Alpha"

    if alpha_type == "风险 / 波动率":
        return "风险过滤 Alpha"

    return f"{scope}未分类研究 Alpha"


def infer_alpha_direction(
    expression,
    alpha_type
):
    features = detect_expression_features(
        expression
    )

    if features["uses_group_rank"] and features["uses_ts_delta"] and features["uses_close"]:
        return "行业内相对强度 / 中期价格变化"

    if features["uses_group_rank"] and features["uses_returns"]:
        return "行业内收益相对强弱"

    if features["uses_ts_zscore"] and features["uses_volume"]:
        return "成交量异常 / 资金活跃度"

    if features["uses_vwap"] and features["uses_ts_rank"]:
        return "VWAP 价格位置 / 成交价格结构"

    if features["uses_volume"]:
        return "量价确认 / 流动性变化"

    return alpha_type


def build_factor_logic(
    expression,
    alpha_type
):
    features = detect_expression_features(
        expression
    )

    parts = []

    if features["uses_group_rank"]:
        parts.append(
            "使用 group_rank，说明该 Alpha 主要在行业、子行业或板块内部做横截面排序，而不是简单全市场比较。"
        )

    if features["uses_ts_delta"] and features["uses_close"]:
        parts.append(
            "使用价格变化项，例如 ts_delta(close, N)，用于捕捉一段时间内价格变化，偏中期动量或相对强度逻辑。"
        )

    if features["uses_returns"]:
        parts.append(
            "使用 returns，说明它关注历史收益表现，通常用于趋势、反转或横截面强弱排序。"
        )

    if features["uses_ts_zscore"]:
        parts.append(
            "使用 ts_zscore，说明它关注当前变量相对历史均值的异常程度。"
        )

    if features["uses_volume"]:
        parts.append(
            "包含 volume / adv 等成交量字段，说明它会考虑资金活跃度或量价确认。"
        )

    if features["uses_vwap"]:
        parts.append(
            "包含 vwap，说明它关注成交均价和价格位置结构。"
        )

    if not parts:
        parts.append(
            f"该 Alpha 暂被归类为“{alpha_type}”，需要后续人工进一步解释表达式逻辑。"
        )

    return " ".join(
        parts
    )


def infer_where_it_works(
    expression,
    alpha_type
):
    features = detect_expression_features(
        expression
    )

    if features["uses_group_rank"] and features["uses_industry_neutral_logic"]:
        return "行业内横截面选股、主线行业内部个股排序、同板块标的强弱比较"

    if alpha_type == "量价 / 流动性":
        return "成交量确认、资金活跃主题识别、短线主线扩散观察"

    if alpha_type == "动量 / 趋势":
        return "趋势市场、强主线内部标的筛选、中期相对强度排序"

    if alpha_type == "估值 / 股息":
        return "防御配置、高股息资产筛选、低回撤组合底仓"

    if alpha_type == "风险 / 波动率":
        return "高波风险过滤、组合回撤控制、拥挤交易降权"

    if alpha_type == "反转 / 均值回归":
        return "震荡市场、短线过度反应修复、板块内部轮动"

    return "Alpha 研究观察池，需要结合市场状态和回测结果确定作用位置"


def infer_portfolio_use(
    expression,
    alpha_type,
    quality_score
):
    features = detect_expression_features(
        expression
    )

    if quality_score < MIN_DECISION_SUPPORT_SCORE:
        return "仅进入观察池，暂不影响组合仓位。"

    if features["uses_group_rank"] and features["uses_industry_neutral_logic"]:
        return "可作为主题内部个股排序的加分项，但不能单独决定仓位。"

    if alpha_type == "量价 / 流动性":
        return "可作为行情确认和资金活跃度加分项，需要叠加拥挤度约束。"

    if alpha_type in (
        "估值 / 股息",
        "质量 / 财务稳健",
        "风险 / 波动率"
    ):
        return "可作为低回撤组合的风控或防御加分项。"

    if alpha_type == "动量 / 趋势":
        return "可作为趋势确认加分项，但高波阶段需要降低权重。"

    return "可作为研究证据进入决策单，但不能单独触发模拟买入。"


def infer_failure_modes(
    expression,
    alpha_type
):
    features = detect_expression_features(
        expression
    )

    modes = []

    if features["uses_group_rank"]:
        modes.append(
            "行业内部结构突然反转时可能失效。"
        )

    if alpha_type in (
        "动量 / 趋势",
        "量价 / 流动性"
    ):
        modes.extend([
            "高拥挤趋势结束时容易回撤。",
            "市场风险偏好突然下降时可能快速失效。"
        ])

    if alpha_type == "反转 / 均值回归":
        modes.append(
            "单边趋势行情中容易逆势。"
        )

    if features["uses_volume"]:
        modes.append(
            "成交量异常可能来自一次性事件，持续性不足。"
        )

    if not modes:
        modes.append(
            "缺少足够上下文时，需要通过自有数据回测识别失效场景。"
        )

    return unique_list(
        modes
    )


def build_yaoheng_migration_plan(
    expression,
    alpha_type
):
    features = detect_expression_features(
        expression
    )

    steps = []

    if features["uses_group_rank"] and features["uses_industry_neutral_logic"]:
        steps.append(
            "先建立曜衡主题 / 行业映射表，在同主题或同行业内做 percentile rank。"
        )

    if features["uses_ts_delta"] and features["uses_close"]:
        steps.append(
            "用 Alpaca 日线计算对应窗口的价格变化或区间收益。"
        )

    if features["uses_returns"]:
        steps.append(
            "用自有历史收益序列复现 returns 因子，并验证 1 日、5 日、20 日后续表现。"
        )

    if features["uses_volume"]:
        steps.append(
            "用 Alpaca 成交量计算相对成交量、成交量 z-score 或 adv 比值。"
        )

    if features["uses_vwap"]:
        steps.append(
            "若数据支持 VWAP，则复现 VWAP 位置；若不支持，先用典型价格或日内均价近似。"
        )

    if not steps:
        steps.append(
            "先人工解释表达式，再拆成曜衡可计算字段并做自有数据回测。"
        )

    steps.append(
        "迁移后必须进入 internal_alpha_library.py，并通过低回撤、换手、拥挤度和组合相关性检查。"
    )

    return steps


def build_alpha_research_profile(
    expression,
    alpha_type,
    item,
    quality_score
):
    research_name = infer_research_name(
        expression,
        alpha_type,
        item
    )

    return {
        "research_name":
            research_name,

        "alpha_direction":
            infer_alpha_direction(
                expression,
                alpha_type
            ),

        "factor_logic":
            build_factor_logic(
                expression,
                alpha_type
            ),

        "where_it_works":
            infer_where_it_works(
                expression,
                alpha_type
            ),

        "market_regime_fit":
            infer_market_fit(
                alpha_type
            ),

        "portfolio_use":
            infer_portfolio_use(
                expression,
                alpha_type,
                quality_score
            ),

        "failure_modes":
            infer_failure_modes(
                expression,
                alpha_type
            ),

        "yaoheng_migration_plan":
            build_yaoheng_migration_plan(
                expression,
                alpha_type
            )
    }

# ============================================================
# 单条 Alpha 桥接
# ============================================================

def build_alpha_bridge_row(
    item,
    index=0
):
    expression = alpha_expression(
        item
    )

    alpha_type = infer_alpha_type(
        expression,
        item
    )

    quality_score = infer_alpha_quality_score(
        item
    )

    confidence = alpha_confidence_level(
        quality_score
    )

    theme_tags = infer_theme_tags(
        alpha_type,
        expression
    )

    symbol_support = infer_symbol_support(
        item,
        expression
    )

    theme_support = infer_theme_support(
        alpha_type,
        theme_tags
    )

    portfolio_effect = alpha_portfolio_effect(
        quality_score,
        alpha_type
    )

    research_profile = build_alpha_research_profile(
        expression,
        alpha_type,
        item,
        quality_score
    )

    source = normalize_alpha_source(
        item
    )

    return {
        "alpha_id":
            alpha_id(
                item,
                index
            ),

        "source":
            source,

        "status":
            alpha_status(
                item
            ),

        "research_name":
            research_profile.get(
                "research_name"
            ),

        "alpha_direction":
            research_profile.get(
                "alpha_direction"
            ),

        "factor_logic":
            research_profile.get(
                "factor_logic"
            ),

        "where_it_works":
            research_profile.get(
                "where_it_works"
            ),

        "market_regime_fit":
            research_profile.get(
                "market_regime_fit"
            ),

        "portfolio_use":
            research_profile.get(
                "portfolio_use"
            ),

        "failure_modes":
            research_profile.get(
                "failure_modes"
            ),

        "yaoheng_migration_plan":
            research_profile.get(
                "yaoheng_migration_plan"
            ),

        "expression":
            expression,

        "alpha_type":
            alpha_type,

        "horizon":
            infer_alpha_horizon(
                expression
            ),

        "quality_score":
            round_number(
                quality_score
            ),

        "confidence_level":
            confidence,

        "decision_role":
            alpha_decision_role(
                quality_score
            ),

        "market_fit":
            infer_market_fit(
                alpha_type
            ),

        "theme_tags":
            theme_tags,

        "theme_support":
            theme_support,

        "symbol_support":
            symbol_support,

        "portfolio_effect":
            portfolio_effect,

        "metrics": {
            "sharpe":
                item.get(
                    "sharpe"
                ),

            "fitness":
                item.get(
                    "fitness"
                ),

            "turnover":
                item.get(
                    "turnover"
                )
        },

        "can_enter_internal_alpha_library":
            quality_score >= MIN_USABLE_ALPHA_SCORE,

        "can_support_decision":
            quality_score >= MIN_DECISION_SUPPORT_SCORE,

        "can_support_portfolio":
            quality_score >= MIN_PORTFOLIO_SUPPORT_SCORE,

        "reason":
            build_alpha_bridge_reason(
                alpha_type,
                quality_score,
                confidence,
                portfolio_effect,
                research_profile
            )
    }


def build_alpha_bridge_reason(
    alpha_type,
    quality_score,
    confidence,
    portfolio_effect,
    research_profile=None
):
    research_profile = research_profile or {}

    support_text = (
        "可辅助组合仓位"
        if portfolio_effect.get(
            "can_boost_position"
        )
        else "暂不直接影响组合仓位"
    )

    research_name = research_profile.get(
        "research_name",
        "未命名 Alpha"
    )

    where_it_works = research_profile.get(
        "where_it_works",
        "待确认作用位置"
    )

    return (
        f"“{research_name}”被识别为“{alpha_type}”，"
        f"质量分 {round_number(quality_score)}，"
        f"可信度 {confidence}，"
        f"{support_text}。"
        f"主要作用位置：{where_it_works}。"
        "它只能作为研究证据，不能单独触发买入。"
    )


# ============================================================
# 聚合摘要
# ============================================================

def build_alpha_bridge_summary(
    rows
):
    total = len(
        rows
    )

    support_decision = sum(
        1
        for item in rows
        if item.get(
            "can_support_decision"
        )
    )

    support_portfolio = sum(
        1
        for item in rows
        if item.get(
            "can_support_portfolio"
        )
    )

    internal_library = sum(
        1
        for item in rows
        if item.get(
            "can_enter_internal_alpha_library"
        )
    )

    type_counts = {}

    for item in rows:
        alpha_type = item.get(
            "alpha_type",
            "未分类 Alpha"
        )

        type_counts[
            alpha_type
        ] = type_counts.get(
            alpha_type,
            0
        ) + 1

    top_rows = sorted(
        rows,
        key=lambda item: safe_float(
            item.get(
                "quality_score"
            )
        ),
        reverse=True
    )[
        :
        8
    ]

    return {
        "alpha_count":
            total,

        "decision_support_count":
            support_decision,

        "portfolio_support_count":
            support_portfolio,

        "internal_library_candidate_count":
            internal_library,

        "type_counts":
            type_counts,

        "top_alpha_ids":
            [
                item.get(
                    "alpha_id",
                    "--"
                )
                for item in top_rows
            ],

        "message":
            (
                f"Alpha 桥接完成：共 {total} 条，"
                f"可支持决策单 {support_decision} 条，"
                f"可辅助组合仓位 {support_portfolio} 条。"
            )
    }


def build_alpha_research_bridge_snapshot(
    alpha_rows=None,
    persist=True
):
    raw_rows = load_alpha_rows(
        alpha_rows=
            alpha_rows
    )

    bridge_rows = []

    for index, item in enumerate(
        raw_rows[
            :
            MAX_ALPHA_ROWS
        ]
    ):
        bridge_rows.append(
            build_alpha_bridge_row(
                item,
                index=index
            )
        )

    bridge_rows.sort(
        key=lambda item: safe_float(
            item.get(
                "quality_score"
            )
        ),
        reverse=True
    )

    bridge_rows = bridge_rows[
        :
        MAX_BRIDGE_ROWS
    ]

    report = {
        "ok":
            True,

        "module":
            "alpha_research_bridge",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            "Alpha 研究桥接快照已生成",

        "generated_at":
            now_text(),

        "bridge_date":
            today_text(),

        "summary":
            build_alpha_bridge_summary(
                bridge_rows
            ),

        "rows":
            bridge_rows,

        "notes": [
            "Alpha 研究桥接层只提供研究证据，不直接触发真实交易。",
            "WorldQuant Alpha 不直接等同于 Alpaca 自有数据上的买卖信号。",
            "后续需要把高质量 Alpha 迁移到 internal_alpha_library.py 并在自有数据上回测。",
            "组合仓位只能把 Alpha 作为辅助加减分，不允许单一 Alpha 决定仓位。"
        ]
    }

    if persist:
        ALPHA_RESEARCH_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        LATEST_BRIDGE_FILE.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

    return report


# ============================================================
# 终端输出
# ============================================================

def print_alpha_research_bridge_report(
    report
):
    print(
        report.get(
            "message",
            "--"
        )
    )

    print()

    if not report.get(
        "ok"
    ):
        print(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            )
        )

        return

    summary = report.get(
        "summary",
        {}
    )

    print(
        "="
        *
        72
    )

    print(
        "曜衡 Alpha 研究桥接快照"
    )

    print(
        "="
        *
        72
    )

    print(
        summary.get(
            "message",
            "--"
        )
    )

    print()

    for item in report.get(
        "rows",
        []
    )[
        :
        12
    ]:
        print(
            f"- {item.get('alpha_id', '--'):<20} | "
            f"{item.get('research_name', '--'):<24} | "
            f"{item.get('alpha_direction', item.get('alpha_type', '--')):<18} | "
            f"质量分 {item.get('quality_score', 0):>6} | "
            f"{item.get('decision_role', '--')}"
        )

    print()

    print(
        "快照已保存："
    )

    print(
        LATEST_BRIDGE_FILE
    )


# ============================================================
# 独立测试
# ============================================================

if __name__ == "__main__":
    snapshot = build_alpha_research_bridge_snapshot(
        persist=True
    )

    print_alpha_research_bridge_report(
        snapshot
    )