# -*- coding: utf-8 -*-
"""
曜衡投研台 - 决策融合引擎

定位：
- Research Lab 与 Decision Engine 之间的稳健融合层。
- 不执行真实交易，不连接券商，不下单。
- 用“门控 + 共识 + 风险降权”替代简单加权总分。

核心逻辑：
1. 先过门槛：数据质量、研究验证、市场风险。
2. 再看共识：Alpha、策略模块、主题、市场、风控、相关性是否同时支持。
3. 再做降权：市场风险、相关性、自身风险、置信度。
4. 最后映射为研究模拟仓位上限。

输出：
- data/decision_fusion/decision_fusion_latest.json
- data/decision_fusion/history/YYYY-MM-DD.jsonl
"""

from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
from typing import Any


MODULE_NAME = "decision_fusion_engine"
MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = DATA_DIR / "decision_fusion"
HISTORY_DIR = OUTPUT_DIR / "history"
LATEST_FUSION_FILE = OUTPUT_DIR / "decision_fusion_latest.json"

DEFAULT_MAX_CANDIDATES = 160

MIN_DATA_QUALITY_SCORE = 15.0
MIN_ALPHA_SELECTION_SCORE = 50.0
MIN_STRATEGY_MODULE_SCORE = 45.0
MIN_STOCK_SCORE = 55.0

PORTFOLIO_BUCKET_MIN_CONSENSUS = 3
WATCH_BUCKET_MIN_CONSENSUS = 2

MAX_ALPHA_WEIGHT_PCT = 4.0
MAX_STRATEGY_MODULE_WEIGHT_PCT = 12.0
MAX_STOCK_WEIGHT_PCT = 5.0

SOURCE_PATH_CANDIDATES = {
    "data_quality": [
        DATA_DIR / "data_quality" / "data_quality_latest.json",
        DATA_DIR / "data_quality" / "latest.json",
    ],
    "alpha_selection": [
        DATA_DIR / "alpha_selection" / "alpha_selection_latest.json",
        DATA_DIR / "alpha_selection" / "latest.json",
    ],
    "alpha_idea_library": [
        DATA_DIR / "alpha_idea_library" / "alpha_idea_library_latest.json",
        DATA_DIR / "alpha_idea_library" / "latest.json",
    ],
    "alpha_forward_tracker": [
        DATA_DIR / "alpha_forward_tracker" / "alpha_forward_tracker_latest.json",
        DATA_DIR / "alpha_forward_tracker" / "latest.json",
    ],
    "strategy_module_registry": [
        DATA_DIR / "strategy_module_registry" / "strategy_module_registry_latest.json",
        DATA_DIR / "strategy_module_registry" / "latest.json",
    ],
    "module_correlation": [
        DATA_DIR / "module_correlation" / "module_correlation_latest.json",
        DATA_DIR / "module_correlation" / "latest.json",
        DATA_DIR / "strategy_correlation" / "strategy_correlation_latest.json",
    ],
    "decision": [
        DATA_DIR / "decisions" / "daily_decision_latest.json",
        DATA_DIR / "decision" / "daily_decision_latest.json",
        DATA_DIR / "decision_engine" / "daily_decision_latest.json",
    ],
    "theme_strength": [
        DATA_DIR / "theme_strength" / "theme_strength_latest.json",
        DATA_DIR / "themes" / "theme_strength_latest.json",
        DATA_DIR / "theme_strength_engine" / "theme_strength_latest.json",
    ],
    "internal_alpha_backtest": [
        DATA_DIR / "backtests" / "internal_alpha_backtest_latest.json",
        DATA_DIR / "internal_alpha_backtest" / "internal_alpha_backtest_latest.json",
        DATA_DIR / "alpha_backtest" / "internal_alpha_backtest_latest.json",
    ],
}


def utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat().replace("+00:00", "Z")


def today_text() -> str:
    return utc_now().strftime("%Y-%m-%d")


def safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value in [None, "", "--"]:
            return default

        number = float(value)

        if not math.isfinite(number):
            return default

        return number

    except Exception:
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in [None, "", "--"]:
            return default

        return int(float(value))

    except Exception:
        return default


def clamp(value: Any, low: float, high: float, default: float = 0.0) -> float:
    number = safe_float(value, default)

    if number is None:
        number = default

    return max(low, min(high, number))


def as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value

    return []


def as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value

    return {}


def normalize_key(value: Any) -> str:
    return str(value or "").strip().upper()


def normalize_id(value: Any) -> str:
    return str(value or "").strip()


def read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        if not path.exists():
            return None

        return json.loads(path.read_text(encoding="utf-8"))

    except Exception:
        return None


def find_latest_json_by_glob(directory: Path) -> Path | None:
    try:
        if not directory.exists():
            return None

        files = [
            item
            for item in directory.glob("*.json")
            if item.is_file()
        ]

        if not files:
            return None

        return max(files, key=lambda item: item.stat().st_mtime)

    except Exception:
        return None


def resolve_source_file(source_name: str) -> Path | None:
    for path in SOURCE_PATH_CANDIDATES.get(source_name, []):
        if path.exists():
            return path

    candidates = SOURCE_PATH_CANDIDATES.get(source_name, [])

    if candidates:
        return find_latest_json_by_glob(candidates[0].parent)

    return None


def load_source_payload(source_name: str) -> dict[str, Any]:
    path = resolve_source_file(source_name)

    if path is None:
        return {
            "ok": False,
            "source_name": source_name,
            "file_exists": False,
            "file_path": "--",
            "message": f"{source_name} 快照文件不存在",
            "payload": {},
        }

    payload = read_json_file(path)

    if payload is None:
        return {
            "ok": False,
            "source_name": source_name,
            "file_exists": True,
            "file_path": str(path),
            "message": f"{source_name} 快照文件读取失败",
            "payload": {},
        }

    return {
        "ok": True,
        "source_name": source_name,
        "file_exists": True,
        "file_path": str(path),
        "message": f"{source_name} 快照读取成功",
        "payload": payload,
    }


def first_list_from(payload: dict[str, Any], keys: list[str]) -> list[Any]:
    for key in keys:
        value = payload.get(key)

        if isinstance(value, list):
            return value

    return []


def unwrap_payload(payload: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    for key in keys:
        value = payload.get(key)

        if isinstance(value, dict):
            return value

    return payload


def load_all_sources() -> dict[str, dict[str, Any]]:
    return {
        source_name: load_source_payload(source_name)
        for source_name in SOURCE_PATH_CANDIDATES
    }


def payload_of(sources: dict[str, dict[str, Any]], source_name: str) -> dict[str, Any]:
    return as_dict(sources.get(source_name, {}).get("payload"))


def get_data_quality_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "data_quality"),
        ["data_quality"],
    )


def get_alpha_selection_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "alpha_selection"),
        ["selection", "alpha_selection"],
    )


def get_alpha_idea_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "alpha_idea_library"),
        ["alpha_idea_library", "idea_library"],
    )


def get_alpha_forward_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "alpha_forward_tracker"),
        ["alpha_forward_tracker", "forward_tracker"],
    )


def get_strategy_registry_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "strategy_module_registry"),
        ["registry", "strategy_module_registry"],
    )


def get_correlation_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "module_correlation"),
        ["module_correlation", "correlation"],
    )


def get_decision_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "decision"),
        ["decision"],
    )


def get_theme_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "theme_strength"),
        ["theme_strength"],
    )


def get_backtest_payload(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return unwrap_payload(
        payload_of(sources, "internal_alpha_backtest"),
        ["backtest"],
    )


def data_quality_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["rows", "symbols", "items", "symbol_quality", "quality_rows"],
    )

    return [
        item
        for item in rows
        if isinstance(item, dict)
    ]


def data_quality_by_symbol(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}

    for row in data_quality_rows(payload):
        symbol = normalize_key(row.get("symbol"))

        if symbol:
            output[symbol] = row

    return output


def alpha_selection_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    keys = [
        "selected_alphas",
        "top_selected_alphas",
        "top_selected",
        "top_rows",
        "selected",
        "watchlist_alphas",
        "watch_alphas",
        "watch_rows",
        "deferred_alphas",
        "deferred_rows",
        "rejected_alphas",
        "not_selected",
        "rows",
        "items",
        "alphas",
    ]

    rows: list[dict[str, Any]] = []

    for key in keys:
        for item in as_list(payload.get(key)):
            if isinstance(item, dict):
                rows.append(item)

    seen = set()
    unique_rows = []

    for row in rows:
        row_id = normalize_id(
            row.get("alpha_id")
            or row.get("id")
            or row.get("name")
            or json.dumps(row, ensure_ascii=False, sort_keys=True)[:120]
        )

        if row_id in seen:
            continue

        seen.add(row_id)
        unique_rows.append(row)

    return unique_rows


def alpha_idea_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["alpha_ideas", "ideas", "rows", "items", "alphas"],
    )

    return [
        item
        for item in rows
        if isinstance(item, dict)
    ]


def alpha_forward_observations(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["observations", "rows", "items", "due_observations"],
    )

    output = [
        item
        for item in rows
        if isinstance(item, dict)
    ]

    if output:
        return output

    for task in as_list(payload.get("tasks")):
        if not isinstance(task, dict):
            continue

        task_meta = {
            "alpha_id": task.get("alpha_id") or task.get("id"),
            "alpha_name": task.get("alpha_name") or task.get("name"),
            "strategy_module": task.get("strategy_module") or task.get("module"),
        }

        for obs in as_list(task.get("observations")):
            if isinstance(obs, dict):
                output.append({
                    **task_meta,
                    **obs,
                })

    return output


def forward_stats_by_alpha(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}

    for row in alpha_forward_observations(payload):
        alpha_id = normalize_id(row.get("alpha_id") or row.get("id"))

        if not alpha_id:
            continue

        item = output.setdefault(
            alpha_id,
            {
                "observation_count": 0,
                "completed_count": 0,
                "pending_count": 0,
                "positive_excess_count": 0,
                "excess_values": [],
            },
        )

        item["observation_count"] += 1

        status = str(
            row.get("result_status")
            or row.get("status")
            or ""
        ).lower()

        if status == "completed":
            item["completed_count"] += 1
        else:
            item["pending_count"] += 1

        excess = safe_float(
            row.get("excess_return_pct")
            or row.get("alpha_excess_return_pct"),
            None,
        )

        if excess is not None:
            item["excess_values"].append(excess)

            if excess > 0:
                item["positive_excess_count"] += 1

    for item in output.values():
        values = item.pop("excess_values", [])

        if values:
            item["average_excess_return_pct"] = round(
                sum(values) / len(values),
                4,
            )

            item["positive_excess_rate_pct"] = round(
                100.0 * item["positive_excess_count"] / len(values),
                2,
            )
        else:
            item["average_excess_return_pct"] = None
            item["positive_excess_rate_pct"] = None

    return output


def strategy_module_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["strategy_modules", "modules", "rows", "items", "registry", "module_registry"],
    )

    if rows:
        return [
            item
            for item in rows
            if isinstance(item, dict)
        ]

    registry = payload.get("registry")

    if isinstance(registry, dict):
        output = []

        for module_id, item in registry.items():
            if isinstance(item, dict):
                output.append({
                    "module_id": module_id,
                    **item,
                })

        return output

    return []


def correlation_map(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["module_correlations", "correlations", "rows", "items"],
    )

    output: dict[str, dict[str, Any]] = {}

    for row in rows:
        if not isinstance(row, dict):
            continue

        module_id = normalize_id(
            row.get("module_id")
            or row.get("strategy_module_id")
            or row.get("id")
            or row.get("name")
        )

        if module_id:
            output[module_id] = row

    return output


def decision_action_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    actions = as_dict(payload.get("actions"))
    rows: list[dict[str, Any]] = []

    for bucket in [
        "buy_candidates",
        "prepare_candidates",
        "hold_candidates",
        "reduce_candidates",
        "avoid_candidates",
    ]:
        for item in as_list(actions.get(bucket)):
            if isinstance(item, dict):
                rows.append({
                    **item,
                    "decision_source_bucket": bucket,
                })

    return rows


def mainline_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["mainline_decisions", "focus_themes", "event_driven_themes", "theme_watchlist"],
    )

    if rows:
        return [
            item
            for item in rows
            if isinstance(item, dict)
        ]

    themes = as_dict(payload.get("themes"))

    rows = first_list_from(
        themes,
        ["mainline_decisions", "focus_themes", "event_driven_themes", "watch_themes"],
    )

    return [
        item
        for item in rows
        if isinstance(item, dict)
    ]


def theme_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = first_list_from(
        payload,
        ["major_themes", "themes", "rows", "items"],
    )

    return [
        item
        for item in rows
        if isinstance(item, dict)
    ]


def market_regime_info(decision_payload: dict[str, Any]) -> dict[str, Any]:
    market = as_dict(decision_payload.get("market"))

    return {
        "regime": market.get("regime") or "--",
        "risk_budget": market.get("risk_budget") or "--",
        "suggested_equity_exposure_pct": safe_float(
            market.get("suggested_equity_exposure_pct"),
            None,
        ),
    }


def global_data_gate(payload: dict[str, Any]) -> tuple[bool, float, list[str]]:
    summary = as_dict(payload.get("summary"))

    alpha_ready_count = safe_int(
        summary.get("alpha_scoring_ready_count")
        or summary.get("alpha_ready_count")
        or summary.get("usable_for_alpha_scoring_count"),
        0,
    )

    average_score = safe_float(
        summary.get("average_quality_score")
        or summary.get("average_score"),
        None,
    )

    if alpha_ready_count <= 0:
        return False, 0.0, ["当前没有可做 Alpha 评分的数据标的"]

    if average_score is not None and average_score < MIN_DATA_QUALITY_SCORE:
        return False, clamp(average_score / 100.0, 0.0, 1.0, 0.0), [
            f"平均数据质量分偏低：{average_score}"
        ]

    if average_score is None:
        return True, 0.55, ["数据质量平均分缺失，但存在可评分标的，按谨慎通过处理"]

    return True, clamp(average_score / 100.0, 0.15, 1.0, 0.55), [
        f"数据质量可支持研究评分：可评分标的 {alpha_ready_count}，平均分 {average_score}"
    ]


def symbol_data_gate(symbol: str, data_by_symbol: dict[str, dict[str, Any]]) -> tuple[bool, float, list[str]]:
    if not symbol:
        return True, 0.70, ["非个股候选，跳过股票级数据门控"]

    row = data_by_symbol.get(normalize_key(symbol))

    if not row:
        return False, 0.0, [f"{symbol} 缺少股票级数据质量记录"]

    quality_score = safe_float(row.get("quality_score"), 0.0) or 0.0
    quality_level = clamp(quality_score / 100.0, 0.0, 1.0, 0.0)

    if row.get("usable_for_alpha_scoring") is not True:
        return False, quality_level, [f"{symbol} 暂不可做 Alpha 评分"]

    reasons = [f"{symbol} 数据质量通过基础门控"]

    if row.get("usable_for_backtest") is not True:
        reasons.append(f"{symbol} 目前可评分但暂不可严格回测")

    return True, max(quality_level, 0.45), reasons


def market_risk_modifier(market_info: dict[str, Any]) -> tuple[float, list[str]]:
    risk_budget = str(market_info.get("risk_budget") or "").lower()
    regime = str(market_info.get("regime") or "").lower()

    modifier = 0.80
    reasons = []

    if any(word in risk_budget for word in ["very_low", "极低", "防御", "低"]):
        modifier = 0.45
        reasons.append("市场风险预算偏低，组合层面主动降权")

    elif any(word in risk_budget for word in ["medium", "中"]):
        modifier = 0.75
        reasons.append("市场风险预算中性，仓位保持克制")

    elif any(word in risk_budget for word in ["high", "高"]):
        modifier = 1.00
        reasons.append("市场风险预算较高，可允许正常研究模拟仓位")

    if any(word in regime for word in ["高波", "risk", "volatile", "震荡", "回撤"]):
        modifier = min(modifier, 0.55)
        reasons.append("市场状态包含高波动或风险释放特征，进一步降低仓位上限")

    if not reasons:
        reasons.append("市场状态信息不足，使用保守默认风险折扣")

    return round(modifier, 4), reasons


def correlation_modifier(raw: dict[str, Any], corr_item: dict[str, Any] | None) -> tuple[float, list[str]]:
    source = corr_item or raw

    max_corr = safe_float(
        source.get("max_correlation")
        or source.get("highest_correlation")
        or source.get("correlation")
        or source.get("average_correlation"),
        None,
    )

    corr_score = safe_float(
        source.get("correlation_score")
        or source.get("diversification_score"),
        None,
    )

    if max_corr is not None:
        if max_corr >= 0.85:
            return 0.40, ["相关性过高，显著降低仓位上限"]

        if max_corr >= 0.70:
            return 0.60, ["相关性偏高，降低仓位上限"]

        if max_corr <= 0.35:
            return 1.00, ["相关性较低，组合分散价值较好"]

    if corr_score is not None:
        if corr_score >= 70:
            return 1.00, ["组合分散评分较好"]

        if corr_score >= 45:
            return 0.80, ["组合分散评分中性"]

        return 0.55, ["组合分散评分偏低，降权处理"]

    return 0.85, ["暂无相关性验证，使用保守相关性折扣"]


def item_risk_modifier(raw: dict[str, Any]) -> tuple[float, list[str]]:
    modifier = 1.00
    reasons = []

    risk_text = str(
        raw.get("risk")
        or raw.get("risk_label")
        or raw.get("risk_level")
        or raw.get("market_risk_label")
        or ""
    )

    volatility = safe_float(
        raw.get("annualized_volatility_pct")
        or raw.get("volatility_pct")
        or raw.get("volatility"),
        None,
    )

    drawdown = safe_float(
        raw.get("max_drawdown_pct")
        or raw.get("drawdown_pct"),
        None,
    )

    if any(word in risk_text for word in ["高波", "高风险", "high", "risk"]):
        modifier = min(modifier, 0.55)
        reasons.append("候选风险标签偏高")

    if volatility is not None and volatility >= 65:
        modifier = min(modifier, 0.60)
        reasons.append("年化波动率偏高")

    if drawdown is not None and drawdown <= -25:
        modifier = min(modifier, 0.60)
        reasons.append("历史最大回撤偏深")

    if not reasons:
        reasons.append("单项风险未触发额外降权")

    return round(modifier, 4), reasons


def confidence_modifier(confidence_level: str) -> float:
    if confidence_level == "high":
        return 1.00

    if confidence_level == "medium":
        return 0.80

    return 0.55


def score_signal(score: Any, threshold: float, strong_threshold: float) -> tuple[bool, bool, float]:
    value = safe_float(score, None)

    if value is None:
        return False, False, 0.0

    return (
        value >= threshold,
        value >= strong_threshold,
        clamp(value / 100.0, 0.0, 1.0, 0.0),
    )


def theme_support_for_candidate(
    item: dict[str, Any],
    decision_payload: dict[str, Any],
    theme_payload: dict[str, Any],
) -> dict[str, Any]:
    raw = as_dict(item.get("raw"))

    item_theme_name = str(
        raw.get("theme_name")
        or raw.get("major_display_name")
        or raw.get("sector_name")
        or raw.get("strategy_module")
        or item.get("strategy_module")
        or ""
    ).lower()

    best_score = None
    best_name = "--"
    best_reason = "--"

    for row in mainline_rows(decision_payload) + theme_rows(theme_payload):
        row_name = str(
            row.get("name")
            or row.get("major_display_name")
            or row.get("major_theme_name")
            or row.get("sector_name")
            or ""
        )

        row_score = safe_float(
            row.get("final_score")
            or row.get("mainline_strength_score")
            or row.get("theme_score")
            or row.get("today_score")
            or row.get("composite_score"),
            None,
        )

        if row_score is None:
            continue

        matched = False

        if item_theme_name and row_name and item_theme_name in row_name.lower():
            matched = True

        if item.get("candidate_type") == "stock":
            symbol = item.get("symbol")
            symbols = as_list(row.get("symbols")) + as_list(row.get("representative_symbols"))

            if symbol and symbol in [normalize_key(sym) for sym in symbols]:
                matched = True

        if matched or best_score is None:
            if best_score is None or row_score > best_score:
                best_score = row_score
                best_name = row_name or "--"
                best_reason = row.get("reason") or row.get("main_reason") or "--"

    return {
        "theme_score": best_score,
        "theme_name": best_name,
        "theme_reason": best_reason,
    }


def backtest_support(payload: dict[str, Any]) -> dict[str, Any]:
    summary = as_dict(payload.get("summary"))

    overall_status = summary.get("overall_status") or payload.get("overall_status") or "--"
    ready_horizon_count = safe_int(summary.get("ready_horizon_count"), 0)
    best_horizon = summary.get("best_horizon") or "--"

    return {
        "backtest_status": overall_status,
        "ready_horizon_count": ready_horizon_count,
        "best_horizon": best_horizon,
        "supports_item": ready_horizon_count > 0,
        "score": 70.0 if ready_horizon_count > 0 else 40.0,
    }


def build_alpha_candidates(
    alpha_payload: dict[str, Any],
    alpha_idea_payload: dict[str, Any],
    forward_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = alpha_selection_rows(alpha_payload)

    if not rows:
        rows = alpha_idea_rows(alpha_idea_payload)

    forward_stats = forward_stats_by_alpha(forward_payload)
    output = []

    for row in rows:
        alpha_id = normalize_id(
            row.get("alpha_id")
            or row.get("id")
            or row.get("name")
        )

        if not alpha_id:
            continue

        output.append({
            "candidate_id": f"ALPHA::{alpha_id}",
            "candidate_type": "alpha",
            "alpha_id": alpha_id,
            "name": row.get("name") or row.get("alpha_name") or row.get("research_name") or alpha_id,
            "source": row.get("source") or "alpha_selection",
            "strategy_module": row.get("strategy_module") or row.get("module") or row.get("category") or "--",
            "raw": row,
            "forward": forward_stats.get(alpha_id, {}),
        })

    return output


def build_strategy_candidates(
    registry_payload: dict[str, Any],
    corr_by_module: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    output = []

    for row in strategy_module_rows(registry_payload):
        module_id = normalize_id(
            row.get("module_id")
            or row.get("strategy_module_id")
            or row.get("id")
            or row.get("name")
        )

        if not module_id:
            continue

        output.append({
            "candidate_id": f"STRATEGY::{module_id}",
            "candidate_type": "strategy_module",
            "module_id": module_id,
            "name": row.get("display_name") or row.get("module_name") or row.get("name") or module_id,
            "source": "strategy_module_registry",
            "strategy_module": module_id,
            "raw": row,
            "correlation": corr_by_module.get(module_id, {}),
        })

    return output


def build_stock_candidates(decision_payload: dict[str, Any]) -> list[dict[str, Any]]:
    output = []

    for row in decision_action_rows(decision_payload):
        symbol = normalize_key(row.get("symbol"))

        if not symbol:
            continue

        output.append({
            "candidate_id": f"STOCK::{symbol}",
            "candidate_type": "stock",
            "symbol": symbol,
            "name": symbol,
            "source": "decision_engine",
            "strategy_module": row.get("strategy_module") or row.get("theme_name") or "--",
            "raw": row,
        })

    return output


def build_candidates(sources: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    alpha_payload = get_alpha_selection_payload(sources)
    alpha_idea_payload = get_alpha_idea_payload(sources)
    forward_payload = get_alpha_forward_payload(sources)
    registry_payload = get_strategy_registry_payload(sources)
    decision_payload = get_decision_payload(sources)
    correlation_payload = get_correlation_payload(sources)

    corr_by_module = correlation_map(correlation_payload)

    candidates = []
    candidates.extend(build_alpha_candidates(alpha_payload, alpha_idea_payload, forward_payload))
    candidates.extend(build_strategy_candidates(registry_payload, corr_by_module))
    candidates.extend(build_stock_candidates(decision_payload))

    seen = set()
    unique_candidates = []

    for item in candidates:
        candidate_id = normalize_id(item.get("candidate_id"))

        if not candidate_id or candidate_id in seen:
            continue

        seen.add(candidate_id)
        unique_candidates.append(item)

    return unique_candidates


def evaluate_core_signals(item: dict[str, Any], backtest_info: dict[str, Any]) -> dict[str, Any]:
    raw = as_dict(item.get("raw"))
    candidate_type = item.get("candidate_type")

    if candidate_type == "alpha":
        forward = as_dict(item.get("forward"))

        score = safe_float(
            raw.get("selection_score")
            or raw.get("composite_score")
            or raw.get("total_score")
            or raw.get("score")
            or raw.get("priority_score"),
            0.0,
        )

        active, strong, strength = score_signal(
            score,
            MIN_ALPHA_SELECTION_SCORE,
            75.0,
        )

        can_forward = (
            raw.get("can_forward_test_now") is True
            or raw.get("can_forward_test") is True
            or safe_int(forward.get("observation_count"), 0) > 0
        )

        can_backtest = (
            raw.get("can_backtest_now") is True
            or raw.get("can_backtest") is True
            or backtest_info.get("supports_item") is True
        )

        validation_passed = can_forward or can_backtest

        reasons = [
            f"Alpha 筛选分：{score}",
            "具备 forward test 条件" if can_forward else "尚未具备 forward test 条件",
            "具备回测支持" if can_backtest else "尚未具备回测支持",
        ]

        return {
            "validation_passed": validation_passed,
            "signals": {
                "alpha_signal": active,
                "alpha_strong": strong,
                "forward_test_signal": can_forward,
                "backtest_signal": can_backtest,
                "validation_signal": validation_passed,
            },
            "scores": {
                "alpha_score": score,
                "core_strength": strength,
            },
            "reasons": reasons,
        }

    if candidate_type == "strategy_module":
        score = safe_float(
            raw.get("module_score")
            or raw.get("quality_score")
            or raw.get("score")
            or raw.get("expected_return_score"),
            0.0,
        )

        active, strong, strength = score_signal(
            score,
            MIN_STRATEGY_MODULE_SCORE,
            70.0,
        )

        portfolio_ready = (
            raw.get("portfolio_ready") is True
            or raw.get("can_enter_portfolio") is True
            or raw.get("eligible_for_portfolio") is True
            or str(raw.get("status") or "").lower() == "portfolio_ready"
        )

        enabled = (
            raw.get("active") is True
            or raw.get("enabled") is True
            or raw.get("is_enabled") is True
            or portfolio_ready
        )

        validation_passed = active or enabled or portfolio_ready

        return {
            "validation_passed": validation_passed,
            "signals": {
                "strategy_signal": active,
                "strategy_strong": strong,
                "portfolio_ready_signal": portfolio_ready,
                "active_signal": enabled,
                "validation_signal": validation_passed,
            },
            "scores": {
                "strategy_module_score": score,
                "core_strength": strength,
            },
            "reasons": [
                f"策略模块评分：{score}",
                "可进入组合" if portfolio_ready else "尚未明确标记为可进入组合",
            ],
        }

    score = safe_float(
        raw.get("stock_score")
        or raw.get("composite_score")
        or raw.get("total_score")
        or raw.get("score"),
        0.0,
    )

    active, strong, strength = score_signal(
        score,
        MIN_STOCK_SCORE,
        75.0,
    )

    action = str(raw.get("action") or "").strip()

    action_support = any(
        keyword in action
        for keyword in ["模拟买入", "提前铺垫", "持有观察", "buy", "prepare", "hold"]
    )

    validation_passed = active or action_support

    return {
        "validation_passed": validation_passed,
        "signals": {
            "stock_signal": active,
            "stock_strong": strong,
            "decision_action_signal": action_support,
            "validation_signal": validation_passed,
        },
        "scores": {
            "stock_score": score,
            "core_strength": strength,
        },
        "reasons": [
            f"个股综合分：{score}",
            f"日级决策动作：{action or '--'}",
        ],
    }


def evaluate_candidate(
    item: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    data_quality_payload = context["data_quality_payload"]
    data_by_symbol = context["data_by_symbol"]
    decision_payload = context["decision_payload"]
    theme_payload = context["theme_payload"]
    backtest_payload = context["backtest_payload"]
    corr_by_module = context["corr_by_module"]
    market_info = context["market_info"]

    global_data_ok, global_data_score, global_data_reasons = global_data_gate(data_quality_payload)

    symbol = normalize_key(item.get("symbol"))
    symbol_data_ok, symbol_data_score, symbol_data_reasons = symbol_data_gate(symbol, data_by_symbol)

    data_gate_passed = global_data_ok and symbol_data_ok
    data_score = min(global_data_score, symbol_data_score) if symbol else global_data_score

    market_mod, market_reasons = market_risk_modifier(market_info)

    raw = as_dict(item.get("raw"))
    module_id = normalize_id(item.get("module_id") or item.get("strategy_module"))
    corr_item = corr_by_module.get(module_id)

    corr_mod, corr_reasons = correlation_modifier(raw, corr_item)
    risk_mod, risk_reasons = item_risk_modifier(raw)

    theme_support = theme_support_for_candidate(item, decision_payload, theme_payload)
    theme_score = safe_float(theme_support.get("theme_score"), None)

    theme_signal, theme_strong, theme_strength = score_signal(theme_score, 55.0, 72.0)

    backtest_info = backtest_support(backtest_payload)
    core = evaluate_core_signals(item, backtest_info)

    market_signal = market_mod >= 0.65
    risk_signal = risk_mod >= 0.70 and corr_mod >= 0.65
    correlation_signal = corr_mod >= 0.75

    consensus_signals = {
        **core["signals"],
        "data_quality_signal": data_gate_passed,
        "theme_signal": theme_signal,
        "theme_strong": theme_strong,
        "market_regime_signal": market_signal,
        "risk_control_signal": risk_signal,
        "correlation_signal": correlation_signal,
    }

    positive_signal_keys = [
        key
        for key, value in consensus_signals.items()
        if value is True
        and key not in ["alpha_strong", "strategy_strong", "stock_strong", "theme_strong"]
    ]

    consensus_count = len(positive_signal_keys)

    base_strength_components = [
        core["scores"].get("core_strength", 0.0),
        theme_strength,
        data_score,
        clamp((backtest_info.get("score") or 0.0) / 100.0, 0.0, 1.0, 0.0),
    ]

    base_strength = sum(base_strength_components) / len(base_strength_components)

    confidence_level = "low"

    if consensus_count >= 4 and core["validation_passed"] and data_gate_passed:
        confidence_level = "high"

    elif consensus_count >= 2 and data_gate_passed:
        confidence_level = "medium"

    confidence_mod = confidence_modifier(confidence_level)

    total_modifier = round(
        market_mod * corr_mod * risk_mod * confidence_mod,
        4,
    )

    base_score = round(base_strength * 100.0, 2)
    risk_adjusted_score = round(base_score * total_modifier, 2)

    gate_failures = []

    if not data_gate_passed:
        gate_failures.append("data_quality_gate")

    if not core["validation_passed"]:
        gate_failures.append("validation_gate")

    if market_mod < 0.45:
        gate_failures.append("market_risk_gate")

    decision_bucket = "research_watch"
    action = "继续观察"

    if not data_gate_passed:
        decision_bucket = "blocked_by_data"
        action = "不进入决策，等待数据补齐"

    elif not core["validation_passed"]:
        decision_bucket = "needs_validation"
        action = "继续验证，不进入组合"

    elif consensus_count >= PORTFOLIO_BUCKET_MIN_CONSENSUS and total_modifier >= 0.45:
        decision_bucket = "portfolio_candidate"
        action = "可进入模拟组合候选"

    elif consensus_count >= WATCH_BUCKET_MIN_CONSENSUS:
        decision_bucket = "small_weight_watch"
        action = "低权重观察"

    if total_modifier < 0.35 and decision_bucket == "portfolio_candidate":
        decision_bucket = "small_weight_watch"
        action = "风险降权后仅低权重观察"

    max_weight = MAX_STOCK_WEIGHT_PCT

    if item.get("candidate_type") == "alpha":
        max_weight = MAX_ALPHA_WEIGHT_PCT

    elif item.get("candidate_type") == "strategy_module":
        max_weight = MAX_STRATEGY_MODULE_WEIGHT_PCT

    base_weight_pct = 0.0

    if decision_bucket == "portfolio_candidate":
        base_weight_pct = max_weight * clamp(base_score / 100.0, 0.0, 1.0, 0.0)

    elif decision_bucket == "small_weight_watch":
        base_weight_pct = max_weight * 0.35 * clamp(base_score / 100.0, 0.0, 1.0, 0.0)

    final_weight_pct = round(base_weight_pct * total_modifier, 4)

    if decision_bucket in ["blocked_by_data", "needs_validation", "research_watch"]:
        final_weight_pct = 0.0

    reasons = (
        global_data_reasons
        + symbol_data_reasons
        + core["reasons"]
        + [theme_support.get("theme_reason") or "暂无主题支持说明"]
        + market_reasons
        + corr_reasons
        + risk_reasons
    )

    downgrade_reasons = []

    if market_mod < 0.70:
        downgrade_reasons.append("市场风险预算导致降权")

    if corr_mod < 0.75:
        downgrade_reasons.append("相关性或分散度不足导致降权")

    if risk_mod < 0.75:
        downgrade_reasons.append("候选自身风险导致降权")

    if confidence_level != "high":
        downgrade_reasons.append("共识置信度未达到 high")

    return {
        "candidate_id": item.get("candidate_id"),
        "candidate_type": item.get("candidate_type"),
        "name": item.get("name"),
        "symbol": item.get("symbol", ""),
        "alpha_id": item.get("alpha_id", ""),
        "module_id": item.get("module_id", ""),
        "strategy_module": item.get("strategy_module", "--"),
        "source": item.get("source", "--"),
        "decision_bucket": decision_bucket,
        "action": action,
        "confidence_level": confidence_level,
        "consensus_count": consensus_count,
        "positive_signals": positive_signal_keys,
        "gate_failures": gate_failures,
        "base_score": base_score,
        "risk_adjusted_score": risk_adjusted_score,
        "base_weight_pct": round(base_weight_pct, 4),
        "final_weight_pct": final_weight_pct,
        "max_weight_pct": max_weight,
        "modifiers": {
            "market_risk_modifier": market_mod,
            "correlation_modifier": corr_mod,
            "item_risk_modifier": risk_mod,
            "confidence_modifier": confidence_mod,
            "total_modifier": total_modifier,
        },
        "scores": {
            **core["scores"],
            "data_quality_score": round(data_score * 100.0, 2),
            "theme_score": theme_score,
            "theme_strength": round(theme_strength, 4),
            "backtest_support_score": backtest_info.get("score"),
        },
        "signals": consensus_signals,
        "theme_support": theme_support,
        "backtest_support": backtest_info,
        "reasons": [
            reason
            for reason in reasons
            if reason and reason != "--"
        ][:20],
        "downgrade_reasons": downgrade_reasons,
        "research_note": "研究模拟融合结论，不是实盘交易指令。",
    }


def summarize_results(
    rows: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    bucket_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}

    total_weight = 0.0
    high_confidence_count = 0

    for row in rows:
        bucket = row.get("decision_bucket", "--")
        candidate_type = row.get("candidate_type", "--")

        bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
        type_counts[candidate_type] = type_counts.get(candidate_type, 0) + 1

        total_weight += safe_float(row.get("final_weight_pct"), 0.0) or 0.0

        if row.get("confidence_level") == "high":
            high_confidence_count += 1

    missing_sources = [
        name
        for name, info in sources.items()
        if info.get("ok") is not True
    ]

    return {
        "candidate_count": len(rows),
        "portfolio_candidate_count": bucket_counts.get("portfolio_candidate", 0),
        "small_weight_watch_count": bucket_counts.get("small_weight_watch", 0),
        "research_watch_count": bucket_counts.get("research_watch", 0),
        "needs_validation_count": bucket_counts.get("needs_validation", 0),
        "blocked_by_data_count": bucket_counts.get("blocked_by_data", 0),
        "high_confidence_count": high_confidence_count,
        "suggested_weight_total_pct": round(total_weight, 4),
        "bucket_counts": bucket_counts,
        "candidate_type_counts": type_counts,
        "missing_or_failed_sources": missing_sources,
        "source_ready_count": len(sources) - len(missing_sources),
        "source_count": len(sources),
    }


def build_decision_fusion_snapshot(
    persist: bool = True,
    append_history: bool = True,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
) -> dict[str, Any]:
    clean_limit = max(
        10,
        min(safe_int(max_candidates, DEFAULT_MAX_CANDIDATES), 1000),
    )

    sources = load_all_sources()

    data_quality_payload = get_data_quality_payload(sources)
    decision_payload = get_decision_payload(sources)
    theme_payload = get_theme_payload(sources)
    backtest_payload = get_backtest_payload(sources)
    correlation_payload = get_correlation_payload(sources)

    candidates = build_candidates(sources)

    context = {
        "data_quality_payload": data_quality_payload,
        "data_by_symbol": data_quality_by_symbol(data_quality_payload),
        "decision_payload": decision_payload,
        "theme_payload": theme_payload,
        "backtest_payload": backtest_payload,
        "correlation_payload": correlation_payload,
        "corr_by_module": correlation_map(correlation_payload),
        "market_info": market_regime_info(decision_payload),
    }

    rows = []

    for candidate in candidates:
        try:
            rows.append(evaluate_candidate(candidate, context))

        except Exception as exc:
            rows.append({
                "candidate_id": candidate.get("candidate_id", "--"),
                "candidate_type": candidate.get("candidate_type", "--"),
                "name": candidate.get("name", "--"),
                "decision_bucket": "evaluation_error",
                "action": "暂不使用",
                "confidence_level": "low",
                "consensus_count": 0,
                "final_weight_pct": 0.0,
                "gate_failures": ["evaluation_error"],
                "reasons": [
                    "候选融合评分异常",
                    repr(exc),
                ],
            })

    rows = sorted(
        rows,
        key=lambda item: (
            item.get("decision_bucket") != "portfolio_candidate",
            -safe_float(item.get("risk_adjusted_score"), 0.0),
            -safe_float(item.get("final_weight_pct"), 0.0),
        ),
    )[:clean_limit]

    summary = summarize_results(rows, sources)

    result = {
        "ok": True,
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_now_iso(),
        "message": (
            "决策融合快照已生成。当前采用门控共识评分："
            "先检查数据和验证门槛，再计算多信号共识，最后用市场风险、相关性和自身风险降权。"
        ),
        "method": {
            "name": "Gated Consensus Scoring",
            "description": "先门控，后共识，再风险降权，最后映射研究模拟仓位。",
            "why_not_simple_weighted_score": (
                "简单加权容易被单一高分项带偏；本方法要求资格门控和多信号共识，"
                "并让风险与相关性拥有降权能力。"
            ),
            "gates": [
                "data_quality_gate",
                "validation_gate",
                "market_risk_gate",
            ],
            "consensus_rules": {
                "portfolio_candidate_min_consensus": PORTFOLIO_BUCKET_MIN_CONSENSUS,
                "watch_bucket_min_consensus": WATCH_BUCKET_MIN_CONSENSUS,
            },
            "position_mapping": {
                "alpha_max_weight_pct": MAX_ALPHA_WEIGHT_PCT,
                "strategy_module_max_weight_pct": MAX_STRATEGY_MODULE_WEIGHT_PCT,
                "stock_max_weight_pct": MAX_STOCK_WEIGHT_PCT,
            },
        },
        "market_info": context["market_info"],
        "summary": summary,
        "source_status": {
            name: {
                "ok": info.get("ok", False),
                "file_exists": info.get("file_exists", False),
                "file_path": info.get("file_path", "--"),
                "message": info.get("message", "--"),
            }
            for name, info in sources.items()
        },
        "fusion_candidates": rows,
        "top_portfolio_candidates": [
            row
            for row in rows
            if row.get("decision_bucket") == "portfolio_candidate"
        ][:20],
        "watch_candidates": [
            row
            for row in rows
            if row.get("decision_bucket") in ["small_weight_watch", "research_watch"]
        ][:40],
        "blocked_or_deferred": [
            row
            for row in rows
            if row.get("decision_bucket") in [
                "blocked_by_data",
                "needs_validation",
                "evaluation_error",
            ]
        ][:40],
    }

    if persist:
        write_decision_fusion_snapshot(result, append_history=append_history)

    return result


def write_decision_fusion_snapshot(
    payload: dict[str, Any],
    append_history: bool = True,
) -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    LATEST_FUSION_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    history_file = HISTORY_DIR / f"{today_text()}.jsonl"

    if append_history:
        with history_file.open("a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "latest_file": str(LATEST_FUSION_FILE),
        "history_file": str(history_file),
    }


def get_decision_fusion_latest() -> dict[str, Any]:
    if not LATEST_FUSION_FILE.exists():
        return {
            "ok": False,
            "module": MODULE_NAME,
            "module_version": MODULE_VERSION,
            "research_mode": RESEARCH_MODE,
            "message": "尚未生成决策融合快照",
            "latest_file_exists": False,
            "latest_file": str(LATEST_FUSION_FILE),
            "summary": {},
            "fusion_candidates": [],
        }

    try:
        payload = json.loads(
            LATEST_FUSION_FILE.read_text(encoding="utf-8")
        )

        return {
            "ok": True,
            "module": MODULE_NAME,
            "module_version": MODULE_VERSION,
            "research_mode": RESEARCH_MODE,
            "message": "最近一次决策融合快照读取成功",
            "latest_file_exists": True,
            "latest_file": str(LATEST_FUSION_FILE),
            "fusion": payload,
            "summary": payload.get("summary", {}),
            "fusion_candidates": payload.get("fusion_candidates", []),
        }

    except Exception as exc:
        return {
            "ok": False,
            "module": MODULE_NAME,
            "module_version": MODULE_VERSION,
            "research_mode": RESEARCH_MODE,
            "message": "读取决策融合快照失败",
            "detail": repr(exc),
            "latest_file_exists": True,
            "latest_file": str(LATEST_FUSION_FILE),
            "summary": {},
            "fusion_candidates": [],
        }


def get_decision_fusion_status() -> dict[str, Any]:
    latest = get_decision_fusion_latest()
    summary = latest.get("summary", {})

    return {
        "ok": latest.get("ok", False),
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "latest_file_exists": latest.get("latest_file_exists", False),
        "latest_file": str(LATEST_FUSION_FILE),
        "candidate_count": summary.get("candidate_count", 0),
        "portfolio_candidate_count": summary.get("portfolio_candidate_count", 0),
        "small_weight_watch_count": summary.get("small_weight_watch_count", 0),
        "blocked_by_data_count": summary.get("blocked_by_data_count", 0),
        "needs_validation_count": summary.get("needs_validation_count", 0),
        "suggested_weight_total_pct": summary.get("suggested_weight_total_pct", 0),
        "message": latest.get("message", "--"),
    }


def run_once() -> dict[str, Any]:
    return build_decision_fusion_snapshot(
        persist=True,
        append_history=True,
    )


if __name__ == "__main__":
    snapshot = run_once()

    print(json.dumps({
        "ok": snapshot.get("ok"),
        "module": snapshot.get("module"),
        "module_version": snapshot.get("module_version"),
        "generated_at": snapshot.get("generated_at"),
        "summary": snapshot.get("summary", {}),
        "latest_file": str(LATEST_FUSION_FILE),
    }, ensure_ascii=False, indent=2))
