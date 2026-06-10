import datetime
import json
from pathlib import Path

import market_regime
import sector_rotation
import stock_scorer


# ============================================================
# 曜衡 AI 投研台：每日决策引擎 v1
#
# 功能：
# 1. 汇总市场状态、行业轮动和个股评分。
# 2. 输出每日研究模拟决策单。
# 3. 列出重点铺垫方向、个股候选、减仓观察和风险提示。
# 4. 为候选标的生成初步模拟仓位建议。
# 5. 保存本地 JSON 决策快照，供后续复盘。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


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

MAX_FOCUS_SECTORS = 5

MAX_BUY_CANDIDATES = 8

MAX_PREPARE_CANDIDATES = 10

MAX_REDUCE_CANDIDATES = 10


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


# ============================================================
# 模拟仓位建议
#
# 说明：
# - 这里只生成研究模拟仓位。
# - 不允许用于真实下单。
# - 后续还需要 portfolio_builder.py 进一步处理行业集中度、
#   单股上限、总仓位和风险预算。
# ============================================================

def calculate_candidate_weight_pct(
    item,
    market_exposure_pct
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

    return round_number(
        clamp(
            (
                base_weight
                +
                score_adjustment
            )
            *
            exposure_adjustment,

            0.0,
            8.0
        ),
        2
    )


def attach_position_suggestions(
    rows,
    market_exposure_pct
):
    output_rows = []

    for item in rows:
        enriched = dict(
            item
        )

        enriched[
            "suggested_simulated_weight_pct"
        ] = calculate_candidate_weight_pct(
            item,
            market_exposure_pct
        )

        output_rows.append(
            enriched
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


def build_focus_sector_summary(
    focus_sectors
):
    if not focus_sectors:
        return (
            "当前没有满足条件的重点方向，"
            "优先等待更多确认。"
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
        "当前重点方向为："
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


# ============================================================
# 风险提示
# ============================================================

def build_risk_warnings(
    regime_snapshot,
    rotation_snapshot,
    stock_rows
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

    focus_sectors = rotation_snapshot.get(
        "focus_sectors",
        []
    )

    if not focus_sectors:
        warnings.append(
            "尚未出现明确的重点行业方向，应减少主动判断。"
        )

    unmapped_count = sum(
        1

        for item in stock_rows

        if not item.get(
            "sector_symbol"
        )
    )

    if unmapped_count > 0:
        warnings.append(
            (
                f"当前有 {unmapped_count} 只个股尚未完成行业映射，"
                "行业评分仍使用中性值。"
            )
        )

    if not warnings:
        warnings.append(
            "当前未发现额外系统性风险，但仍需遵守模拟仓位上限。"
        )

    return warnings


# ============================================================
# 动作分类
# ============================================================

def split_action_groups(
    stock_rows
):
    return {
        "buy_candidates": [
            item

            for item in stock_rows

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

            for item in stock_rows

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

            for item in stock_rows

            if item.get(
                "action"
            )
            ==
            "持有观察"
        ],

        "observe_candidates": [
            item

            for item in stock_rows

            if item.get(
                "action"
            )
            ==
            "观察"
        ],

        "reduce_candidates": [
            item

            for item in stock_rows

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

            for item in stock_rows

            if item.get(
                "action"
            )
            ==
            "暂时回避"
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

    market_exposure_pct = (
        regime_snapshot
        .get(
            "suggested_equity_exposure_pct",
            40
        )
    )

    stock_rows = attach_position_suggestions(
        stock_snapshot.get(
            "rows",
            []
        ),
        market_exposure_pct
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

    risk_warnings = build_risk_warnings(
        regime_snapshot,
        rotation_snapshot,
        stock_rows
    )

    summary_lines = [
        build_market_summary(
            regime_snapshot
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

    report = {
        "ok":
            True,

        "message":
            "曜衡每日研究模拟决策单已生成",

        "generated_at":
            now_text(),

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

        "summary_lines":
            summary_lines,

        "focus_sectors":
            focus_sectors,

        "actions":
            actions,

        "risk_warnings":
            risk_warnings,

        "stock_rows":
            stock_rows,

        "notes": [
            "当前所有结论均为研究模拟，不构成投资建议。",
            "第一版模拟仓位仅用于组合构建测试，不能用于真实下单。",
            "后续仍需接入持仓账本、卖出规则和模型复盘。"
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
            f"方向={item.get('sector_name', '--'):<8} | "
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

    for line in report.get(
        "summary_lines",
        []
    ):
        print(
            line
        )

    print()

    print(
        "重点方向："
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
