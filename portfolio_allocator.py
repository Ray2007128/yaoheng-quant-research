import datetime
import json
import math
from pathlib import Path


# ============================================================
# 曜衡 AI 投研台：组合仓位分配器
#
# 版本：v1.0.0
#
# 目标：
# 1. 面向低回撤、高风险调整收益的研究模拟组合配置。
# 2. 把“主线判断”转化为“组合仓位建议”。
# 3. 区分：
#    - 市场总仓位
#    - 主题 / 主线仓位
#    - 单股票模拟仓位
#    - 现金 / 防御仓位
# 4. 输出风控约束、降仓原因、加仓条件、减仓条件和复盘计划。
#
# 注意：
# - 本模块只用于研究模拟。
# - 不连接券商。
# - 不执行真实交易。
# - 不构成投资建议。
# ============================================================


MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 路径
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

PORTFOLIO_DIR = (
    BASE_DIR
    /
    "data"
    /
    "portfolio_allocation"
)

LATEST_ALLOCATION_FILE = (
    PORTFOLIO_DIR
    /
    "portfolio_allocation_latest.json"
)


# ============================================================
# 默认参数
# ============================================================

DEFAULT_TOTAL_EQUITY_TARGET_PCT = 40.0

LOW_DRAWDOWN_MAX_EQUITY_PCT = 55.0

HIGH_RISK_MAX_EQUITY_PCT = 30.0

DEFENSIVE_MAX_EQUITY_PCT = 25.0

MIN_CASH_TARGET_PCT = 25.0

HIGH_RISK_MIN_CASH_PCT = 60.0

DEFENSIVE_MIN_CASH_PCT = 70.0

MAX_THEME_ALLOCATION_PCT = 18.0

MAX_SINGLE_STOCK_WEIGHT_PCT = 6.0

MAX_PREPARE_STOCK_WEIGHT_PCT = 3.5

MAX_STOCKS_PER_THEME = 5

MAX_THEME_ALLOCATIONS = 8

MAX_STOCK_ALLOCATIONS = 20

MIN_MAINLINE_SCORE_FOR_THEME_ALLOCATION = 55.0

MIN_MAINLINE_SCORE_FOR_CORE_THEME = 72.0

MIN_STOCK_SCORE_FOR_ALLOCATION = 60.0


# ============================================================
# 工具函数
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


def normalize_symbol(
    value
):
    return str(
        value
        or
        ""
    ).strip().upper()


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
# 市场风险预算
# ============================================================

def classify_market_risk(
    market
):
    regime = str(
        market.get(
            "regime",
            ""
        )
    )

    risk_budget = str(
        market.get(
            "risk_budget",
            ""
        )
    )

    suggested_exposure = safe_float(
        market.get(
            "suggested_equity_exposure_pct",
            DEFAULT_TOTAL_EQUITY_TARGET_PCT
        ),
        DEFAULT_TOTAL_EQUITY_TARGET_PCT
    )

    if (
        "防御" in regime
        or
        "防御" in risk_budget
    ):
        return "defensive"

    if (
        "高波" in regime
        or
        "高波" in risk_budget
        or
        suggested_exposure <= 30
    ):
        return "high_risk"

    if (
        "谨慎" in risk_budget
        or
        suggested_exposure <= 40
    ):
        return "cautious"

    if suggested_exposure >= 60:
        return "risk_on"

    return "neutral"


def market_risk_label_cn(
    market_risk
):
    mapping = {
        "defensive":
            "防御模式",

        "high_risk":
            "高波风险",

        "cautious":
            "谨慎配置",

        "neutral":
            "中性配置",

        "risk_on":
            "风险偏好较高"
    }

    return mapping.get(
        market_risk,
        "状态未知"
    )


def calculate_total_equity_target_pct(
    market
):
    suggested = safe_float(
        market.get(
            "suggested_equity_exposure_pct",
            DEFAULT_TOTAL_EQUITY_TARGET_PCT
        ),
        DEFAULT_TOTAL_EQUITY_TARGET_PCT
    )

    market_risk = classify_market_risk(
        market
    )

    if market_risk == "defensive":
        return min(
            suggested,
            DEFENSIVE_MAX_EQUITY_PCT
        )

    if market_risk == "high_risk":
        return min(
            suggested,
            HIGH_RISK_MAX_EQUITY_PCT
        )

    if market_risk == "cautious":
        return min(
            suggested,
            40.0
        )

    if market_risk == "risk_on":
        return min(
            suggested,
            LOW_DRAWDOWN_MAX_EQUITY_PCT
        )

    return min(
        suggested,
        45.0
    )


def calculate_cash_target_pct(
    total_equity_target_pct,
    market_risk
):
    raw_cash = 100.0 - safe_float(
        total_equity_target_pct
    )

    if market_risk == "defensive":
        return max(
            raw_cash,
            DEFENSIVE_MIN_CASH_PCT
        )

    if market_risk == "high_risk":
        return max(
            raw_cash,
            HIGH_RISK_MIN_CASH_PCT
        )

    return max(
        raw_cash,
        MIN_CASH_TARGET_PCT
    )


# ============================================================
# 主线评分与仓位
# ============================================================

def mainline_name(
    item
):
    return (
        item.get(
            "name"
        )
        or
        item.get(
            "major_display_name"
        )
        or
        item.get(
            "sector_name"
        )
        or
        "--"
    )


def mainline_score(
    item
):
    return safe_float(
        item.get(
            "final_score",
            item.get(
                "mainline_strength_score",
                0.0
            )
        )
    )


def mainline_risk_adjusted_score(
    item
):
    return safe_float(
        item.get(
            "risk_adjusted_score",
            item.get(
                "final_score",
                0.0
            )
        )
    )


def mainline_confidence_multiplier(
    item
):
    level = str(
        item.get(
            "confidence_level",
            "medium"
        )
    ).lower()

    if level == "high":
        return 1.00

    if level == "medium":
        return 0.82

    if level == "low":
        return 0.55

    return 0.72


def mainline_stage_multiplier(
    item
):
    stage = str(
        item.get(
            "stage",
            item.get(
                "decision_label",
                ""
            )
        )
    )

    if "确认" in stage:
        return 1.00

    if "共振" in stage:
        return 0.82

    if "升温" in stage:
        return 0.78

    if "观察" in stage:
        return 0.55

    if "回避" in stage or "降温" in stage:
        return 0.15

    return 0.50


def mainline_sector_confirmation_multiplier(
    item
):
    sector = item.get(
        "sector_confirmation",
        {}
    )

    if not isinstance(
        sector,
        dict
    ):
        return 0.70

    if sector.get(
        "matched"
    ):
        score = safe_float(
            sector.get(
                "confirmation_score",
                50.0
            )
        )

        if score >= 75:
            return 1.00

        if score >= 60:
            return 0.88

        return 0.72

    return 0.62


def market_risk_theme_multiplier(
    market_risk
):
    if market_risk == "defensive":
        return 0.45

    if market_risk == "high_risk":
        return 0.58

    if market_risk == "cautious":
        return 0.75

    if market_risk == "risk_on":
        return 1.00

    return 0.88


def calculate_theme_raw_weight(
    item,
    market_risk
):
    score = mainline_score(
        item
    )

    if score < MIN_MAINLINE_SCORE_FOR_THEME_ALLOCATION:
        return 0.0

    score_component = clamp(
        (
            score
            -
            50.0
        )
        /
        50.0,
        0.0,
        1.0
    )

    raw = (
        score_component
        *
        100.0
        *
        mainline_confidence_multiplier(
            item
        )
        *
        mainline_stage_multiplier(
            item
        )
        *
        mainline_sector_confirmation_multiplier(
            item
        )
        *
        market_risk_theme_multiplier(
            market_risk
        )
    )

    return clamp(
        raw,
        0.0,
        100.0
    )


def build_theme_allocations(
    mainline_decisions,
    total_equity_target_pct,
    market_risk
):
    candidates = []

    for item in as_list(
        mainline_decisions
    ):
        raw_weight = calculate_theme_raw_weight(
            item,
            market_risk
        )

        if raw_weight <= 0:
            continue

        candidates.append(
            {
                "raw":
                    item,

                "name":
                    mainline_name(
                        item
                    ),

                "stage":
                    item.get(
                        "stage",
                        item.get(
                            "decision_label",
                            "--"
                        )
                    ),

                "action":
                    item.get(
                        "action",
                        "--"
                    ),

                "mainline_score":
                    round_number(
                        mainline_score(
                            item
                        )
                    ),

                "risk_adjusted_score":
                    round_number(
                        mainline_risk_adjusted_score(
                            item
                        )
                    ),

                "raw_weight":
                    raw_weight,

                "confidence_level":
                    item.get(
                        "confidence_level",
                        "medium"
                    ),

                "sector_confirmation":
                    item.get(
                        "sector_confirmation",
                        {}
                    ),

                "reason":
                    item.get(
                        "reason",
                        "--"
                    )
            }
        )

    candidates.sort(
        key=lambda item: item.get(
            "raw_weight",
            0.0
        ),
        reverse=True
    )

    candidates = candidates[
        :
        MAX_THEME_ALLOCATIONS
    ]

    total_raw_weight = sum(
        item.get(
            "raw_weight",
            0.0
        )
        for item in candidates
    )

    if total_raw_weight <= 0:
        return []

    allocations = []

    remaining_equity = safe_float(
        total_equity_target_pct
    )

    for item in candidates:
        target = (
            item.get(
                "raw_weight",
                0.0
            )
            /
            total_raw_weight
            *
            safe_float(
                total_equity_target_pct
            )
        )

        target = min(
            target,
            MAX_THEME_ALLOCATION_PCT,
            remaining_equity
        )

        remaining_equity -= target

        allocations.append(
            {
                "theme_name":
                    item.get(
                        "name",
                        "--"
                    ),

                "stage":
                    item.get(
                        "stage",
                        "--"
                    ),

                "action":
                    item.get(
                        "action",
                        "--"
                    ),

                "mainline_score":
                    item.get(
                        "mainline_score",
                        0.0
                    ),

                "risk_adjusted_score":
                    item.get(
                        "risk_adjusted_score",
                        0.0
                    ),

                "target_weight_pct":
                    round_number(
                        target
                    ),

                "max_weight_pct":
                    MAX_THEME_ALLOCATION_PCT,

                "confidence_level":
                    item.get(
                        "confidence_level",
                        "medium"
                    ),

                "reason":
                    build_theme_allocation_reason(
                        item,
                        target,
                        market_risk
                    )
            }
        )

    return allocations


def build_theme_allocation_reason(
    item,
    target_weight_pct,
    market_risk
):
    risk_text = market_risk_label_cn(
        market_risk
    )

    return (
        f"{item.get('name', '--')} 主线分 {item.get('mainline_score', '--')}，"
        f"风险调整后 {item.get('risk_adjusted_score', '--')}，"
        f"阶段为“{item.get('stage', '--')}”。"
        f"在{risk_text}下，建议主题模拟仓位约 {round_number(target_weight_pct)}%。"
    )


# ============================================================
# 个股仓位
# ============================================================

def stock_score(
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


def stock_action(
    item
):
    return clean_text(
        item.get(
            "action"
        ),
        "观察"
    )


def stock_theme_name(
    item
):
    return clean_text(
        item.get(
            "theme_name",
            item.get(
                "major_display_name",
                "尚未映射"
            )
        )
    )


def stock_base_weight_pct(
    item
):
    score = stock_score(
        item
    )

    action = stock_action(
        item
    )

    if score < MIN_STOCK_SCORE_FOR_ALLOCATION:
        return 0.0

    if action == "模拟买入候选":
        base = 3.0

    elif action == "提前铺垫":
        base = 1.6

    elif action == "持有观察":
        base = 1.0

    else:
        return 0.0

    score_bonus = clamp(
        (
            score
            -
            60.0
        )
        /
        25.0,
        0.0,
        1.0
    )

    return base + score_bonus * 2.0


def stock_action_cap_pct(
    item
):
    action = stock_action(
        item
    )

    if action == "提前铺垫":
        return MAX_PREPARE_STOCK_WEIGHT_PCT

    return MAX_SINGLE_STOCK_WEIGHT_PCT


def find_theme_allocation_for_stock(
    stock,
    theme_allocations
):
    theme_name = stock_theme_name(
        stock
    )

    for item in theme_allocations:
        if item.get(
            "theme_name"
        ) == theme_name:
            return item

    return None


def build_stock_allocations(
    actions,
    theme_allocations,
    total_equity_target_pct
):
    rows = []

    candidate_rows = (
        as_list(
            actions.get(
                "buy_candidates"
            )
        )
        +
        as_list(
            actions.get(
                "prepare_candidates"
            )
        )
        +
        as_list(
            actions.get(
                "hold_candidates"
            )
        )
    )

    candidate_rows.sort(
        key=lambda item: stock_score(
            item
        ),
        reverse=True
    )

    theme_usage = {}

    for item in candidate_rows:
        base_weight = stock_base_weight_pct(
            item
        )

        if base_weight <= 0:
            continue

        theme_allocation = find_theme_allocation_for_stock(
            item,
            theme_allocations
        )

        theme_name = stock_theme_name(
            item
        )

        if theme_allocation:
            theme_cap = safe_float(
                theme_allocation.get(
                    "target_weight_pct"
                )
            )
        else:
            theme_cap = min(
                4.0,
                safe_float(
                    total_equity_target_pct
                )
                *
                0.10
            )

        used_theme_weight = theme_usage.get(
            theme_name,
            0.0
        )

        remaining_theme_capacity = max(
            0.0,
            theme_cap
            -
            used_theme_weight
        )

        if remaining_theme_capacity <= 0:
            continue

        stock_cap = stock_action_cap_pct(
            item
        )

        target_weight = min(
            base_weight,
            stock_cap,
            remaining_theme_capacity
        )

        if target_weight <= 0:
            continue

        theme_usage[
            theme_name
        ] = (
            used_theme_weight
            +
            target_weight
        )

        rows.append(
            {
                "symbol":
                    normalize_symbol(
                        item.get(
                            "symbol"
                        )
                    ),

                "action":
                    stock_action(
                        item
                    ),

                "stock_score":
                    round_number(
                        stock_score(
                            item
                        )
                    ),

                "theme_name":
                    theme_name,

                "subtheme_name":
                    item.get(
                        "subtheme_name",
                        "--"
                    ),

                "target_weight_pct":
                    round_number(
                        target_weight
                    ),

                "max_weight_pct":
                    stock_cap,

                "theme_cap_pct":
                    round_number(
                        theme_cap
                    ),

                "reason":
                    build_stock_allocation_reason(
                        item,
                        target_weight,
                        theme_cap
                    ),

                "add_condition":
                    item.get(
                        "add_condition",
                        "--"
                    ),

                "reduce_condition":
                    item.get(
                        "reduce_condition",
                        "--"
                    ),

                "exit_condition":
                    item.get(
                        "exit_condition",
                        "--"
                    )
            }
        )

        if len(
            rows
        ) >= MAX_STOCK_ALLOCATIONS:
            break

    return rows


def build_stock_allocation_reason(
    item,
    target_weight_pct,
    theme_cap_pct
):
    symbol = normalize_symbol(
        item.get(
            "symbol"
        )
    )

    return (
        f"{symbol} 动作为“{stock_action(item)}”，"
        f"个股分 {round_number(stock_score(item))}，"
        f"所属主题为 {stock_theme_name(item)}。"
        f"在主题上限 {round_number(theme_cap_pct)}% 内，"
        f"建议模拟仓位 {round_number(target_weight_pct)}%。"
    )


# ============================================================
# 风险控制与说明
# ============================================================

def build_risk_controls(
    market,
    market_risk,
    total_equity_target_pct,
    cash_target_pct,
    theme_allocations,
    stock_allocations
):
    controls = []

    controls.append(
        {
            "name":
                "总权益仓位上限",

            "value":
                f"{round_number(total_equity_target_pct)}%",

            "reason":
                (
                    "低回撤组合优先控制总风险敞口，"
                    "不因单一主线升温而满仓。"
                )
        }
    )

    controls.append(
        {
            "name":
                "现金 / 防御仓位",

            "value":
                f"{round_number(cash_target_pct)}%",

            "reason":
                (
                    "保留现金用于降低回撤，并为主线回撤后的再配置保留空间。"
                )
        }
    )

    controls.append(
        {
            "name":
                "单主题上限",

            "value":
                f"{MAX_THEME_ALLOCATION_PCT}%",

            "reason":
                (
                    "避免 AI、半导体、资源等相关方向高度集中导致回撤放大。"
                )
        }
    )

    controls.append(
        {
            "name":
                "单股票上限",

            "value":
                f"{MAX_SINGLE_STOCK_WEIGHT_PCT}%",

            "reason":
                (
                    "单只股票不承担组合主要风险，优先让组合收益来自多主线分散。"
                )
        }
    )

    if market_risk in (
        "defensive",
        "high_risk"
    ):
        controls.append(
            {
                "name":
                    "高波风险保护",

                "value":
                    "已启用",

                "reason":
                    (
                        "当前市场风险偏高，即使主线存在，也优先降低权益仓位、"
                        "减少追高和拥挤交易。"
                    )
            }
        )

    if not stock_allocations:
        controls.append(
            {
                "name":
                    "不强行买入",

                "value":
                    "已启用",

                "reason":
                    (
                        "当前没有足够质量的个股候选时，组合只输出主题观察仓位，"
                        "不为了填仓位而买入低质量标的。"
                    )
            }
        )

    return controls


def build_rebalance_notes(
    market_risk,
    theme_allocations,
    stock_allocations
):
    notes = []

    if not theme_allocations:
        notes.append(
            "当前没有达到仓位分配阈值的综合主线，组合建议以现金和防御观察为主。"
        )

    else:
        top_theme = theme_allocations[0]

        notes.append(
            (
                f"当前最高优先级主线为 {top_theme.get('theme_name', '--')}，"
                f"建议模拟主题仓位 {top_theme.get('target_weight_pct', 0)}%。"
            )
        )

    if stock_allocations:
        top_symbols = ", ".join(
            item.get(
                "symbol",
                "--"
            )
            for item in stock_allocations[
                :
                5
            ]
        )

        notes.append(
            f"当前可进入模拟仓位候选的标的包括：{top_symbols}。"
        )

    else:
        notes.append(
            "当前没有足够稳定的单股模拟仓位候选，等待个股分数、事件分或主线确认改善。"
        )

    if market_risk in (
        "defensive",
        "high_risk"
    ):
        notes.append(
            "当前市场处于风险压制阶段，组合目标不是追求最大收益，而是降低回撤并等待更好的再配置窗口。"
        )

    else:
        notes.append(
            "当前市场风险预算允许适度配置，但仍应控制主题集中度和单股仓位。"
        )

    return notes


def build_allocation_review_plan():
    return {
        "1d":
            "观察主线评分、个股评分和市场风险是否继续支持当前仓位建议。",

        "5d":
            "检查主题仓位是否贡献收益，若主线分下降或事件分衰减，应降低模拟配置。",

        "20d":
            "复盘组合是否实现低回撤目标，比较主题分散组合与单一高波方向的收益 / 回撤差异。"
    }


# ============================================================
# 主入口
# ============================================================

def build_portfolio_allocation(
    decision_report,
    persist=True
):
    """
    从每日决策单生成组合仓位建议。

    参数：
    - decision_report: decision_engine.py 输出的 report
    - persist: 是否写入 data/portfolio_allocation/latest.json
    """
    if not isinstance(
        decision_report,
        dict
    ):
        return {
            "ok":
                False,

            "message":
                "decision_report 不是 dict，无法生成组合仓位建议。"
        }

    market = decision_report.get(
        "market",
        {}
    )

    mainline_decisions = as_list(
        decision_report.get(
            "mainline_decisions"
        )
    )

    if not mainline_decisions:
        mainline_decisions = as_list(
            decision_report.get(
                "decision_center",
                {}
            ).get(
                "mainline_table_rows"
            )
        )

    actions = decision_report.get(
        "actions",
        {}
    )

    market_risk = classify_market_risk(
        market
    )

    total_equity_target_pct = calculate_total_equity_target_pct(
        market
    )

    cash_target_pct = calculate_cash_target_pct(
        total_equity_target_pct,
        market_risk
    )

    theme_allocations = build_theme_allocations(
        mainline_decisions,
        total_equity_target_pct,
        market_risk
    )

    stock_allocations = build_stock_allocations(
        actions,
        theme_allocations,
        total_equity_target_pct
    )

    allocated_stock_weight = sum(
        safe_float(
            item.get(
                "target_weight_pct"
            )
        )
        for item in stock_allocations
    )

    allocated_theme_weight = sum(
        safe_float(
            item.get(
                "target_weight_pct"
            )
        )
        for item in theme_allocations
    )

    unallocated_equity_pct = max(
        0.0,
        safe_float(
            total_equity_target_pct
        )
        -
        allocated_stock_weight
    )

    risk_controls = build_risk_controls(
        market,
        market_risk,
        total_equity_target_pct,
        cash_target_pct,
        theme_allocations,
        stock_allocations
    )

    report = {
        "ok":
            True,

        "module":
            "portfolio_allocator",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            "低回撤研究模拟组合仓位建议已生成",

        "generated_at":
            now_text(),

        "allocation_date":
            today_text(),

        "market_risk":
            market_risk,

        "market_risk_label":
            market_risk_label_cn(
                market_risk
            ),

        "total_equity_target_pct":
            round_number(
                total_equity_target_pct
            ),

        "cash_target_pct":
            round_number(
                cash_target_pct
            ),

        "allocated_theme_weight_pct":
            round_number(
                allocated_theme_weight
            ),

        "allocated_stock_weight_pct":
            round_number(
                allocated_stock_weight
            ),

        "unallocated_equity_pct":
            round_number(
                unallocated_equity_pct
            ),

        "theme_allocations":
            theme_allocations,

        "stock_allocations":
            stock_allocations,

        "risk_controls":
            risk_controls,

        "rebalance_notes":
            build_rebalance_notes(
                market_risk,
                theme_allocations,
                stock_allocations
            ),

        "review_plan":
            build_allocation_review_plan(),

        "constraints": {
            "max_theme_allocation_pct":
                MAX_THEME_ALLOCATION_PCT,

            "max_single_stock_weight_pct":
                MAX_SINGLE_STOCK_WEIGHT_PCT,

            "max_prepare_stock_weight_pct":
                MAX_PREPARE_STOCK_WEIGHT_PCT,

            "low_drawdown_max_equity_pct":
                LOW_DRAWDOWN_MAX_EQUITY_PCT,

            "high_risk_max_equity_pct":
                HIGH_RISK_MAX_EQUITY_PCT,

            "defensive_max_equity_pct":
                DEFENSIVE_MAX_EQUITY_PCT
        },

        "notes": [
            "本模块只生成研究模拟仓位，不执行真实交易。",
            "低回撤优先：总权益仓位、单主题上限、单股票上限同时约束。",
            "高波动风险下，即使主线存在，也优先保留现金和再配置空间。",
            "没有高质量个股候选时，不强行买入。"
        ]
    }

    if persist:
        PORTFOLIO_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        LATEST_ALLOCATION_FILE.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

    return report


# ============================================================
# 终端测试
# ============================================================

def print_portfolio_allocation_report(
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

    print(
        "="
        *
        72
    )

    print(
        "曜衡低回撤研究模拟组合仓位建议"
    )

    print(
        "="
        *
        72
    )

    print(
        f"市场风险：{report.get('market_risk_label', '--')}"
    )

    print(
        f"权益目标：{report.get('total_equity_target_pct', 0)}%"
    )

    print(
        f"现金 / 防御：{report.get('cash_target_pct', 0)}%"
    )

    print()

    print(
        "主题仓位："
    )

    for item in report.get(
        "theme_allocations",
        []
    ):
        print(
            f"  - {item.get('theme_name', '--'):<16} | "
            f"{item.get('target_weight_pct', 0):>5}% | "
            f"{item.get('stage', '--')} | "
            f"{item.get('action', '--')}"
        )

    if not report.get(
        "theme_allocations"
    ):
        print(
            "  暂无主题仓位。"
        )

    print()

    print(
        "个股模拟仓位："
    )

    for item in report.get(
        "stock_allocations",
        []
    ):
        print(
            f"  - {item.get('symbol', '--'):<6} | "
            f"{item.get('target_weight_pct', 0):>5}% | "
            f"{item.get('action', '--'):<8} | "
            f"{item.get('theme_name', '--')}"
        )

    if not report.get(
        "stock_allocations"
    ):
        print(
            "  暂无个股模拟仓位。"
        )

    print()

    print(
        "风控约束："
    )

    for item in report.get(
        "risk_controls",
        []
    ):
        print(
            f"  - {item.get('name', '--')}: {item.get('value', '--')} | {item.get('reason', '--')}"
        )

    print()

    print(
        "组合建议已保存："
    )

    print(
        LATEST_ALLOCATION_FILE
    )


if __name__ == "__main__":
    try:
        import decision_engine

        decision = decision_engine.build_daily_decision_snapshot(
            window_days=30,
            limit=100
        )

        allocation = build_portfolio_allocation(
            decision,
            persist=True
        )

        print_portfolio_allocation_report(
            allocation
        )

    except Exception as exc:
        print(
            "组合仓位模块测试失败："
        )

        print(
            repr(
                exc
            )
        )