"""
曜衡投研台 - Alpha Selection Engine

目标：
1. 汇总 Alpha 候选池、Forward Test 台账、内部 Alpha 回测报告和数据质量。
2. 给每个 Alpha 生成统一筛选分数。
3. 输出哪些 Alpha 可以进入：
   - forward test 优先观察
   - 策略模块候选
   - 继续观察
   - 需要更多历史
   - 暂不采用
4. 不执行真实交易，只用于研究模拟决策。

输入：
- data/alpha_idea_library/alpha_idea_library_latest.json
- data/alpha_forward_tracker/alpha_forward_tracker_latest.json
- data/backtests/internal_alpha_backtest_latest.json
- data/data_quality/data_quality_latest.json

输出：
- data/alpha_selection/alpha_selection_latest.json
- data/alpha_selection/history/YYYY-MM-DD.jsonl
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

ALPHA_IDEA_FILE = DATA_DIR / "alpha_idea_library" / "alpha_idea_library_latest.json"
FORWARD_TRACKER_FILE = DATA_DIR / "alpha_forward_tracker" / "alpha_forward_tracker_latest.json"
BACKTEST_FILE = DATA_DIR / "backtests" / "internal_alpha_backtest_latest.json"
DATA_QUALITY_FILE = DATA_DIR / "data_quality" / "data_quality_latest.json"

OUTPUT_DIR = DATA_DIR / "alpha_selection"
HISTORY_DIR = OUTPUT_DIR / "history"
LATEST_SELECTION_FILE = OUTPUT_DIR / "alpha_selection_latest.json"


@dataclass
class AlphaSelectionConfig:
    max_alpha_count: int = 120
    select_threshold: float = 72.0
    watch_threshold: float = 55.0
    reject_threshold: float = 35.0
    min_data_quality_score: float = 20.0
    forward_completion_bonus_cap: float = 12.0
    backtest_bonus_cap: float = 18.0


@dataclass
class AlphaSelectionResult:
    alpha_id: str
    name: str
    source: str
    category: str
    strategy_module: str
    status: str
    priority: int
    selection_score: float
    selection_bucket: str
    suggested_action: str
    can_compute_now: bool
    can_backtest_now: bool
    can_forward_test_now: bool
    needs_more_history: bool
    data_quality_score: float
    backtest_score: float
    forward_score: float
    forward_observation_count: int
    forward_completed_count: int
    forward_pending_count: int
    forward_average_excess_return_pct: Optional[float]
    forward_positive_rate_pct: Optional[float]
    best_horizon: str
    reasons: List[str]
    risk_notes: List[str]


def utc_now_text() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_text() -> str:
    return date.today().isoformat()


def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def read_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}

    return payload if isinstance(payload, dict) else {}


def write_json_file(path: Path, payload: Dict[str, Any]) -> None:
    ensure_dirs()
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def append_jsonl(path: Path, payload: Dict[str, Any]) -> None:
    ensure_dirs()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def as_array(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def as_object(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default

    try:
        number = float(str(value).replace(",", "").replace("%", "").strip())
    except Exception:
        return default

    if not math.isfinite(number):
        return default

    return number


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except Exception:
        return default


def clean_text(value: Any, fallback: str = "--") -> str:
    if value is None:
        return fallback

    text = str(value).strip()

    if not text:
        return fallback

    return text


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def round_number(value: Any, digits: int = 4) -> float:
    return round(safe_float(value), digits)


def average(values: List[float]) -> Optional[float]:
    clean_values = [
        safe_float(value)
        for value in values
        if value is not None
    ]

    if not clean_values:
        return None

    return sum(clean_values) / len(clean_values)


def positive_rate(values: List[float]) -> Optional[float]:
    clean_values = [
        safe_float(value)
        for value in values
        if value is not None
    ]

    if not clean_values:
        return None

    positive_count = sum(1 for value in clean_values if value > 0)

    return positive_count / len(clean_values) * 100.0


def extract_alpha_idea_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    candidates = [
        payload.get("rows"),
        payload.get("alpha_ideas"),
        payload.get("ideas"),
        payload.get("items"),
    ]

    for candidate in candidates:
        rows = [
            row
            for row in as_array(candidate)
            if isinstance(row, dict)
        ]

        if rows:
            return rows

    return []


def extract_quality_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    candidates = [
        payload.get("rows"),
        payload.get("symbols"),
        payload.get("items"),
    ]

    for candidate in candidates:
        rows = [
            row
            for row in as_array(candidate)
            if isinstance(row, dict)
        ]

        if rows:
            return rows

    return []


def build_data_quality_summary(payload: Dict[str, Any]) -> Dict[str, Any]:
    summary = as_object(payload.get("summary"))
    rows = extract_quality_rows(payload)

    if summary:
        return summary

    quality_scores = [
        safe_float(row.get("quality_score"))
        for row in rows
    ]

    return {
        "symbol_count": len(rows),
        "average_quality_score": average(quality_scores) or 0.0,
        "alpha_scoring_ready_count": sum(
            1 for row in rows if row.get("usable_for_alpha_scoring") is True
        ),
        "backtest_ready_count": sum(
            1 for row in rows if row.get("usable_for_backtest") is True
        ),
    }


def build_alpha_quality_score(data_quality_payload: Dict[str, Any]) -> float:
    summary = build_data_quality_summary(data_quality_payload)

    average_quality_score = safe_float(
        summary.get("average_quality_score"),
        0.0,
    )

    alpha_ready_count = safe_float(
        summary.get("alpha_scoring_ready_count"),
        0.0,
    )

    symbol_count = max(
        1.0,
        safe_float(summary.get("symbol_count"), 1.0),
    )

    alpha_ready_ratio = alpha_ready_count / symbol_count

    score = (
        clamp(average_quality_score, 0.0, 100.0) * 0.60
        +
        clamp(alpha_ready_ratio * 100.0, 0.0, 100.0) * 0.40
    )

    return round_number(score, 2)


def extract_forward_tasks(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        task
        for task in as_array(payload.get("tasks"))
        if isinstance(task, dict)
    ]


def flatten_forward_observations(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    direct_rows = payload.get("observations")

    for item in as_array(direct_rows):
        if isinstance(item, dict):
            rows.append(item)

    for task in extract_forward_tasks(payload):
        alpha_id = clean_text(task.get("alpha_id"), "UNKNOWN_ALPHA")
        alpha_name = clean_text(task.get("alpha_name") or task.get("name"), alpha_id)

        for obs in as_array(task.get("observations")):
            if not isinstance(obs, dict):
                continue

            row = dict(obs)
            row.setdefault("alpha_id", alpha_id)
            row.setdefault("alpha_name", alpha_name)
            rows.append(row)

    return rows


def group_forward_by_alpha(payload: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}

    for row in flatten_forward_observations(payload):
        alpha_id = clean_text(row.get("alpha_id"), "")

        if not alpha_id:
            continue

        grouped.setdefault(alpha_id, []).append(row)

    return grouped


def completed_forward_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []

    for row in rows:
        status = clean_text(row.get("result_status") or row.get("completion_status"), "").lower()

        has_result = (
            row.get("excess_return_pct") is not None
            or row.get("result_return_pct") is not None
            or row.get("actual_return_pct") is not None
        )

        if status in {"completed", "done", "reviewed"} or has_result:
            result.append(row)

    return result


def pending_forward_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []

    for row in rows:
        status = clean_text(row.get("result_status") or row.get("completion_status"), "pending").lower()

        if status in {"pending", "waiting", "open", "--"}:
            result.append(row)

    return result


def calculate_forward_score(rows: List[Dict[str, Any]], config: AlphaSelectionConfig) -> Dict[str, Any]:
    completed_rows = completed_forward_rows(rows)
    pending_rows = pending_forward_rows(rows)

    if not rows:
        return {
            "forward_score": 0.0,
            "observation_count": 0,
            "completed_count": 0,
            "pending_count": 0,
            "average_excess_return_pct": None,
            "positive_rate_pct": None,
            "reason": "尚未进入 forward test 台账",
        }

    if not completed_rows:
        observation_bonus = clamp(len(rows) * 0.25, 0.0, 8.0)

        return {
            "forward_score": round_number(observation_bonus, 2),
            "observation_count": len(rows),
            "completed_count": 0,
            "pending_count": len(pending_rows),
            "average_excess_return_pct": None,
            "positive_rate_pct": None,
            "reason": "已有 forward test 观察任务，但暂未完成收益复盘",
        }

    excess_values = []

    for row in completed_rows:
        value = (
            row.get("excess_return_pct")
            if row.get("excess_return_pct") is not None
            else row.get("result_return_pct")
        )

        if value is None:
            value = row.get("actual_return_pct")

        excess_values.append(safe_float(value))

    avg_excess = average(excess_values)
    pos_rate = positive_rate(excess_values)

    excess_score = clamp((avg_excess or 0.0) * 6.0, -12.0, 18.0)
    hit_score = clamp(((pos_rate or 0.0) - 50.0) * 0.30, -8.0, 12.0)
    sample_bonus = clamp(len(completed_rows) * 0.40, 0.0, config.forward_completion_bonus_cap)

    forward_score = excess_score + hit_score + sample_bonus

    return {
        "forward_score": round_number(forward_score, 2),
        "observation_count": len(rows),
        "completed_count": len(completed_rows),
        "pending_count": len(pending_rows),
        "average_excess_return_pct": round_number(avg_excess, 4) if avg_excess is not None else None,
        "positive_rate_pct": round_number(pos_rate, 2) if pos_rate is not None else None,
        "reason": "已读取 forward test 完成结果",
    }


def extract_backtest_horizons(payload: Dict[str, Any]) -> Dict[str, Any]:
    return as_object(payload.get("horizons"))


def calculate_backtest_score_for_alpha(alpha_id: str, backtest_payload: Dict[str, Any], config: AlphaSelectionConfig) -> Dict[str, Any]:
    horizons = extract_backtest_horizons(backtest_payload)

    if not horizons:
        return {
            "backtest_score": 0.0,
            "best_horizon": "--",
            "reason": "尚未生成内部 Alpha 回测报告",
        }

    best_score = -999.0
    best_horizon = "--"
    reasons = []

    for horizon, item in horizons.items():
        if not isinstance(item, dict):
            continue

        bucket = as_object(item.get("bucket_summary"))
        correlations = as_object(item.get("alpha_correlations"))
        alpha_corr = as_object(correlations.get(alpha_id))
        composite_corr = as_object(correlations.get("YAOHENG_COMPOSITE_SCORE"))

        spread = (
            bucket.get("top_minus_bottom_excess_return_pct")
            if bucket.get("top_minus_bottom_excess_return_pct") is not None
            else bucket.get("high_minus_low_return_pct")
        )

        spread_score = clamp(safe_float(spread) * 5.0, -12.0, 18.0)

        rank_ic = (
            alpha_corr.get("spearman_rank_ic_excess_return")
            if alpha_corr.get("spearman_rank_ic_excess_return") is not None
            else alpha_corr.get("correlation")
        )

        if rank_ic is None:
            rank_ic = composite_corr.get("spearman_rank_ic_excess_return")

        if rank_ic is None:
            rank_ic = composite_corr.get("correlation")

        ic_score = clamp(safe_float(rank_ic) * 80.0, -10.0, 16.0)

        sample_count = safe_float(bucket.get("sample_count"), 0.0)
        sample_score = clamp(sample_count / 100.0, 0.0, 6.0)

        readiness = as_object(item.get("readiness"))
        readiness_status = clean_text(readiness.get("status"), "")

        readiness_bonus = 0.0
        if readiness_status == "backtest_ready":
            readiness_bonus = 6.0
        elif readiness_status == "needs_more_history":
            readiness_bonus = -2.0
        elif readiness_status == "needs_alpha_improvement":
            readiness_bonus = -6.0

        horizon_score = spread_score + ic_score + sample_score + readiness_bonus

        reasons.append(
            f"{horizon}D: spread={round_number(spread, 4)}, ic={round_number(rank_ic, 4)}, score={round_number(horizon_score, 2)}"
        )

        if horizon_score > best_score:
            best_score = horizon_score
            best_horizon = str(horizon)

    if best_score == -999.0:
        return {
            "backtest_score": 0.0,
            "best_horizon": "--",
            "reason": "回测报告存在，但没有可读取的分周期结果",
        }

    return {
        "backtest_score": round_number(
            clamp(best_score, -20.0, config.backtest_bonus_cap),
            2,
        ),
        "best_horizon": best_horizon,
        "reason": "；".join(reasons[:5]),
    }


def base_score_from_alpha(alpha: Dict[str, Any]) -> float:
    priority = clamp(safe_float(alpha.get("priority"), 0.0), 0.0, 100.0)

    score = priority * 0.45

    if alpha.get("can_compute_now") is True:
        score += 12.0

    if alpha.get("can_forward_test_now") is True:
        score += 10.0

    if alpha.get("can_backtest_now") is True:
        score += 8.0

    status = clean_text(alpha.get("status"), "")

    if status == "needs_more_history":
        score -= 3.0
    elif status == "external_only":
        score -= 8.0
    elif status == "idea_only":
        score -= 10.0

    source = clean_text(alpha.get("source"), "")

    if "yaoheng" in source:
        score += 5.0
    elif "worldquant" in source:
        score += 3.0

    return score


def build_selection_bucket(score: float, alpha: Dict[str, Any], config: AlphaSelectionConfig) -> Dict[str, str]:
    if alpha.get("can_compute_now") is not True:
        return {
            "bucket": "needs_more_history",
            "action": "继续补齐数据，不进入策略模块",
        }

    if score >= config.select_threshold:
        return {
            "bucket": "selected_for_forward_test",
            "action": "优先进入 forward test 和策略模块候选观察",
        }

    if score >= config.watch_threshold:
        return {
            "bucket": "watchlist",
            "action": "继续观察，等待更多 forward test 或回测确认",
        }

    if score < config.reject_threshold:
        return {
            "bucket": "not_selected",
            "action": "暂不采用，后续若数据改善再复查",
        }

    return {
        "bucket": "needs_more_evidence",
        "action": "证据不足，保持研究观察",
    }


def build_alpha_selection_rows(
    config: AlphaSelectionConfig,
    alpha_ideas_payload: Dict[str, Any],
    forward_payload: Dict[str, Any],
    backtest_payload: Dict[str, Any],
    data_quality_payload: Dict[str, Any],
) -> List[AlphaSelectionResult]:
    alpha_rows = extract_alpha_idea_rows(alpha_ideas_payload)
    forward_by_alpha = group_forward_by_alpha(forward_payload)
    data_quality_score = build_alpha_quality_score(data_quality_payload)

    results: List[AlphaSelectionResult] = []

    for alpha in alpha_rows[: config.max_alpha_count]:
        alpha_id = clean_text(alpha.get("alpha_id") or alpha.get("id"), "UNKNOWN_ALPHA")
        forward_rows = forward_by_alpha.get(alpha_id, [])

        forward_result = calculate_forward_score(
            rows=forward_rows,
            config=config,
        )

        backtest_result = calculate_backtest_score_for_alpha(
            alpha_id=alpha_id,
            backtest_payload=backtest_payload,
            config=config,
        )

        score = (
            base_score_from_alpha(alpha)
            +
            safe_float(forward_result.get("forward_score"))
            +
            safe_float(backtest_result.get("backtest_score"))
        )

        if data_quality_score < config.min_data_quality_score:
            score -= 6.0

        score = round_number(clamp(score, 0.0, 100.0), 2)

        bucket = build_selection_bucket(
            score=score,
            alpha=alpha,
            config=config,
        )

        reasons = [
            f"基础分来自 priority / 可计算状态 / 来源结构",
            f"数据质量分：{data_quality_score}",
            f"回测贡献：{backtest_result.get('backtest_score')}；{backtest_result.get('reason')}",
            f"Forward 贡献：{forward_result.get('forward_score')}；{forward_result.get('reason')}",
        ]

        if alpha.get("needs_more_history"):
            reasons.append("该 Alpha 仍标记为需要更多历史数据")

        risk_notes = []

        for key in ["risk_notes", "failure_modes"]:
            for item in as_array(alpha.get(key)):
                risk_notes.append(clean_text(item))

        result = AlphaSelectionResult(
            alpha_id=alpha_id,
            name=clean_text(alpha.get("name") or alpha.get("alpha_name"), alpha_id),
            source=clean_text(alpha.get("source"), "--"),
            category=clean_text(alpha.get("category") or alpha.get("alpha_type"), "--"),
            strategy_module=clean_text(alpha.get("strategy_module") or alpha.get("module"), "--"),
            status=clean_text(alpha.get("status"), "--"),
            priority=safe_int(alpha.get("priority"), 0),
            selection_score=score,
            selection_bucket=bucket["bucket"],
            suggested_action=bucket["action"],
            can_compute_now=bool(alpha.get("can_compute_now")),
            can_backtest_now=bool(alpha.get("can_backtest_now")),
            can_forward_test_now=bool(alpha.get("can_forward_test_now")),
            needs_more_history=bool(alpha.get("needs_more_history")),
            data_quality_score=data_quality_score,
            backtest_score=safe_float(backtest_result.get("backtest_score")),
            forward_score=safe_float(forward_result.get("forward_score")),
            forward_observation_count=safe_int(forward_result.get("observation_count"), 0),
            forward_completed_count=safe_int(forward_result.get("completed_count"), 0),
            forward_pending_count=safe_int(forward_result.get("pending_count"), 0),
            forward_average_excess_return_pct=forward_result.get("average_excess_return_pct"),
            forward_positive_rate_pct=forward_result.get("positive_rate_pct"),
            best_horizon=clean_text(backtest_result.get("best_horizon"), "--"),
            reasons=reasons,
            risk_notes=risk_notes,
        )

        results.append(result)

    results.sort(
        key=lambda item: (
            item.selection_bucket != "selected_for_forward_test",
            -item.selection_score,
            -item.priority,
            item.alpha_id,
        )
    )

    return results


def build_summary(rows: List[AlphaSelectionResult]) -> Dict[str, Any]:
    bucket_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    module_counts: Dict[str, int] = {}

    for row in rows:
        bucket_counts[row.selection_bucket] = bucket_counts.get(row.selection_bucket, 0) + 1
        source_counts[row.source] = source_counts.get(row.source, 0) + 1
        module_counts[row.strategy_module] = module_counts.get(row.strategy_module, 0) + 1

    selected_rows = [
        row
        for row in rows
        if row.selection_bucket == "selected_for_forward_test"
    ]

    watch_rows = [
        row
        for row in rows
        if row.selection_bucket in {"watchlist", "needs_more_evidence"}
    ]

    return {
        "alpha_count": len(rows),
        "selected_count": len(selected_rows),
        "watch_count": len(watch_rows),
        "needs_more_history_count": bucket_counts.get("needs_more_history", 0),
        "not_selected_count": bucket_counts.get("not_selected", 0),
        "bucket_counts": bucket_counts,
        "source_counts": source_counts,
        "strategy_module_counts": module_counts,
        "top_selected_alpha_ids": [
            row.alpha_id
            for row in selected_rows[:10]
        ],
        "top_watch_alpha_ids": [
            row.alpha_id
            for row in watch_rows[:10]
        ],
    }


def build_alpha_selection_snapshot(
    write_file: bool = True,
    append_history: bool = True,
) -> Dict[str, Any]:
    config = AlphaSelectionConfig()

    alpha_ideas_payload = read_json_file(ALPHA_IDEA_FILE)
    forward_payload = read_json_file(FORWARD_TRACKER_FILE)
    backtest_payload = read_json_file(BACKTEST_FILE)
    data_quality_payload = read_json_file(DATA_QUALITY_FILE)

    rows = build_alpha_selection_rows(
        config=config,
        alpha_ideas_payload=alpha_ideas_payload,
        forward_payload=forward_payload,
        backtest_payload=backtest_payload,
        data_quality_payload=data_quality_payload,
    )

    snapshot = {
        "ok": True,
        "module": "alpha_selection_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_now_text(),
        "message": "Alpha 筛选评分已生成",
        "config": asdict(config),
        "input_status": {
            "alpha_idea_file_exists": ALPHA_IDEA_FILE.exists(),
            "forward_tracker_file_exists": FORWARD_TRACKER_FILE.exists(),
            "backtest_file_exists": BACKTEST_FILE.exists(),
            "data_quality_file_exists": DATA_QUALITY_FILE.exists(),
        },
        "summary": build_summary(rows),
        "rows": [
            asdict(row)
            for row in rows
        ],
        "notes": [
            "本模块只负责研究模拟筛选，不执行真实交易。",
            "selected_for_forward_test 代表优先观察，不代表买入。",
            "watchlist 代表需要更多 forward test 或回测确认。",
            "needs_more_history 代表数据覆盖不足，应先补齐历史数据。",
            "后续可将 selected alpha 接入 strategy_module_registry 和 portfolio_allocator。",
        ],
    }

    if write_file:
        write_json_file(LATEST_SELECTION_FILE, snapshot)

    if append_history:
        append_jsonl(
            HISTORY_DIR / f"{today_text()}.jsonl",
            {
                "written_at": utc_now_text(),
                "module": snapshot["module"],
                "module_version": snapshot["module_version"],
                "summary": snapshot["summary"],
                "rows": snapshot["rows"],
            },
        )

    return snapshot


def get_alpha_selection_latest() -> Dict[str, Any]:
    if not LATEST_SELECTION_FILE.exists():
        return {
            "ok": False,
            "module": "alpha_selection_engine",
            "module_version": MODULE_VERSION,
            "message": "尚未生成 Alpha 筛选结果",
            "latest_file_exists": False,
            "latest_file": str(LATEST_SELECTION_FILE),
        }

    try:
        payload = json.loads(LATEST_SELECTION_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "module": "alpha_selection_engine",
            "module_version": MODULE_VERSION,
            "message": "读取 Alpha 筛选结果失败",
            "detail": repr(exc),
            "latest_file_exists": True,
            "latest_file": str(LATEST_SELECTION_FILE),
        }

    payload["latest_file_exists"] = True
    payload["latest_file"] = str(LATEST_SELECTION_FILE)

    return payload


def selected_alpha_rows(limit: int = 20) -> List[Dict[str, Any]]:
    payload = get_alpha_selection_latest()

    if not payload.get("ok"):
        return []

    rows = [
        row
        for row in as_array(payload.get("rows"))
        if isinstance(row, dict)
        and row.get("selection_bucket") == "selected_for_forward_test"
    ]

    rows.sort(
        key=lambda item: safe_float(item.get("selection_score")),
        reverse=True,
    )

    return rows[:limit]


def print_alpha_selection_report(snapshot: Dict[str, Any]) -> None:
    summary = snapshot.get("summary", {})
    rows = as_array(snapshot.get("rows"))

    print("alpha_selection_engine module:", snapshot.get("module_version", MODULE_VERSION))
    print("generated_at:", snapshot.get("generated_at", "--"))
    print("message:", snapshot.get("message", "--"))
    print("alpha_count:", summary.get("alpha_count", 0))
    print("selected_count:", summary.get("selected_count", 0))
    print("watch_count:", summary.get("watch_count", 0))
    print("needs_more_history_count:", summary.get("needs_more_history_count", 0))
    print("bucket_counts:", summary.get("bucket_counts", {}))

    print()
    print("Top Alpha selections:")

    for row in rows[:20]:
        print(
            f"- {row.get('alpha_id', '--')}: "
            f"score={row.get('selection_score', 0)} | "
            f"bucket={row.get('selection_bucket', '--')} | "
            f"module={row.get('strategy_module', '--')} | "
            f"action={row.get('suggested_action', '--')}"
        )

    print()
    print("report saved:")
    print(LATEST_SELECTION_FILE)


if __name__ == "__main__":
    result = build_alpha_selection_snapshot()
    print_alpha_selection_report(result)
