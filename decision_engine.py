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


MODULE_VERSION = "2.0.0"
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

    summary_lines = [
        build_market_summary(
            regime_snapshot
        ),

        build_focus_theme_summary(
            focus_themes
        ),

        build_focus_sector_summary(
            focus_sectors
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

    daily_brief = build_daily_brief(
        regime_snapshot,
        focus_themes,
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
                )
        },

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

        "notes": [
            "当前所有结论均为研究模拟，不构成投资建议。",
            "模拟仓位仅用于组合构建测试，不能用于真实下单。",
            "主题主线来自 theme_strength_engine.py；事件分来自 event_scoring_engine.py；若主题快照不可用，则降级为旧版行业轮动和个股评分。",
            "后续仍需接入更细的卖出规则、拥挤度模块和模型复盘。"
        ]
    }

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

    print_theme_group(
        "重点主线：",
        report.get(
            "focus_themes",
            []
        )
    )

    print()

    print_theme_group(
        "事件驱动方向：",
        report.get(
            "event_driven_themes",
            []
        )
    )

    print()

    print(
        "旧版行业轮动重点方向："
    )

    focus_sectors = report.get(
        "focus_sectors",
        []
    )

    if not focus_sectors:
        print(
            "  暂无。"
        )

    for item in focus_sectors:
        print(
            f"  - {item.get('name', '--')}（{item.get('symbol', '--')}） | "
            f"综合分={item.get('composite_score', 0)} | "
            f"信号={item.get('signal', '--')}"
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
