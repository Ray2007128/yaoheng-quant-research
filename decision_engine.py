import datetime
import json
import math
from pathlib import Path

import market_regime
import sector_rotation
import stock_scorer

try:
    import event_scoring_engine
except Exception:
    event_scoring_engine = None

try:
    import market_signal
except Exception:
    market_signal = None

try:
    import theme_strength_engine
except Exception:
    theme_strength_engine = None

try:
    import portfolio_allocator
except Exception:
    portfolio_allocator = None


# ============================================================
# 曜衡 AI 投研台：每日决策引擎 v2
#
# 功能：
# 1. 汇总市场状态、主题主线、事件评分和个股评分。
# 2. 输出每日研究模拟决策单。
# 3. 列出主线确认方向、提前铺垫方向、事件驱动方向、减仓观察和风险提示。
# 4. 为候选标的生成研究模拟仓位建议。
# 5. 保存本地 JSON 决策快照，供盘中叠加层、模拟持仓账本和后续复盘读取。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


MODULE_VERSION = "2.2.0"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 项目目录
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

DECISION_DIR = (
    BASE_DIR
    /
    "data"
    /
    "decisions"
)

LATEST_DECISION_FILE = (
    DECISION_DIR
    /
    "daily_decision_latest.json"
)


# ============================================================
# 参数设置
# ============================================================

DEFAULT_WINDOW_DAYS = 30

DEFAULT_LIMIT = 100

MAX_FOCUS_THEMES = 6

MAX_WATCH_THEMES = 8

MAX_EVENT_THEMES = 8

MAX_FOCUS_SECTORS = 5

MAX_BUY_CANDIDATES = 8

MAX_PREPARE_CANDIDATES = 10

MAX_HOLD_CANDIDATES = 20

MAX_REDUCE_CANDIDATES = 10

MAX_AVOID_CANDIDATES = 20

MAX_THEME_SYMBOLS = 12

MAX_MAINLINE_SYMBOL_POOL = 80

MAX_MAINLINE_DECISIONS = 10

MAX_MAINLINE_FOCUS = 6

MAX_MAINLINE_WATCH = 8

SECTOR_CONFIRMATION_MISSING_SCORE = 50.0


MAX_SINGLE_STOCK_WEIGHT_PCT = 8.0

MAX_PREPARE_WEIGHT_PCT = 5.0

MAX_THEME_WEIGHT_PCT = 22.0

LOW_CONFIDENCE_WEIGHT_MULTIPLIER = 0.55

MEDIUM_CONFIDENCE_WEIGHT_MULTIPLIER = 0.80

HIGH_CONFIDENCE_WEIGHT_MULTIPLIER = 1.00


# ============================================================
# 时间与通用工具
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
        clean = normalize_symbol(
            value
        )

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


def as_list(
    value
):
    if isinstance(
        value,
        list
    ):
        return value

    return []


def get_stock_score(
    item
):
    return safe_float(
        item.get(
            "stock_score",

            item.get(
                "composite_score",
                0.0
            )
        )
    )


def get_stock_symbol(
    item
):
    return normalize_symbol(
        item.get(
            "symbol"
        )
    )


# ============================================================
# 主题主线读取
# ============================================================

def build_event_scores_for_theme_engine():
    if event_scoring_engine is None:
        return []

    try:
        if hasattr(
            event_scoring_engine,
            "get_active_theme_event_scores"
        ):
            return (
                event_scoring_engine
                .get_active_theme_event_scores(
                    include_decayed=
                        True
                )
            )

        if hasattr(
            event_scoring_engine,
            "build_event_score_snapshot"
        ):
            snapshot = (
                event_scoring_engine
                .build_event_score_snapshot(
                    include_decayed=
                        True,

                    persist=
                        True
                )
            )

            return snapshot.get(
                "event_scores",
                []
            )

    except Exception:
        return []

    return []


def build_market_signal_rows_for_theme_engine():
    if market_signal is None:
        return []

    try:
        return (
            market_signal
            .get_signal_snapshot()
        )

    except Exception:
        return []


def build_theme_strength_snapshot_for_decision(
    stock_rows
):
    """
    读取主题强度快照。

    优先使用 theme_strength_engine：
    - 传入 stock_scorer 的个股 rows 作为 market_rows 的兜底输入；
    - 传入 market_signal rows；
    - 传入 event_scoring_engine 聚合后的 event_scores。

    如果主题模块不可用，则返回空结构，不影响旧版行业轮动决策。
    """
    if theme_strength_engine is None:
        return {
            "ok":
                False,

            "message":
                "theme_strength_engine 不可用",

            "major_themes":
                [],

            "subthemes":
                []
        }

    try:
        event_scores = (
            build_event_scores_for_theme_engine()
        )

        signal_rows = (
            build_market_signal_rows_for_theme_engine()
        )

        return (
            theme_strength_engine
            .build_theme_strength_snapshot(
                market_rows=
                    stock_rows,

                signal_rows=
                    signal_rows,

                event_scores=
                    event_scores,

                persist=
                    True
            )
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "主题强度快照生成失败",

            "detail":
                repr(
                    exc
                ),

            "major_themes":
                [],

            "subthemes":
                []
        }


# ============================================================
# 主题主线判断
# ============================================================

def theme_confidence_multiplier(
    confidence_level
):
    text = str(
        confidence_level
        or
        ""
    ).lower()

    if text == "high":
        return HIGH_CONFIDENCE_WEIGHT_MULTIPLIER

    if text == "medium":
        return MEDIUM_CONFIDENCE_WEIGHT_MULTIPLIER

    if text == "low":
        return LOW_CONFIDENCE_WEIGHT_MULTIPLIER

    return MEDIUM_CONFIDENCE_WEIGHT_MULTIPLIER


def theme_decision_label(
    theme
):
    today_points = safe_int(
        theme.get(
            "today_points"
        )
    )

    seven_day_points = safe_int(
        theme.get(
            "seven_day_points"
        )
    )

    event_count = safe_int(
        theme.get(
            "event_count"
        )
    )

    hot_subtheme_count = safe_int(
        theme.get(
            "hot_subtheme_count"
        )
    )

    confidence = str(
        theme.get(
            "confidence_level",
            "medium"
        )
    ).lower()

    if (
        today_points >= 4
        and
        hot_subtheme_count >= 1
        and
        confidence in (
            "high",
            "medium"
        )
    ):
        return "主线确认"

    if (
        today_points >= 3
        and
        event_count > 0
    ):
        return "事件驱动升温"

    if (
        today_points >= 2
        and
        seven_day_points >= 1
    ):
        return "提前铺垫"

    if (
        today_points <= -3
    ):
        return "回避降温"

    return "观察"


def theme_action_rank(
    label
):
    order = {
        "主线确认":
            5,

        "事件驱动升温":
            4,

        "提前铺垫":
            3,

        "观察":
            2,

        "回避降温":
            1
    }

    return order.get(
        label,
        0
    )


def build_theme_decision_row(
    theme
):
    today_points = safe_int(
        theme.get(
            "today_points"
        )
    )

    seven_day_points = safe_int(
        theme.get(
            "seven_day_points"
        )
    )

    event_score_total = safe_float(
        theme.get(
            "event_score_total"
        )
    )

    event_count = safe_int(
        theme.get(
            "event_count"
        )
    )

    confidence_level = theme.get(
        "confidence_level",
        "medium"
    )

    confidence_multiplier = theme_confidence_multiplier(
        confidence_level
    )

    label = theme_decision_label(
        theme
    )

    mainline_score = clamp(
        50.0
        +
        today_points
        *
        9.0
        +
        min(
            12.0,
            max(
                -12.0,
                event_score_total
            )
        ),
        0.0,
        100.0
    )

    priority_score = clamp(
        mainline_score
        *
        confidence_multiplier
        +
        theme_action_rank(
            label
        )
        *
        5.0,
        0.0,
        100.0
    )

    return {
        "major_theme_id":
            theme.get(
                "major_theme_id"
            ),

        "major_theme_name":
            theme.get(
                "major_theme_name"
            ),

        "major_display_name":
            theme.get(
                "major_display_name",
                theme.get(
                    "name",
                    "--"
                )
            ),

        "name":
            theme.get(
                "name",
                theme.get(
                    "major_display_name",
                    "--"
                )
            ),

        "decision":
            label,

        "priority_score":
            round_number(
                priority_score
            ),

        "mainline_score":
            round_number(
                mainline_score
            ),

        "today_points":
            today_points,

        "today_points_text":
            theme.get(
                "today_points_text",
                str(
                    today_points
                )
            ),

        "seven_day_points":
            seven_day_points,

        "seven_day_points_text":
            theme.get(
                "seven_day_points_text",
                str(
                    seven_day_points
                )
            ),

        "score_change_points":
            safe_int(
                theme.get(
                    "score_change_points"
                )
            ),

        "score_change_label":
            theme.get(
                "score_change_label",
                "--"
            ),

        "today_score":
            round_number(
                theme.get(
                    "today_score"
                )
            ),

        "event_score_total":
            round_number(
                event_score_total
            ),

        "event_count":
            event_count,

        "active_event_count":
            safe_int(
                theme.get(
                    "active_event_count"
                )
            ),

        "hot_subtheme_count":
            safe_int(
                theme.get(
                    "hot_subtheme_count"
                )
            ),

        "observed_subtheme_count":
            safe_int(
                theme.get(
                    "observed_subtheme_count"
                )
            ),

        "subtheme_count":
            safe_int(
                theme.get(
                    "subtheme_count"
                )
            ),

        "coverage_ratio":
            round_number(
                theme.get(
                    "coverage_ratio"
                ),
                4
            ),

        "confidence_level":
            confidence_level,

        "confidence_message":
            theme.get(
                "confidence_message",
                "--"
            ),

        "reason":
            theme.get(
                "main_reason",
                theme.get(
                    "reason",
                    "--"
                )
            ),

        "top_subthemes":
            as_list(
                theme.get(
                    "top_subthemes"
                )
            ),

        "top_events":
            as_list(
                theme.get(
                    "top_events"
                )
            )
    }


def build_theme_decisions(
    theme_snapshot
):
    rows = [
        build_theme_decision_row(
            item
        )

        for item in as_list(
            theme_snapshot.get(
                "major_themes"
            )
        )
    ]

    rows.sort(
        key=lambda item: (
            theme_action_rank(
                item.get(
                    "decision"
                )
            ),
            safe_float(
                item.get(
                    "priority_score"
                )
            )
        ),
        reverse=True
    )

    focus_themes = [
        item

        for item in rows

        if item.get(
            "decision"
        )
        in (
            "主线确认",
            "事件驱动升温"
        )
    ][
        :
        MAX_FOCUS_THEMES
    ]

    watch_themes = [
        item

        for item in rows

        if item.get(
            "decision"
        )
        in (
            "提前铺垫",
            "观察"
        )
    ][
        :
        MAX_WATCH_THEMES
    ]

    avoid_themes = [
        item

        for item in rows

        if item.get(
            "decision"
        )
        ==
        "回避降温"
    ]

    event_driven_themes = [
        item

        for item in rows

        if safe_int(
            item.get(
                "event_count"
            )
        ) > 0
    ][
        :
        MAX_EVENT_THEMES
    ]

    return {
        "all_themes":
            rows,

        "focus_themes":
            focus_themes,

        "watch_themes":
            watch_themes,

        "avoid_themes":
            avoid_themes,

        "event_driven_themes":
            event_driven_themes
    }



# ============================================================
# 综合主线判断
#
# 说明：
# - 不再让“新版主题主线”和“旧版行业轮动”割裂展示。
# - 这里把主题强度、事件分、行情确认、行业/ETF确认、
#   市场状态风险约束合并成统一的 mainline_decisions。
# - 旧版 sector_rotation 不再作为单独结论，而是作为
#   行业/ETF确认项参与综合评分。
# ============================================================

def normalize_text_key(
    value
):
    return str(
        value
        or
        ""
    ).strip().lower()


def split_name_tokens(
    value
):
    text = normalize_text_key(
        value
    )

    separators = [
        "/",
        "／",
        "-",
        "_",
        " ",
        "、",
        ",",
        "，",
        "|",
        "｜"
    ]

    for item in separators:
        text = text.replace(
            item,
            " "
        )

    tokens = []

    for token in text.split():
        clean = token.strip()

        if not clean:
            continue

        if len(
            clean
        ) <= 1:
            continue

        tokens.append(
            clean
        )

    return set(
        tokens
    )


def collect_theme_symbols(
    theme_row
):
    symbols = []

    for subtheme in as_list(
        theme_row.get(
            "top_subthemes"
        )
    ):
        symbols.extend(
            as_list(
                subtheme.get(
                    "symbols"
                )
            )
        )

        symbols.extend(
            as_list(
                subtheme.get(
                    "top_symbols"
                )
            )
        )

    return unique_list(
        symbols
    )


def sector_name_from_row(
    row
):
    return (
        row.get(
            "name"
        )
        or
        row.get(
            "sector_name"
        )
        or
        row.get(
            "theme_name"
        )
        or
        row.get(
            "symbol"
        )
        or
        "--"
    )


def sector_symbol_from_row(
    row
):
    return normalize_symbol(
        row.get(
            "symbol"
        )
        or
        row.get(
            "etf"
        )
        or
        row.get(
            "ticker"
        )
    )


def sector_score_from_row(
    row
):
    raw_score = safe_float(
        row.get(
            "composite_score",

            row.get(
                "score",

                row.get(
                    "rotation_score",
                    SECTOR_CONFIRMATION_MISSING_SCORE
                )
            )
        ),
        SECTOR_CONFIRMATION_MISSING_SCORE
    )

    if raw_score <= 10:
        raw_score = (
            raw_score
            *
            10.0
        )

    return clamp(
        raw_score,
        0.0,
        100.0
    )


def collect_sector_confirmation_rows(
    rotation_snapshot
):
    candidates = []

    possible_keys = [
        "focus_sectors",
        "ranked_sectors",
        "sectors",
        "rows",
        "items",
        "sector_rows"
    ]

    for key in possible_keys:
        for row in as_list(
            rotation_snapshot.get(
                key
            )
        ):
            if isinstance(
                row,
                dict
            ):
                candidates.append(
                    row
                )

    summary = rotation_snapshot.get(
        "summary",
        {}
    )

    if isinstance(
        summary,
        dict
    ):
        for key in possible_keys:
            for row in as_list(
                summary.get(
                    key
                )
            ):
                if isinstance(
                    row,
                    dict
                ):
                    candidates.append(
                        row
                    )

    output = []

    seen = set()

    for row in candidates:
        name = sector_name_from_row(
            row
        )

        symbol = sector_symbol_from_row(
            row
        )

        key = (
            normalize_text_key(
                name
            ),
            symbol
        )

        if key in seen:
            continue

        seen.add(
            key
        )

        score = sector_score_from_row(
            row
        )

        output.append(
            {
                "name":
                    name,

                "symbol":
                    symbol,

                "confirmation_score":
                    round_number(
                        score
                    ),

                "signal":
                    row.get(
                        "signal",
                        row.get(
                            "direction",
                            "--"
                        )
                    ),

                "return_pct":
                    round_number(
                        row.get(
                            "return_pct",
                            row.get(
                                "period_return_pct",
                                row.get(
                                    "change_pct",
                                    0.0
                                )
                            )
                        )
                    ),

                "volume_ratio":
                    round_number(
                        row.get(
                            "volume_ratio",
                            row.get(
                                "relative_volume",
                                0.0
                            )
                        )
                    ),

                "raw":
                    row
            }
        )

    output.sort(
        key=lambda item: safe_float(
            item.get(
                "confirmation_score"
            )
        ),
        reverse=True
    )

    return output


def match_sector_confirmation(
    theme_row,
    sector_rows
):
    theme_name = (
        theme_row.get(
            "major_display_name"
        )
        or
        theme_row.get(
            "name"
        )
        or
        ""
    )

    theme_tokens = split_name_tokens(
        theme_name
    )

    theme_symbols = set(
        collect_theme_symbols(
            theme_row
        )
    )

    best = None

    best_score = -1.0

    for sector in sector_rows:
        sector_name = sector.get(
            "name",
            ""
        )

        sector_symbol = sector.get(
            "symbol",
            ""
        )

        sector_tokens = split_name_tokens(
            sector_name
        )

        overlap = len(
            theme_tokens
            &
            sector_tokens
        )

        symbol_hit = (
            1
            if sector_symbol
            and sector_symbol in theme_symbols
            else 0
        )

        score = (
            overlap
            *
            10
            +
            symbol_hit
            *
            20
        )

        if score > best_score:
            best_score = score
            best = sector

    if best is None or best_score <= 0:
        return {
            "matched":
                False,

            "name":
                "--",

            "symbol":
                "--",

            "confirmation_score":
                SECTOR_CONFIRMATION_MISSING_SCORE,

            "signal":
                "行业/ETF确认不足",

            "return_pct":
                0.0,

            "volume_ratio":
                0.0
        }

    return {
        "matched":
            True,

        "name":
            best.get(
                "name",
                "--"
            ),

        "symbol":
            best.get(
                "symbol",
                "--"
            ),

        "confirmation_score":
            safe_float(
                best.get(
                    "confirmation_score"
                ),
                SECTOR_CONFIRMATION_MISSING_SCORE
            ),

        "signal":
            best.get(
                "signal",
                "--"
            ),

        "return_pct":
            best.get(
                "return_pct",
                0.0
            ),

        "volume_ratio":
            best.get(
                "volume_ratio",
                0.0
            )
    }


def market_confirmation_score_from_theme(
    theme_row
):
    today_score = safe_float(
        theme_row.get(
            "today_score"
        )
    )

    today_points = safe_int(
        theme_row.get(
            "today_points"
        )
    )

    observed_subtheme_count = safe_int(
        theme_row.get(
            "observed_subtheme_count"
        )
    )

    subtheme_count = max(
        1,
        safe_int(
            theme_row.get(
                "subtheme_count"
            ),
            1
        )
    )

    coverage_bonus = clamp(
        (
            observed_subtheme_count
            /
            subtheme_count
        )
        *
        12.0,
        0.0,
        12.0
    )

    if today_score > 0:
        base = today_score
    else:
        base = (
            50.0
            +
            today_points
            *
            8.0
        )

    return clamp(
        base
        +
        coverage_bonus,
        0.0,
        100.0
    )


def event_confirmation_score_from_theme(
    theme_row
):
    event_score = safe_float(
        theme_row.get(
            "event_score_total"
        )
    )

    event_count = safe_int(
        theme_row.get(
            "event_count"
        )
    )

    return clamp(
        50.0
        +
        max(
            -20.0,
            min(
                20.0,
                event_score
            )
        )
        *
        1.6
        +
        min(
            10.0,
            event_count
            *
            1.5
        ),
        0.0,
        100.0
    )


def confidence_score_from_theme(
    theme_row
):
    level = str(
        theme_row.get(
            "confidence_level",
            "medium"
        )
    ).lower()

    if level == "high":
        return 88.0

    if level == "medium":
        return 72.0

    if level == "low":
        return 52.0

    return 62.0


def risk_adjustment_from_market(
    regime_snapshot
):
    regime = str(
        regime_snapshot.get(
            "regime",
            ""
        )
    )

    exposure_pct = safe_float(
        regime_snapshot.get(
            "suggested_equity_exposure_pct",
            40.0
        )
    )

    adjustment = 0.0

    if "高波" in regime:
        adjustment -= 12.0

    if "防御" in regime:
        adjustment -= 16.0

    if "衰退" in regime:
        adjustment -= 14.0

    if exposure_pct <= 25:
        adjustment -= 8.0

    elif exposure_pct <= 35:
        adjustment -= 4.0

    elif exposure_pct >= 65:
        adjustment += 4.0

    return adjustment


def mainline_stage_label(
    mainline_strength_score,
    market_confirmation_score,
    event_confirmation_score,
    sector_confirmation
):
    """
    主线阶段只判断“方向是否成立”。

    注意：
    - 这里不直接扣市场风险。
    - 市场高波动、风险预算偏低，应影响 action / 仓位，
      不应把已经升温的主线直接打成“降温回避”。
    """
    sector_matched = bool(
        sector_confirmation.get(
            "matched"
        )
    )

    if (
        mainline_strength_score >= 82
        and
        market_confirmation_score >= 70
        and
        event_confirmation_score >= 62
    ):
        if sector_matched:
            return "主线确认"

        return "主线升温，等待ETF确认"

    if (
        mainline_strength_score >= 72
    ):
        return "事件与行情共振"

    if (
        mainline_strength_score >= 62
    ):
        return "提前观察"

    if (
        mainline_strength_score >= 50
    ):
        return "中性观察"

    return "降温回避"


def mainline_action_label(
    stage,
    regime_snapshot,
    risk_adjusted_score=None
):
    """
    动作建议才考虑市场风险。

    例如：
    - AI / 科技可以是主线确认；
    - 但在高波动风险下，动作应是控制模拟仓位，而不是否认主线。
    """
    regime = str(
        regime_snapshot.get(
            "regime",
            ""
        )
    )

    exposure_pct = safe_float(
        regime_snapshot.get(
            "suggested_equity_exposure_pct",
            40.0
        )
    )

    high_risk_market = (
        "高波" in regime
        or
        "防御" in regime
        or
        exposure_pct <= 30
    )

    adjusted_score = safe_float(
        risk_adjusted_score,
        50.0
    )

    if stage == "主线确认":
        if high_risk_market:
            return "主线确认但控制模拟仓位"

        return "可作为模拟配置核心"

    if stage == "主线升温，等待ETF确认":
        if high_risk_market:
            return "等待回撤与ETF确认"

        return "观察龙头与ETF确认"

    if stage == "事件与行情共振":
        if high_risk_market:
            return "小仓位模拟或等待回撤"

        return "可小仓位模拟"

    if stage == "提前观察":
        return "加入观察池"

    if stage == "中性观察":
        return "继续跟踪"

    if adjusted_score < 35:
        return "暂时回避"

    return "低优先级观察"


def build_mainline_reason(
    theme_row,
    sector_confirmation,
    final_score,
    stage,
    action
):
    name = theme_row.get(
        "major_display_name",
        theme_row.get(
            "name",
            "--"
        )
    )

    today_text_value = theme_row.get(
        "today_points_text",
        str(
            theme_row.get(
                "today_points",
                "--"
            )
        )
    )

    seven_day_text_value = theme_row.get(
        "seven_day_points_text",
        str(
            theme_row.get(
                "seven_day_points",
                "--"
            )
        )
    )

    event_score = theme_row.get(
        "event_score_total",
        0
    )

    if sector_confirmation.get(
        "matched"
    ):
        sector_text = (
            f"行业/ETF确认来自 {sector_confirmation.get('name', '--')}"
            f"（{sector_confirmation.get('symbol', '--')}）"
        )
    else:
        sector_text = "行业/ETF确认不足"

    return (
        f"{name} 今日点数 {today_text_value}，7天点数 {seven_day_text_value}，"
        f"事件分 {event_score}，{sector_text}；"
        f"主线强度分 {round_number(final_score)}，判断为“{stage}”，动作建议为“{action}”。"
    )


def build_unified_mainline_decisions(
    theme_decisions,
    rotation_snapshot,
    regime_snapshot
):
    sector_rows = collect_sector_confirmation_rows(
        rotation_snapshot
    )

    theme_rows = as_list(
        theme_decisions.get(
            "all_themes"
        )
    )

    output = []

    used_sector_keys = set()

    risk_adjustment = risk_adjustment_from_market(
        regime_snapshot
    )

    for theme_row in theme_rows:
        sector_confirmation = match_sector_confirmation(
            theme_row,
            sector_rows
        )

        if sector_confirmation.get(
            "matched"
        ):
            used_sector_keys.add(
                (
                    normalize_text_key(
                        sector_confirmation.get(
                            "name"
                        )
                    ),
                    normalize_symbol(
                        sector_confirmation.get(
                            "symbol"
                        )
                    )
                )
            )

        theme_score = safe_float(
            theme_row.get(
                "mainline_score",
                theme_row.get(
                    "priority_score",
                    50.0
                )
            ),
            50.0
        )

        market_confirmation_score = market_confirmation_score_from_theme(
            theme_row
        )

        event_confirmation_score = event_confirmation_score_from_theme(
            theme_row
        )

        sector_confirmation_score = safe_float(
            sector_confirmation.get(
                "confirmation_score"
            ),
            SECTOR_CONFIRMATION_MISSING_SCORE
        )

        confidence_score = confidence_score_from_theme(
            theme_row
        )

        mainline_strength_score = clamp(
            theme_score
            *
            0.30
            +
            market_confirmation_score
            *
            0.24
            +
            event_confirmation_score
            *
            0.20
            +
            sector_confirmation_score
            *
            0.14
            +
            confidence_score
            *
            0.12,
            0.0,
            100.0
        )

        risk_adjusted_score = clamp(
            mainline_strength_score
            +
            risk_adjustment,
            0.0,
            100.0
        )

        final_score = mainline_strength_score

        stage = mainline_stage_label(
            mainline_strength_score,
            market_confirmation_score,
            event_confirmation_score,
            sector_confirmation
        )

        action = mainline_action_label(
            stage,
            regime_snapshot,
            risk_adjusted_score=
                risk_adjusted_score
        )

        output.append(
            {
                "name":
                    theme_row.get(
                        "major_display_name",
                        theme_row.get(
                            "name",
                            "--"
                        )
                    ),

                "major_theme_id":
                    theme_row.get(
                        "major_theme_id"
                    ),

                "source":
                    "theme_strength + event_score + market_signal + sector_rotation",

                "final_score":
                    round_number(
                        final_score
                    ),

                "mainline_strength_score":
                    round_number(
                        mainline_strength_score
                    ),

                "risk_adjusted_score":
                    round_number(
                        risk_adjusted_score
                    ),

                "theme_score":
                    round_number(
                        theme_score
                    ),

                "market_confirmation_score":
                    round_number(
                        market_confirmation_score
                    ),

                "event_confirmation_score":
                    round_number(
                        event_confirmation_score
                    ),

                "sector_confirmation_score":
                    round_number(
                        sector_confirmation_score
                    ),

                "confidence_score":
                    round_number(
                        confidence_score
                    ),

                "risk_adjustment":
                    round_number(
                        risk_adjustment
                    ),

                "today_points":
                    theme_row.get(
                        "today_points",
                        0
                    ),

                "today_points_text":
                    theme_row.get(
                        "today_points_text",
                        "--"
                    ),

                "seven_day_points":
                    theme_row.get(
                        "seven_day_points",
                        0
                    ),

                "seven_day_points_text":
                    theme_row.get(
                        "seven_day_points_text",
                        "--"
                    ),

                "event_score_total":
                    theme_row.get(
                        "event_score_total",
                        0.0
                    ),

                "event_count":
                    theme_row.get(
                        "event_count",
                        0
                    ),

                "confidence_level":
                    theme_row.get(
                        "confidence_level",
                        "medium"
                    ),

                "sector_confirmation":
                    sector_confirmation,

                "stage":
                    stage,

                "decision_label":
                    stage,

                "action":
                    action,

                "reason":
                    build_mainline_reason(
                        theme_row,
                        sector_confirmation,
                        final_score,
                        stage,
                        action
                    ),

                "top_subthemes":
                    theme_row.get(
                        "top_subthemes",
                        []
                    ),

                "top_events":
                    theme_row.get(
                        "top_events",
                        []
                    )
            }
        )

    for sector in sector_rows:
        sector_key = (
            normalize_text_key(
                sector.get(
                    "name"
                )
            ),
            normalize_symbol(
                sector.get(
                    "symbol"
                )
            )
        )

        if sector_key in used_sector_keys:
            continue

        sector_score = safe_float(
            sector.get(
                "confirmation_score"
            ),
            SECTOR_CONFIRMATION_MISSING_SCORE
        )

        mainline_strength_score = clamp(
            sector_score
            *
            0.60
            +
            50.0
            *
            0.28
            +
            62.0
            *
            0.12,
            0.0,
            100.0
        )

        risk_adjusted_score = clamp(
            mainline_strength_score
            +
            risk_adjustment,
            0.0,
            100.0
        )

        final_score = mainline_strength_score

        if final_score >= 70:
            stage = "行业轮动确认，等待主题映射"
        elif final_score >= 55:
            stage = "行业轮动观察"
        else:
            stage = "行业轮动偏弱"

        action = mainline_action_label(
            stage,
            regime_snapshot,
            risk_adjusted_score=
                risk_adjusted_score
        )

        output.append(
            {
                "name":
                    sector.get(
                        "name",
                        "--"
                    ),

                "major_theme_id":
                    None,

                "source":
                    "sector_rotation_only",

                "final_score":
                    round_number(
                        final_score
                    ),

                "mainline_strength_score":
                    round_number(
                        mainline_strength_score
                    ),

                "risk_adjusted_score":
                    round_number(
                        risk_adjusted_score
                    ),

                "theme_score":
                    50.0,

                "market_confirmation_score":
                    50.0,

                "event_confirmation_score":
                    50.0,

                "sector_confirmation_score":
                    round_number(
                        sector_score
                    ),

                "confidence_score":
                    62.0,

                "risk_adjustment":
                    round_number(
                        risk_adjustment
                    ),

                "today_points":
                    0,

                "today_points_text":
                    "0",

                "seven_day_points":
                    0,

                "seven_day_points_text":
                    "0",

                "event_score_total":
                    0.0,

                "event_count":
                    0,

                "confidence_level":
                    "medium",

                "sector_confirmation":
                    {
                        "matched":
                            True,

                        "name":
                            sector.get(
                                "name",
                                "--"
                            ),

                        "symbol":
                            sector.get(
                                "symbol",
                                "--"
                            ),

                        "confirmation_score":
                            sector_score,

                        "signal":
                            sector.get(
                                "signal",
                                "--"
                            ),

                        "return_pct":
                            sector.get(
                                "return_pct",
                                0.0
                            ),

                        "volume_ratio":
                            sector.get(
                                "volume_ratio",
                                0.0
                            )
                    },

                "stage":
                    stage,

                "decision_label":
                    stage,

                "action":
                    action,

                "reason":
                    (
                        f"{sector.get('name', '--')} 来自行业/ETF轮动确认，"
                        f"行业确认分 {round_number(sector_score)}，"
                        f"综合分 {round_number(final_score)}，"
                        "但尚未完成主题与细分产业链映射。"
                    ),

                "top_subthemes":
                    [],

                "top_events":
                    []
            }
        )

    output.sort(
        key=lambda item: safe_float(
            item.get(
                "final_score"
            )
        ),
        reverse=True
    )

    return output[
        :
        MAX_MAINLINE_DECISIONS
    ]


def split_mainline_decision_groups(
    mainline_decisions
):
    focus = [
        item
        for item in mainline_decisions
        if safe_float(
            item.get(
                "final_score"
            )
        ) >= 72
    ][
        :
        MAX_MAINLINE_FOCUS
    ]

    watch = [
        item
        for item in mainline_decisions
        if 55
        <=
        safe_float(
            item.get(
                "final_score"
            )
        )
        <
        72
    ][
        :
        MAX_MAINLINE_WATCH
    ]

    avoid = [
        item
        for item in mainline_decisions
        if safe_float(
            item.get(
                "final_score"
            )
        )
        <
        55
    ]

    return {
        "focus":
            focus,

        "watch":
            watch,

        "avoid":
            avoid
    }


def build_mainline_summary(
    mainline_decisions
):
    if not mainline_decisions:
        return (
            "综合主线判断暂未形成有效方向，当前以市场状态和风控约束为主。"
        )

    focus = [
        item
        for item in mainline_decisions
        if safe_float(
            item.get(
                "final_score"
            )
        ) >= 72
    ]

    if not focus:
        focus = mainline_decisions[
            :
            3
        ]

    names = []

    for item in focus[
        :
        4
    ]:
        names.append(
            f"{item.get('name', '--')}（综合分 {item.get('final_score', '--')}，{item.get('stage', '--')}）"
        )

    return (
        "综合主线判断："
        +
        "、".join(
            names
        )
        +
        "。"
    )


def build_daily_brief_from_mainlines(
    regime_snapshot,
    mainline_decisions,
    buy_candidates,
    prepare_candidates
):
    regime = regime_snapshot.get(
        "regime",
        "观望"
    )

    focus = [
        item
        for item in mainline_decisions
        if safe_float(
            item.get(
                "final_score"
            )
        ) >= 72
    ]

    if focus:
        mainline_text = "、".join(
            item.get(
                "name",
                "--"
            )
            for item in focus[
                :
                3
            ]
        )
    elif mainline_decisions:
        mainline_text = (
            "观察 "
            +
            "、".join(
                item.get(
                    "name",
                    "--"
                )
                for item in mainline_decisions[
                    :
                    3
                ]
            )
        )
    else:
        mainline_text = "暂无明确主线"

    return (
        f"今日市场状态为 {regime}；"
        f"综合主线：{mainline_text}；"
        f"模拟买入候选 {len(buy_candidates)} 个，"
        f"提前铺垫 {len(prepare_candidates)} 个。"
    )


def build_frontend_mainline_table_rows(
    mainline_decisions
):
    """
    给 Dashboard 前端使用的稳定主线表格字段。

    说明：
    - mainline_decisions 是研究决策原始结构；
    - frontend_mainline_rows / decision_center.mainline_table_rows
      是前端表格专用结构；
    - 两者同时保留，避免前端因为字段路径变化而空表。
    """
    rows = []

    for index, item in enumerate(
        mainline_decisions
        or
        []
    ):
        sector_confirmation = item.get(
            "sector_confirmation",
            {}
        )

        if not isinstance(
            sector_confirmation,
            dict
        ):
            sector_confirmation = {}

        rows.append(
            {
                "rank":
                    index
                    +
                    1,

                "name":
                    item.get(
                        "name",
                        "--"
                    ),

                "major_theme_id":
                    item.get(
                        "major_theme_id"
                    ),

                "source":
                    item.get(
                        "source",
                        "综合主线"
                    ),

                "stage":
                    item.get(
                        "stage",
                        item.get(
                            "decision_label",
                            "--"
                        )
                    ),

                "decision_label":
                    item.get(
                        "decision_label",
                        item.get(
                            "stage",
                            "--"
                        )
                    ),

                "action":
                    item.get(
                        "action",
                        "--"
                    ),

                "final_score":
                    round_number(
                        item.get(
                            "final_score"
                        )
                    ),

                "mainline_strength_score":
                    round_number(
                        item.get(
                            "mainline_strength_score",
                            item.get(
                                "final_score",
                                0.0
                            )
                        )
                    ),

                "risk_adjusted_score":
                    round_number(
                        item.get(
                            "risk_adjusted_score",
                            item.get(
                                "final_score",
                                0.0
                            )
                        )
                    ),

                "theme_score":
                    round_number(
                        item.get(
                            "theme_score"
                        )
                    ),

                "market_confirmation_score":
                    round_number(
                        item.get(
                            "market_confirmation_score"
                        )
                    ),

                "event_confirmation_score":
                    round_number(
                        item.get(
                            "event_confirmation_score"
                        )
                    ),

                "sector_confirmation_score":
                    round_number(
                        item.get(
                            "sector_confirmation_score"
                        )
                    ),

                "confidence_score":
                    round_number(
                        item.get(
                            "confidence_score"
                        )
                    ),

                "risk_adjustment":
                    round_number(
                        item.get(
                            "risk_adjustment"
                        )
                    ),

                "today_points":
                    item.get(
                        "today_points",
                        0
                    ),

                "today_points_text":
                    item.get(
                        "today_points_text",
                        str(
                            item.get(
                                "today_points",
                                0
                            )
                        )
                    ),

                "seven_day_points":
                    item.get(
                        "seven_day_points",
                        0
                    ),

                "seven_day_points_text":
                    item.get(
                        "seven_day_points_text",
                        str(
                            item.get(
                                "seven_day_points",
                                0
                            )
                        )
                    ),

                "event_score_total":
                    round_number(
                        item.get(
                            "event_score_total"
                        )
                    ),

                "event_count":
                    safe_int(
                        item.get(
                            "event_count"
                        )
                    ),

                "confidence_level":
                    item.get(
                        "confidence_level",
                        "medium"
                    ),

                "sector_confirmation":
                    sector_confirmation,

                "sector_confirmation_text":
                    build_frontend_sector_confirmation_text(
                        sector_confirmation
                    ),

                "reason":
                    item.get(
                        "reason",
                        "--"
                    ),

                "top_subthemes":
                    item.get(
                        "top_subthemes",
                        []
                    ),

                "top_events":
                    item.get(
                        "top_events",
                        []
                    )
            }
        )

    return rows


def build_frontend_sector_confirmation_text(
    sector_confirmation
):
    if not isinstance(
        sector_confirmation,
        dict
    ):
        return "行业/ETF确认不足"

    if not sector_confirmation.get(
        "matched"
    ):
        return "行业/ETF确认不足"

    name = sector_confirmation.get(
        "name",
        "--"
    )

    symbol = sector_confirmation.get(
        "symbol",
        "--"
    )

    score = sector_confirmation.get(
        "confirmation_score",
        "--"
    )

    if symbol and symbol != "--":
        return (
            f"{name}（{symbol}）｜确认分 {score}"
        )

    return (
        f"{name}｜确认分 {score}"
    )




def build_portfolio_allocation_payload(
    report
):
    """
    构建低回撤研究模拟组合仓位建议。

    说明：
    - portfolio_allocator.py 是独立组合仓位模块；
    - decision_engine.py 只负责调用并把结果挂到每日决策单；
    - 如果组合模块不可用或运行失败，不影响原有决策单生成。
    """
    if portfolio_allocator is None:
        return {
            "ok":
                False,

            "module":
                "portfolio_allocator",

            "message":
                "portfolio_allocator 模块不可用，暂未生成组合仓位建议。",

            "total_equity_target_pct":
                report.get(
                    "market",
                    {}
                ).get(
                    "suggested_equity_exposure_pct",
                    0
                ),

            "cash_target_pct":
                100.0
                -
                safe_float(
                    report.get(
                        "market",
                        {}
                    ).get(
                        "suggested_equity_exposure_pct",
                        0
                    )
                ),

            "theme_allocations":
                [],

            "stock_allocations":
                [],

            "risk_controls":
                [],

            "rebalance_notes":
                [
                    "组合仓位模块尚未接入成功，当前仅保留原有风险预算。"
                ]
        }

    try:
        return portfolio_allocator.build_portfolio_allocation(
            report,
            persist=
                True
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "portfolio_allocator",

            "message":
                "组合仓位建议生成失败，但每日决策单主体已保留。",

            "detail":
                repr(
                    exc
                ),

            "total_equity_target_pct":
                report.get(
                    "market",
                    {}
                ).get(
                    "suggested_equity_exposure_pct",
                    0
                ),

            "cash_target_pct":
                100.0
                -
                safe_float(
                    report.get(
                        "market",
                        {}
                    ).get(
                        "suggested_equity_exposure_pct",
                        0
                    )
                ),

            "theme_allocations":
                [],

            "stock_allocations":
                [],

            "risk_controls":
                [],

            "rebalance_notes":
                [
                    "组合仓位模块运行失败，暂不使用该结果进行页面展示。"
                ]
        }



def build_decision_center_payload(
    report,
    mainline_decisions,
    mainline_groups
):
    """
    构建 Dashboard 决策中心专用 payload。

    这个字段是为了让前端稳定读取：
    - 不再依赖多个旧字段拼接；
    - 不影响原有 top-level mainline_decisions；
    - 方便后续把“综合主线判断”作为唯一主线表。
    """
    table_rows = build_frontend_mainline_table_rows(
        mainline_decisions
    )

    focus_rows = as_list(
        mainline_groups.get(
            "focus"
        )
    )

    watch_rows = as_list(
        mainline_groups.get(
            "watch"
        )
    )

    avoid_rows = as_list(
        mainline_groups.get(
            "avoid"
        )
    )

    return {
        "ok":
            True,

        "module_version":
            MODULE_VERSION,

        "generated_at":
            report.get(
                "generated_at",
                now_text()
            ),

        "mainline_summary":
            build_mainline_summary(
                mainline_decisions
            ),

        "mainline_table_rows":
            table_rows,

        "mainline_table_count":
            len(
                table_rows
            ),

        "focus_count":
            len(
                focus_rows
            ),

        "watch_count":
            len(
                watch_rows
            ),

        "avoid_count":
            len(
                avoid_rows
            ),

        "display_mode":
            "unified_mainline",

        "message":
            (
                f"综合主线表格字段已生成 {len(table_rows)} 条。"
            )
    }



def collect_theme_symbol_pool(
    theme_rows
):
    symbols = []

    for theme in theme_rows:
        for subtheme in as_list(
            theme.get(
                "top_subthemes"
            )
        ):
            symbols.extend(
                as_list(
                    subtheme.get(
                        "symbols"
                    )
                )[
                    :
                    MAX_THEME_SYMBOLS
                ]
            )

            symbols.extend(
                as_list(
                    subtheme.get(
                        "top_symbols"
                    )
                )
            )

    return unique_list(
        symbols
    )[
        :
        MAX_MAINLINE_SYMBOL_POOL
    ]


def build_symbol_theme_index_from_theme_snapshot(
    theme_snapshot
):
    index = {}

    for theme in as_list(
        theme_snapshot.get(
            "major_themes"
        )
    ):
        theme_row = build_theme_decision_row(
            theme
        )

        for subtheme in as_list(
            theme.get(
                "subthemes"
            )
        ):
            subtheme_name = subtheme.get(
                "subtheme_name",
                subtheme.get(
                    "name",
                    "--"
                )
            )

            for symbol in as_list(
                subtheme.get(
                    "symbols"
                )
            ):
                clean_symbol = normalize_symbol(
                    symbol
                )

                if not clean_symbol:
                    continue

                item = {
                    "major_theme_id":
                        theme_row.get(
                            "major_theme_id"
                        ),

                    "major_display_name":
                        theme_row.get(
                            "major_display_name"
                        ),

                    "theme_decision":
                        theme_row.get(
                            "decision"
                        ),

                    "theme_priority_score":
                        theme_row.get(
                            "priority_score"
                        ),

                    "theme_today_points":
                        theme_row.get(
                            "today_points"
                        ),

                    "theme_event_score_total":
                        theme_row.get(
                            "event_score_total"
                        ),

                    "theme_confidence_level":
                        theme_row.get(
                            "confidence_level"
                        ),

                    "subtheme_id":
                        subtheme.get(
                            "subtheme_id"
                        ),

                    "subtheme_name":
                        subtheme_name,

                    "subtheme_today_points":
                        safe_int(
                            subtheme.get(
                                "today_points"
                            )
                        ),

                    "subtheme_event_score_total":
                        safe_float(
                            subtheme.get(
                                "event_score_total"
                            )
                        ),

                    "subtheme_observed":
                        subtheme.get(
                            "observed"
                        )
                }

                index.setdefault(
                    clean_symbol,
                    []
                ).append(
                    item
                )

    return index


# ============================================================
# 模拟仓位建议
#
# 说明：
# - 这里只生成研究模拟仓位。
# - 不允许用于真实下单。
# - 后续还需要 portfolio_builder.py 进一步处理行业集中度、
#   单股上限、总仓位和风险预算。
# ============================================================

def stock_theme_context(
    item,
    symbol_theme_index
):
    symbol = get_stock_symbol(
        item
    )

    contexts = symbol_theme_index.get(
        symbol,
        []
    )

    if not contexts:
        return {}

    contexts = sorted(
        contexts,
        key=lambda row: (
            theme_action_rank(
                row.get(
                    "theme_decision"
                )
            ),
            safe_float(
                row.get(
                    "theme_priority_score"
                )
            ),
            safe_int(
                row.get(
                    "subtheme_today_points"
                )
            )
        ),
        reverse=True
    )

    return contexts[0]


def stock_theme_multiplier(
    theme_context
):
    if not theme_context:
        return 0.75

    decision = theme_context.get(
        "theme_decision"
    )

    confidence = str(
        theme_context.get(
            "theme_confidence_level",
            "medium"
        )
    ).lower()

    if decision == "主线确认":
        base = 1.20
    elif decision == "事件驱动升温":
        base = 1.10
    elif decision == "提前铺垫":
        base = 0.95
    elif decision == "回避降温":
        base = 0.35
    else:
        base = 0.75

    if confidence == "high":
        return base

    if confidence == "medium":
        return base * 0.90

    if confidence == "low":
        return base * 0.65

    return base * 0.80


def calculate_candidate_weight_pct(
    item,
    market_exposure_pct,
    theme_context=None
):
    score = get_stock_score(
        item
    )

    action = item.get(
        "action",
        "观察"
    )

    if action == "模拟买入候选":
        base_weight = 5.0

    elif action == "提前铺垫":
        base_weight = 3.0

    elif action == "持有观察":
        base_weight = 2.0

    else:
        return 0.0

    if score >= 85:
        score_adjustment = 1.5

    elif score >= 75:
        score_adjustment = 1.0

    elif score >= 65:
        score_adjustment = 0.5

    else:
        score_adjustment = 0.0

    exposure_adjustment = (
        safe_float(
            market_exposure_pct,
            40.0
        )
        /
        50.0
    )

    theme_adjustment = stock_theme_multiplier(
        theme_context
        or
        {}
    )

    max_weight = (
        MAX_PREPARE_WEIGHT_PCT

        if action == "提前铺垫"

        else MAX_SINGLE_STOCK_WEIGHT_PCT
    )

    return round_number(
        clamp(
            (
                base_weight
                +
                score_adjustment
            )
            *
            exposure_adjustment
            *
            theme_adjustment,

            0.0,
            max_weight
        ),
        2
    )


def build_candidate_conditions(
    item,
    theme_context
):
    symbol = get_stock_symbol(
        item
    )

    theme_name = theme_context.get(
        "major_display_name",
        item.get(
            "sector_name",
            "所属主线"
        )
    )

    subtheme_name = theme_context.get(
        "subtheme_name",
        "细分方向"
    )

    action = item.get(
        "action",
        "观察"
    )

    if action == "模拟买入候选":
        add_condition = (
            f"{theme_name} 维持主线确认，{subtheme_name} 不降温，"
            f"{symbol} 量价和个股评分不恶化，可维持或小幅提高模拟仓位。"
        )
    elif action == "提前铺垫":
        add_condition = (
            f"{theme_name} 从观察转为主线确认，且 {symbol} 分数继续改善时，"
            "再考虑从铺垫转为模拟买入候选。"
        )
    else:
        add_condition = (
            f"{symbol} 需要等待主题分、事件分或个股分数进一步确认。"
        )

    reduce_condition = (
        f"如果 {theme_name} 今日点数回落、事件分衰减，"
        f"或 {symbol} 出现放量下跌 / 风险标签上升，则降低优先级或减仓观察。"
    )

    exit_condition = (
        f"如果 {theme_name} 进入回避降温，或 {symbol} 个股评分跌破 55，"
        "则从模拟配置池移出。"
    )

    return {
        "add_condition":
            add_condition,

        "reduce_condition":
            reduce_condition,

        "exit_condition":
            exit_condition
    }


def enrich_stock_row_with_theme(
    item,
    market_exposure_pct,
    symbol_theme_index
):
    enriched = dict(
        item
    )

    theme_context = stock_theme_context(
        item,
        symbol_theme_index
    )

    enriched[
        "theme_context"
    ] = theme_context

    enriched[
        "theme_name"
    ] = theme_context.get(
        "major_display_name",
        enriched.get(
            "sector_name",
            "尚未映射"
        )
    )

    enriched[
        "subtheme_name"
    ] = theme_context.get(
        "subtheme_name",
        "--"
    )

    enriched[
        "theme_decision"
    ] = theme_context.get(
        "theme_decision",
        "未映射"
    )

    enriched[
        "theme_priority_score"
    ] = theme_context.get(
        "theme_priority_score",
        0.0
    )

    enriched[
        "theme_today_points"
    ] = theme_context.get(
        "theme_today_points",
        0
    )

    enriched[
        "theme_event_score_total"
    ] = theme_context.get(
        "theme_event_score_total",
        0.0
    )

    enriched[
        "theme_confidence_level"
    ] = theme_context.get(
        "theme_confidence_level",
        "unknown"
    )

    enriched[
        "suggested_simulated_weight_pct"
    ] = calculate_candidate_weight_pct(
        item,
        market_exposure_pct,
        theme_context=
            theme_context
    )

    enriched.update(
        build_candidate_conditions(
            enriched,
            theme_context
        )
    )

    return enriched


def attach_position_suggestions(
    rows,
    market_exposure_pct,
    symbol_theme_index=None
):
    output_rows = []

    clean_index = (
        symbol_theme_index
        or
        {}
    )

    for item in rows:
        output_rows.append(
            enrich_stock_row_with_theme(
                item,
                market_exposure_pct,
                clean_index
            )
        )

    return output_rows


# ============================================================
# 摘要文本
# ============================================================

def build_market_summary(
    regime_snapshot
):
    regime = regime_snapshot.get(
        "regime",
        "观望"
    )

    risk_budget = regime_snapshot.get(
        "risk_budget",
        "谨慎"
    )

    exposure_pct = regime_snapshot.get(
        "suggested_equity_exposure_pct",
        40
    )

    return (
        f"当前市场状态为“{regime}”，"
        f"风险预算为“{risk_budget}”，"
        f"建议模拟权益仓位上限为 {exposure_pct}%。"
    )


def build_focus_theme_summary(
    focus_themes
):
    if not focus_themes:
        return (
            "当前没有确认级别较高的市场主线，"
            "优先等待主题热力图和事件分继续确认。"
        )

    names = []

    for item in focus_themes[
        :
        MAX_FOCUS_THEMES
    ]:
        names.append(
            f"{item.get('major_display_name', '--')}（今日 {item.get('today_points_text', '--')}，{item.get('decision', '--')}）"
        )

    return (
        "当前重点主线为："
        +
        "、".join(
            names
        )
        +
        "。"
    )


def build_focus_sector_summary(
    focus_sectors
):
    if not focus_sectors:
        return (
            "旧版行业轮动暂未出现满足条件的重点方向。"
        )

    names = [
        (
            f"{item.get('name', item.get('symbol', '--'))}"
            f"（{item.get('symbol', '--')}）"
        )

        for item in focus_sectors[
            :
            MAX_FOCUS_SECTORS
        ]
    ]

    return (
        "旧版行业轮动重点方向为："
        +
        "、".join(
            names
        )
        +
        "。"
    )


def build_action_summary(
    buy_candidates,
    prepare_candidates,
    reduce_candidates
):
    buy_text = (
        "、".join(
            item.get(
                "symbol",
                "--"
            )

            for item in buy_candidates[
                :
                5
            ]
        )

        if buy_candidates

        else "暂无"
    )

    prepare_text = (
        "、".join(
            item.get(
                "symbol",
                "--"
            )

            for item in prepare_candidates[
                :
                5
            ]
        )

        if prepare_candidates

        else "暂无"
    )

    reduce_text = (
        "、".join(
            item.get(
                "symbol",
                "--"
            )

            for item in reduce_candidates[
                :
                5
            ]
        )

        if reduce_candidates

        else "暂无"
    )

    return (
        f"模拟买入候选：{buy_text}；"
        f"提前铺垫：{prepare_text}；"
        f"减仓观察：{reduce_text}。"
    )


def build_daily_brief(
    regime_snapshot,
    focus_themes,
    buy_candidates,
    prepare_candidates
):
    regime = regime_snapshot.get(
        "regime",
        "观望"
    )

    if focus_themes:
        theme_text = "、".join(
            item.get(
                "major_display_name",
                "--"
            )

            for item in focus_themes[
                :
                3
            ]
        )
    else:
        theme_text = "暂无明确主线"

    buy_count = len(
        buy_candidates
    )

    prepare_count = len(
        prepare_candidates
    )

    return (
        f"今日市场状态为 {regime}；"
        f"重点主线：{theme_text}；"
        f"模拟买入候选 {buy_count} 个，提前铺垫 {prepare_count} 个。"
    )


# ============================================================
# 风险提示与复盘计划
# ============================================================

def build_risk_warnings(
    regime_snapshot,
    rotation_snapshot,
    stock_rows,
    theme_decisions
):
    warnings = []

    regime = regime_snapshot.get(
        "regime",
        "观望"
    )

    if regime in (
        "防御模式",
        "高波动风险"
    ):
        warnings.append(
            "市场风险预算偏低，不宜扩大模拟仓位。"
        )

    focus_themes = theme_decisions.get(
        "focus_themes",
        []
    )

    if not focus_themes:
        warnings.append(
            "主题热力图尚未给出高置信主线，模拟仓位应以观察和铺垫为主。"
        )

    low_confidence_focus = [
        item
        for item in focus_themes
        if str(
            item.get(
                "confidence_level",
                ""
            )
        ).lower() == "low"
    ]

    if low_confidence_focus:
        warnings.append(
            "部分重点主题覆盖可信度偏低，需要避免因少数标的异动而误判主线。"
        )

    event_hot_without_buys = [
        item
        for item in theme_decisions.get(
            "event_driven_themes",
            []
        )
        if item.get(
            "decision"
        )
        == "事件驱动升温"
    ]

    if event_hot_without_buys:
        warnings.append(
            "存在事件驱动升温方向，需确认行情扩散后再提高模拟仓位。"
        )

    focus_sectors = rotation_snapshot.get(
        "focus_sectors",
        []
    )

    if not focus_sectors:
        warnings.append(
            "旧版行业轮动尚未出现明确重点方向，主题判断需要更多行情验证。"
        )

    unmapped_count = sum(
        1

        for item in stock_rows

        if not item.get(
            "theme_context"
        )
    )

    if unmapped_count > 0:
        warnings.append(
            (
                f"当前有 {unmapped_count} 只个股尚未完成主题映射，"
                "相关个股仓位建议已做折扣。"
            )
        )

    if not warnings:
        warnings.append(
            "当前未发现额外系统性风险，但仍需遵守模拟仓位上限。"
        )

    return warnings


def build_review_plan():
    return {
        "1d":
            "观察主线方向是否延续，重点看热力图今日点数、事件分和龙头成交量是否继续确认。",

        "5d":
            "检查事件分是否衰减、主线是否扩散到更多细分板块，复盘提前铺垫标的是否转强。",

        "20d":
            "复盘主题判断与模拟仓位贡献，区分方向错、时间错、仓位错、风控错和事件错。"
    }


def build_portfolio_constraints(
    market_exposure_pct,
    focus_themes
):
    theme_count = max(
        1,
        len(
            focus_themes
        )
    )

    suggested_theme_cap = min(
        MAX_THEME_WEIGHT_PCT,
        max(
            8.0,
            safe_float(
                market_exposure_pct,
                40.0
            )
            /
            theme_count
        )
    )

    return {
        "research_mode":
            RESEARCH_MODE,

        "suggested_equity_exposure_pct":
            round_number(
                market_exposure_pct
            ),

        "cash_or_defensive_pct":
            round_number(
                100.0
                -
                safe_float(
                    market_exposure_pct
                )
            ),

        "max_single_stock_weight_pct":
            MAX_SINGLE_STOCK_WEIGHT_PCT,

        "max_prepare_stock_weight_pct":
            MAX_PREPARE_WEIGHT_PCT,

        "suggested_theme_cap_pct":
            round_number(
                suggested_theme_cap
            ),

        "notes": [
            "所有仓位均为研究模拟仓位，不执行真实交易。",
            "单标的仓位必须受到主题置信度、市场状态和个股风险共同约束。",
            "低置信主题即使分数高，也应降低仓位或只作为观察方向。"
        ]
    }


# ============================================================
# 动作分类
# ============================================================

def stock_action_priority(
    item
):
    action = item.get(
        "action"
    )

    action_score = {
        "模拟买入候选":
            5,

        "提前铺垫":
            4,

        "持有观察":
            3,

        "观察":
            2,

        "减仓观察":
            1,

        "暂时回避":
            0
    }.get(
        action,
        0
    )

    return (
        action_score,
        safe_float(
            item.get(
                "suggested_simulated_weight_pct"
            )
        ),
        get_stock_score(
            item
        ),
        safe_float(
            item.get(
                "theme_priority_score"
            )
        )
    )


def split_action_groups(
    stock_rows
):
    sorted_rows = sorted(
        stock_rows,
        key=
            stock_action_priority,
        reverse=
            True
    )

    return {
        "buy_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "模拟买入候选"
        ][
            :
            MAX_BUY_CANDIDATES
        ],

        "prepare_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "提前铺垫"
        ][
            :
            MAX_PREPARE_CANDIDATES
        ],

        "hold_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "持有观察"
        ][
            :
            MAX_HOLD_CANDIDATES
        ],

        "observe_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "观察"
        ],

        "reduce_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "减仓观察"
        ][
            :
            MAX_REDUCE_CANDIDATES
        ],

        "avoid_candidates": [
            item

            for item in sorted_rows

            if item.get(
                "action"
            )
            ==
            "暂时回避"
        ][
            :
            MAX_AVOID_CANDIDATES
        ]
    }


# ============================================================
# 每日决策快照
# ============================================================

def build_daily_decision_snapshot(
    window_days=
        DEFAULT_WINDOW_DAYS,

    limit=
        DEFAULT_LIMIT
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

    rotation_snapshot = (
        sector_rotation
        .build_sector_rotation_snapshot(
            window_days=
                window_days
        )
    )

    if not rotation_snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取行业轮动结果",

            "detail":
                rotation_snapshot
        }

    stock_snapshot = (
        stock_scorer
        .build_stock_score_snapshot(
            window_days=
                window_days,

            limit=
                limit
        )
    )

    if not stock_snapshot.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "无法读取个股评分结果",

            "detail":
                stock_snapshot
        }

    raw_stock_rows = stock_snapshot.get(
        "rows",
        []
    )

    theme_snapshot = build_theme_strength_snapshot_for_decision(
        raw_stock_rows
    )

    theme_decisions = build_theme_decisions(
        theme_snapshot
        if theme_snapshot.get(
            "ok"
        )
        else {
            "major_themes":
                []
        }
    )

    symbol_theme_index = build_symbol_theme_index_from_theme_snapshot(
        theme_snapshot
        if theme_snapshot.get(
            "ok"
        )
        else {
            "major_themes":
                []
        }
    )

    market_exposure_pct = (
        regime_snapshot
        .get(
            "suggested_equity_exposure_pct",
            40
        )
    )

    stock_rows = attach_position_suggestions(
        raw_stock_rows,
        market_exposure_pct,
        symbol_theme_index=
            symbol_theme_index
    )

    actions = split_action_groups(
        stock_rows
    )

    focus_sectors = (
        rotation_snapshot
        .get(
            "focus_sectors",
            []
        )[
            :
            MAX_FOCUS_SECTORS
        ]
    )

    focus_themes = theme_decisions.get(
        "focus_themes",
        []
    )

    risk_warnings = build_risk_warnings(
        regime_snapshot,
        rotation_snapshot,
        stock_rows,
        theme_decisions
    )

    mainline_decisions = build_unified_mainline_decisions(
        theme_decisions,
        rotation_snapshot,
        regime_snapshot
    )

    mainline_groups = split_mainline_decision_groups(
        mainline_decisions
    )

    summary_lines = [
        build_market_summary(
            regime_snapshot
        ),

        build_mainline_summary(
            mainline_decisions
        ),

        build_action_summary(
            actions.get(
                "buy_candidates",
                []
            ),

            actions.get(
                "prepare_candidates",
                []
            ),

            actions.get(
                "reduce_candidates",
                []
            )
        )
    ]

    daily_brief = build_daily_brief_from_mainlines(
        regime_snapshot,
        mainline_decisions,
        actions.get(
            "buy_candidates",
            []
        ),
        actions.get(
            "prepare_candidates",
            []
        )
    )

    report = {
        "ok":
            True,

        "module":
            "decision_engine",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            "曜衡每日研究模拟决策单已生成",

        "generated_at":
            now_text(),

        "decision_date":
            today_text(),

        "window_days":
            window_days,

        "market": {
            "regime":
                regime_snapshot.get(
                    "regime"
                ),

            "risk_budget":
                regime_snapshot.get(
                    "risk_budget"
                ),

            "suggested_equity_exposure_pct":
                market_exposure_pct,

            "description":
                regime_snapshot.get(
                    "description"
                ),

            "metrics":
                regime_snapshot.get(
                    "metrics",
                    {}
                )
        },

        "daily_brief":
            daily_brief,

        "summary_lines":
            summary_lines,

        "themes": {
            "ok":
                theme_snapshot.get(
                    "ok",
                    False
                ),

            "message":
                theme_snapshot.get(
                    "message",
                    "主题快照已读取"
                ),

            "module_version":
                theme_snapshot.get(
                    "module_version",
                    "--"
                ),

            "generated_at":
                theme_snapshot.get(
                    "generated_at",
                    "--"
                ),

            "summary":
                theme_snapshot.get(
                    "summary",
                    {}
                ),

            "focus_themes":
                theme_decisions.get(
                    "focus_themes",
                    []
                ),

            "watch_themes":
                theme_decisions.get(
                    "watch_themes",
                    []
                ),

            "event_driven_themes":
                theme_decisions.get(
                    "event_driven_themes",
                    []
                ),

            "avoid_themes":
                theme_decisions.get(
                    "avoid_themes",
                    []
                ),

            "all_themes":
                theme_decisions.get(
                    "all_themes",
                    []
                ),

            "mainline_decisions":
                mainline_decisions,

            "mainline_groups":
                mainline_groups
        },

        "mainline_decisions":
            mainline_decisions,

        "mainline_groups":
            mainline_groups,

        "focus_themes":
            theme_decisions.get(
                "focus_themes",
                []
            ),

        "theme_watchlist":
            theme_decisions.get(
                "watch_themes",
                []
            ),

        "event_driven_themes":
            theme_decisions.get(
                "event_driven_themes",
                []
            ),

        "focus_sectors":
            focus_sectors,

        "actions":
            actions,

        "portfolio_constraints":
            build_portfolio_constraints(
                market_exposure_pct,
                focus_themes
            ),

        "risk_warnings":
            risk_warnings,

        "review_plan":
            build_review_plan(),

        "stock_rows":
            stock_rows,

        "source_snapshots": {
            "market_regime":
                regime_snapshot,

            "sector_rotation":
                {
                    "summary":
                        rotation_snapshot.get(
                            "summary",
                            {}
                        ),

                    "focus_sectors":
                        focus_sectors
                },

            "stock_scorer":
                {
                    "summary":
                        stock_snapshot.get(
                            "summary",
                            {}
                        ),

                    "row_count":
                        len(
                            raw_stock_rows
                        )
                }
        },

        "frontend_mainline_rows":
            build_frontend_mainline_table_rows(
                mainline_decisions
            ),

        "decision_center":
            None,

        "portfolio_allocation":
            None,

        "notes": [
            "当前所有结论均为研究模拟，不构成投资建议。",
            "模拟仓位仅用于组合构建测试，不能用于真实下单。",
            "综合主线判断由主题强度、事件分、行情确认、行业/ETF轮动和市场风险约束共同生成；旧版行业轮动只作为确认项，不再单独作为最终结论。",
            "decision_center.mainline_table_rows 是前端综合主线判断表的稳定读取字段。",
            "portfolio_allocation 是低回撤研究模拟组合仓位建议字段，用于后续前端组合仓位展示。",
            "后续仍需接入更细的卖出规则、拥挤度模块、消息面可信度增强和模型复盘。"
        ]
    }

    report[
        "decision_center"
    ] = build_decision_center_payload(
        report,
        mainline_decisions,
        mainline_groups
    )

    report[
        "portfolio_allocation"
    ] = build_portfolio_allocation_payload(
        report
    )

    DECISION_DIR.mkdir(
        parents=
            True,

        exist_ok=
            True
    )

    LATEST_DECISION_FILE.write_text(
        json.dumps(
            report,
            ensure_ascii=
                False,
            indent=
                2
        ),
        encoding=
            "utf-8"
    )

    return report


# ============================================================
# 终端输出
# ============================================================


def print_mainline_group(
    title,
    rows
):
    print(
        title
    )

    if not rows:
        print(
            "  暂无。"
        )

        return

    for item in rows:
        print(
            f"  - {item.get('name', '--'):<16} | "
            f"综合分={item.get('final_score', 0):>6} | "
            f"阶段={item.get('stage', '--'):<14} | "
            f"动作={item.get('action', '--')}"
        )


def print_theme_group(
    title,
    rows
):
    print(
        title
    )

    if not rows:
        print(
            "  暂无。"
        )

        return

    for item in rows:
        print(
            f"  - {item.get('major_display_name', '--'):<16} | "
            f"判断={item.get('decision', '--'):<8} | "
            f"今日={item.get('today_points_text', '--'):<4} | "
            f"7天={item.get('seven_day_points_text', '--'):<4} | "
            f"事件数={item.get('event_count', 0):<3} | "
            f"可信度={item.get('confidence_level', '--')}"
        )


def print_candidate_group(
    title,
    rows
):
    print(
        title
    )

    if not rows:
        print(
            "  暂无。"
        )

        return

    for item in rows:
        print(
            f"  - {item.get('symbol', '--'):<6} | "
            f"动作={item.get('action', '--'):<10} | "
            f"总分={get_stock_score(item):>6} | "
            f"主题={item.get('theme_name', '--'):<12} | "
            f"建议模拟仓位="
            f"{item.get('suggested_simulated_weight_pct', 0):>5}%"
        )


def print_daily_decision_report(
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
                ensure_ascii=
                    False,
                indent=
                    2
            )
        )

        return

    print(
        "="
        *
        72
    )

    print(
        "曜衡每日研究模拟决策单"
    )

    print(
        "="
        *
        72
    )

    print()

    print(
        report.get(
            "daily_brief",
            "--"
        )
    )

    print()

    for line in report.get(
        "summary_lines",
        []
    ):
        print(
            line
        )

    print()

    print_mainline_group(
        "综合主线判断：",
        report.get(
            "mainline_decisions",
            []
        )
    )

    print()

    actions = report.get(
        "actions",
        {}
    )

    print_candidate_group(
        "模拟买入候选：",
        actions.get(
            "buy_candidates",
            []
        )
    )

    print()

    print_candidate_group(
        "提前铺垫：",
        actions.get(
            "prepare_candidates",
            []
        )
    )

    print()

    print_candidate_group(
        "减仓观察：",
        actions.get(
            "reduce_candidates",
            []
        )
    )

    print()

    allocation = report.get(
        "portfolio_allocation",
        {}
    )

    if allocation:
        print(
            "组合仓位建议："
        )

        print(
            f"  - 权益目标：{allocation.get('total_equity_target_pct', '--')}%"
        )

        print(
            f"  - 现金 / 防御：{allocation.get('cash_target_pct', '--')}%"
        )

        print(
            f"  - 主题仓位数：{len(allocation.get('theme_allocations', []))}"
        )

        print(
            f"  - 个股仓位数：{len(allocation.get('stock_allocations', []))}"
        )

        for item in allocation.get(
            "theme_allocations",
            []
        )[
            :
            5
        ]:
            print(
                f"    · {item.get('theme_name', '--')}: {item.get('target_weight_pct', 0)}% | {item.get('stage', '--')}"
            )

        print()

    print(
        "风险提示："
    )

    for warning in report.get(
        "risk_warnings",
        []
    ):
        print(
            f"  - {warning}"
        )

    print()

    print(
        "复盘计划："
    )

    for key, value in report.get(
        "review_plan",
        {}
    ).items():
        print(
            f"  - {key}: {value}"
        )

    print()

    print(
        "决策快照已保存："
    )

    print(
        LATEST_DECISION_FILE
    )


# ============================================================
# 独立测试模式
# ============================================================

if __name__ == "__main__":
    result = (
        build_daily_decision_snapshot()
    )

    print_daily_decision_report(
        result
    )
