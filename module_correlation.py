from __future__ import annotations

import datetime
import itertools
import json
import math
import re
import tempfile
from pathlib import Path
from typing import Any


# ============================================================
# 曜衡投研台：策略模块相关性评估
#
# 研究模拟用途：
# - 评估不同策略模块之间是否高度重叠
# - 为 portfolio_allocator.py 提供“低相关 + 高质量”的组合输入
# - 识别主题、事件、Alpha、风控、盘中信号等模块之间的重复暴露
# - 数据不足时不伪造收益相关性，只输出结构相关性和缺口提示
# - 不执行真实交易
# ============================================================


MODULE_VERSION = "1.1.0"
MODULE_NAME = "module_correlation"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 路径
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

OUTPUT_DIR = DATA_DIR / "module_correlation"
HISTORY_DIR = OUTPUT_DIR / "history"
LATEST_MODULE_CORRELATION_FILE = OUTPUT_DIR / "module_correlation_latest.json"

STRATEGY_REGISTRY_CANDIDATES = [
    DATA_DIR / "strategy_module_registry" / "strategy_module_registry_latest.json",
    DATA_DIR / "strategy_modules" / "strategy_module_registry_latest.json",
    DATA_DIR / "strategy_module_registry_latest.json",
]

ALPHA_FORWARD_TRACKER_CANDIDATES = [
    DATA_DIR / "alpha_forward_tracker" / "alpha_forward_tracker_latest.json",
    DATA_DIR / "alpha_forward_tracker_latest.json",
]

INTERNAL_ALPHA_BACKTEST_CANDIDATES = [
    DATA_DIR / "backtests" / "internal_alpha_backtest_latest.json",
    DATA_DIR / "internal_alpha_backtest" / "internal_alpha_backtest_latest.json",
    DATA_DIR / "alpha_backtest" / "internal_alpha_backtest_latest.json",
    DATA_DIR / "internal_alpha_backtest_latest.json",
]

PORTFOLIO_ALLOCATION_CANDIDATES = [
    DATA_DIR / "portfolio_allocation" / "portfolio_allocation_latest.json",
    DATA_DIR / "portfolio_allocation_latest.json",
]


# ============================================================
# 参数
# ============================================================

MIN_EMPIRICAL_OVERLAP = 8

HIGH_EMPIRICAL_CORRELATION = 0.75
MODERATE_EMPIRICAL_CORRELATION = 0.45

HIGH_STRUCTURAL_OVERLAP = 0.65
MODERATE_STRUCTURAL_OVERLAP = 0.35

DEFAULT_MODULE_WEIGHT_CAP_PCT = 10.0
HIGH_CORRELATION_WEIGHT_CAP_PCT = 6.0
STRUCTURAL_OVERLAP_WEIGHT_CAP_PCT = 8.0
DIVERSIFIER_WEIGHT_CAP_PCT = 12.0

MAX_PORTFOLIO_READY_MODULES = 12
MAX_PAIR_OUTPUT = 300


# ============================================================
# 基础工具
# ============================================================

def utc_now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def today_text() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def ensure_output_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(
        "w",
        delete=False,
        dir=str(path.parent),
        encoding="utf-8",
    ) as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temp_path = Path(handle.name)

    temp_path.replace(path)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        handle.write("\n")


def read_json_file(path: Path) -> dict[str, Any]:
    try:
        if not path.exists():
            return {}

        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)

        if isinstance(payload, dict):
            return payload

        if isinstance(payload, list):
            return {
                "rows": payload,
            }

        return {}

    except Exception as exc:
        return {
            "ok": False,
            "message": "JSON 文件读取失败",
            "detail": repr(exc),
            "path": str(path),
        }


def first_existing_path(candidates: list[Path]) -> Path | None:
    for path in candidates:
        if path.exists():
            return path

    return None


def safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value in (None, "", "--"):
            return default

        number = float(value)

        if not math.isfinite(number):
            return default

        return number

    except Exception:
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in (None, "", "--"):
            return default

        return int(value)

    except Exception:
        return default


def safe_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value

    if value in (None, "", "--"):
        return default

    text = str(value).strip().lower()

    if text in (
        "true",
        "yes",
        "y",
        "1",
        "ready",
        "enabled",
        "allow",
        "allowed",
        "是",
        "可用",
        "启用",
    ):
        return True

    if text in (
        "false",
        "no",
        "n",
        "0",
        "disabled",
        "blocked",
        "否",
        "禁用",
    ):
        return False

    return default


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []

    if isinstance(value, list):
        return value

    if isinstance(value, tuple):
        return list(value)

    if isinstance(value, set):
        return list(value)

    return [value]


def clean_id(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^A-Za-z0-9_\-\.]+", "_", text)
    text = text.strip("_")

    return (text or "UNKNOWN").upper()


def clean_text(value: Any, fallback: str = "--") -> str:
    text = str(value or "").strip()
    return text if text else fallback


def date_part(value: Any) -> str:
    text = str(value or "").strip()

    if not text:
        return "--"

    match = re.search(r"\d{4}-\d{2}-\d{2}", text)

    if match:
        return match.group(0)

    return text[:10]


def round_number(value: Any, digits: int = 4) -> float:
    number = safe_float(value, 0.0)

    if number is None:
        number = 0.0

    return round(number, digits)


def unique_clean_strings(values: list[Any]) -> list[str]:
    output: list[str] = []
    seen = set()

    for value in values:
        if value in (None, "", "--"):
            continue

        if isinstance(value, dict):
            value = (
                value.get("alpha_id")
                or value.get("id")
                or value.get("symbol")
                or value.get("name")
                or value.get("module_id")
            )

        text = str(value or "").strip()

        if not text:
            continue

        normalized = text.upper()

        if normalized in seen:
            continue

        seen.add(normalized)
        output.append(normalized)

    return output


def keyword_tokens(value: Any) -> list[str]:
    text = str(value or "").lower()
    tokens = re.findall(r"[a-z0-9_]{3,}|[\u4e00-\u9fff]{2,}", text)

    stop_words = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "strategy",
        "module",
        "alpha",
        "score",
        "signal",
        "using",
        "based",
        "market",
        "research",
        "simulation",
        "portfolio",
        "factor",
        "当前",
        "用于",
        "进行",
        "研究",
        "模拟",
        "策略",
        "模块",
        "信号",
        "组合",
        "评分",
        "仓位",
    }

    output: list[str] = []
    seen = set()

    for token in tokens:
        if token in stop_words:
            continue

        if token in seen:
            continue

        seen.add(token)
        output.append(token)

    return output[:80]


def jaccard_similarity(left_values: list[Any], right_values: list[Any]) -> float:
    left = set(unique_clean_strings(left_values))
    right = set(unique_clean_strings(right_values))

    if not left or not right:
        return 0.0

    return len(left & right) / len(left | right)


def rows_from_candidate_fields(payload: Any, field_names: list[str]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if not isinstance(payload, dict):
        return []

    for field in field_names:
        value = payload.get(field)

        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

        if isinstance(value, dict):
            rows = []

            for key, item in value.items():
                if isinstance(item, dict):
                    row = dict(item)
                    row.setdefault("module_id", key)
                    rows.append(row)

            if rows:
                return rows

    return []


def unwrap_payload(payload: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}

    for key in keys:
        value = payload.get(key)

        if isinstance(value, dict):
            return value

    return payload


# ============================================================
# 数据读取
# ============================================================

def load_strategy_registry() -> tuple[dict[str, Any], dict[str, Any]]:
    path = first_existing_path(STRATEGY_REGISTRY_CANDIDATES)

    if path is None:
        return {}, {
            "strategy_registry_file_exists": False,
            "strategy_registry_file_path": "--",
        }

    return read_json_file(path), {
        "strategy_registry_file_exists": True,
        "strategy_registry_file_path": str(path),
    }


def load_forward_tracker() -> tuple[dict[str, Any], dict[str, Any]]:
    path = first_existing_path(ALPHA_FORWARD_TRACKER_CANDIDATES)

    if path is None:
        return {}, {
            "alpha_forward_tracker_file_exists": False,
            "alpha_forward_tracker_file_path": "--",
        }

    return read_json_file(path), {
        "alpha_forward_tracker_file_exists": True,
        "alpha_forward_tracker_file_path": str(path),
    }


def load_backtest() -> tuple[dict[str, Any], dict[str, Any]]:
    path = first_existing_path(INTERNAL_ALPHA_BACKTEST_CANDIDATES)

    if path is None:
        return {}, {
            "internal_alpha_backtest_file_exists": False,
            "internal_alpha_backtest_file_path": "--",
        }

    return read_json_file(path), {
        "internal_alpha_backtest_file_exists": True,
        "internal_alpha_backtest_file_path": str(path),
    }


def load_portfolio_allocation() -> tuple[dict[str, Any], dict[str, Any]]:
    path = first_existing_path(PORTFOLIO_ALLOCATION_CANDIDATES)

    if path is None:
        return {}, {
            "portfolio_allocation_file_exists": False,
            "portfolio_allocation_file_path": "--",
        }

    return read_json_file(path), {
        "portfolio_allocation_file_exists": True,
        "portfolio_allocation_file_path": str(path),
    }


# ============================================================
# 策略模块归一化
# ============================================================

def extract_strategy_module_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    field_names = [
        "strategy_modules",
        "modules",
        "rows",
        "items",
        "registry",
        "strategy_module_registry",
        "enabled_modules",
        "all_modules",
    ]

    direct = rows_from_candidate_fields(payload, field_names)

    if direct:
        return direct

    for key in (
        "registry",
        "strategy_module_registry",
        "module_registry",
        "snapshot",
    ):
        nested = payload.get(key)
        rows = rows_from_candidate_fields(nested, field_names)

        if rows:
            return rows

    return []


def extract_alpha_ids(raw: dict[str, Any]) -> list[str]:
    values = []

    for key in (
        "alpha_ids",
        "linked_alpha_ids",
        "selected_alpha_ids",
        "top_alpha_ids",
        "watch_alpha_ids",
        "candidate_alpha_ids",
        "alphas",
        "alpha_ideas",
        "alpha_definitions",
    ):
        value = raw.get(key)

        if isinstance(value, list):
            values.extend(value)

        elif isinstance(value, dict):
            values.extend(value.keys())
            values.extend(value.values())

    return unique_clean_strings(values)


def extract_symbols(raw: dict[str, Any]) -> list[str]:
    values = []

    for key in (
        "symbols",
        "candidate_symbols",
        "watch_symbols",
        "representative_symbols",
        "tickers",
        "universe",
        "symbol_universe",
        "portfolio_symbols",
    ):
        value = raw.get(key)

        if isinstance(value, list):
            values.extend(value)

        elif isinstance(value, dict):
            values.extend(value.keys())

    return unique_clean_strings(values)


def normalize_module_family(raw_type: Any, raw_name: Any, description: Any = "") -> str:
    text = f"{raw_type} {raw_name} {description}".lower()

    if any(key in text for key in ("theme", "主题", "sector", "行业", "主线")):
        return "theme"

    if any(key in text for key in ("event", "news", "事件", "资讯", "新闻")):
        return "event"

    if any(key in text for key in ("alpha", "因子", "momentum", "quality", "volatility", "trend")):
        return "alpha"

    if any(key in text for key in ("risk", "风险", "defensive", "drawdown", "回撤")):
        return "risk_control"

    if any(key in text for key in ("portfolio", "allocator", "仓位", "组合")):
        return "portfolio"

    if any(key in text for key in ("realtime", "intraday", "盘中", "signal", "信号")):
        return "realtime_signal"

    return "other"


def normalize_strategy_module(raw: dict[str, Any], index: int) -> dict[str, Any]:
    name = (
        raw.get("display_name")
        or raw.get("name")
        or raw.get("module_name")
        or raw.get("title")
        or f"Strategy Module {index + 1}"
    )

    module_id = clean_id(
        raw.get("module_id")
        or raw.get("id")
        or raw.get("strategy_module_id")
        or name
    )

    module_type = (
        raw.get("module_type")
        or raw.get("type")
        or raw.get("category")
        or raw.get("style")
        or "unknown"
    )

    status = (
        raw.get("status")
        or raw.get("readiness_status")
        or raw.get("portfolio_status")
        or "--"
    )

    description = " ".join(
        str(item)
        for item in [
            raw.get("description"),
            raw.get("factor_logic"),
            raw.get("research_note"),
            raw.get("where_it_works"),
            raw.get("portfolio_use"),
            raw.get("failure_modes"),
        ]
        if item
    )

    allowed = (
        safe_bool(raw.get("allowed_for_portfolio"), False)
        or safe_bool(raw.get("portfolio_ready"), False)
        or safe_bool(raw.get("can_enter_portfolio"), False)
    )

    family = normalize_module_family(module_type, name, description)

    return {
        "module_id": module_id,
        "name": str(name),
        "module_type": str(module_type),
        "module_family": family,
        "status": str(status),
        "enabled": safe_bool(raw.get("enabled"), True),
        "allowed_for_portfolio": allowed,
        "needs_backtest": safe_bool(raw.get("needs_backtest"), False),
        "needs_forward_test": safe_bool(raw.get("needs_forward_test"), False),
        "priority": safe_float(raw.get("priority"), None),
        "quality_score": safe_float(raw.get("quality_score"), None),
        "default_weight_hint": safe_float(raw.get("default_weight_hint"), None),
        "max_weight_hint": safe_float(raw.get("max_weight_hint"), None),
        "alpha_ids": extract_alpha_ids(raw),
        "symbols": extract_symbols(raw),
        "sources": unique_clean_strings(
            as_list(raw.get("sources") or raw.get("data_sources") or raw.get("source"))
        ),
        "keywords": keyword_tokens(description),
        "description": description[:800],
    }


def build_module_lookup(modules: list[dict[str, Any]]) -> dict[str, str]:
    lookup = {}

    for module in modules:
        module_id = module.get("module_id")

        if not module_id:
            continue

        lookup[clean_id(module_id)] = module_id
        lookup[clean_id(module.get("name"))] = module_id

        for alpha_id in module.get("alpha_ids", []):
            lookup[clean_id(alpha_id)] = module_id

    return lookup


# ============================================================
# Forward / Backtest 收益序列提取
# ============================================================

def extract_forward_observations(
    payload: dict[str, Any],
    module_lookup: dict[str, str],
) -> list[dict[str, Any]]:
    tracker = unwrap_payload(
        payload,
        (
            "alpha_forward_tracker",
            "forward_tracker",
            "tracker",
            "snapshot",
        ),
    )

    observations = []

    for field in (
        "observations",
        "rows",
        "items",
        "due_observations",
        "completed_observations",
    ):
        for item in as_list(tracker.get(field)):
            if isinstance(item, dict):
                observations.append(dict(item))

    for task in as_list(tracker.get("tasks")):
        if not isinstance(task, dict):
            continue

        task_alpha_id = task.get("alpha_id") or task.get("id") or "--"
        task_module = (
            task.get("strategy_module")
            or task.get("module_id")
            or task.get("module")
            or ""
        )
        task_name = task.get("alpha_name") or task.get("name") or "--"

        for observation in as_list(task.get("observations")):
            if not isinstance(observation, dict):
                continue

            row = dict(observation)
            row.setdefault("alpha_id", task_alpha_id)
            row.setdefault("alpha_name", task_name)
            row.setdefault("strategy_module", task_module)
            row.setdefault("expected_edge", task.get("expected_edge", "--"))
            observations.append(row)

    output = []

    for row in observations:
        alpha_id = row.get("alpha_id") or row.get("id") or "--"
        raw_module = row.get("strategy_module") or row.get("module_id") or row.get("module") or ""

        module_id = (
            module_lookup.get(clean_id(raw_module))
            or module_lookup.get(clean_id(alpha_id))
            or clean_id(raw_module or "UNMAPPED")
        )

        result_return = None

        for key in (
            "excess_return_pct",
            "alpha_excess_return_pct",
            "result_return_pct",
            "actual_return_pct",
            "return_pct",
        ):
            result_return = safe_float(row.get(key), None)

            if result_return is not None:
                break

        output.append(
            {
                "module_id": clean_id(module_id),
                "alpha_id": clean_id(alpha_id),
                "symbol": str(row.get("symbol") or row.get("benchmark_symbol") or "--").upper(),
                "horizon_days": row.get("horizon_days") or row.get("horizon") or "--",
                "observation_date": date_part(row.get("observation_date") or row.get("created_at")),
                "due_date": date_part(row.get("due_date") or row.get("review_date")),
                "result_status": str(
                    row.get("result_status")
                    or row.get("completion_status")
                    or row.get("status")
                    or "--"
                ),
                "result_return_pct": result_return,
                "expected_edge": row.get("expected_edge") or row.get("notes") or "--",
            }
        )

    return output


def extract_backtest_module_points(
    payload: dict[str, Any],
    module_lookup: dict[str, str],
) -> list[dict[str, Any]]:
    report = unwrap_payload(
        payload,
        (
            "backtest",
            "report",
            "internal_alpha_backtest",
            "snapshot",
        ),
    )

    rows = []

    for field in (
        "strategy_module_results",
        "module_results",
        "modules",
        "rows",
    ):
        value = report.get(field)

        if isinstance(value, list):
            rows.extend(item for item in value if isinstance(item, dict))

        elif isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, dict):
                    row = dict(item)
                    row.setdefault("module_id", key)
                    rows.append(row)

    output = []

    for row in rows:
        raw_module = row.get("module_id") or row.get("strategy_module") or row.get("name") or ""
        module_id = module_lookup.get(clean_id(raw_module)) or clean_id(raw_module or "UNMAPPED")

        result_return = None

        for key in (
            "top_minus_bottom_excess_return_pct",
            "average_excess_return_pct",
            "excess_return_pct",
        ):
            result_return = safe_float(row.get(key), None)

            if result_return is not None:
                break

        if result_return is None:
            continue

        horizon = row.get("horizon_days") or row.get("horizon") or "backtest"
        date_key = row.get("as_of_date") or row.get("date") or row.get("generated_at") or "aggregate"

        output.append(
            {
                "module_id": clean_id(module_id),
                "period_key": f"BT|{horizon}|{date_part(date_key)}",
                "result_return_pct": result_return,
                "source": "internal_alpha_backtest",
            }
        )

    return output


def pearson_correlation(left_values: list[float], right_values: list[float]) -> float | None:
    if len(left_values) != len(right_values) or len(left_values) < 2:
        return None

    left_mean = sum(left_values) / len(left_values)
    right_mean = sum(right_values) / len(right_values)

    numerator = 0.0
    left_denominator = 0.0
    right_denominator = 0.0

    for left, right in zip(left_values, right_values):
        left_diff = left - left_mean
        right_diff = right - right_mean

        numerator += left_diff * right_diff
        left_denominator += left_diff * left_diff
        right_denominator += right_diff * right_diff

    denominator = math.sqrt(left_denominator * right_denominator)

    if denominator == 0:
        return None

    return numerator / denominator


def build_module_return_series(
    forward_observations: list[dict[str, Any]],
    backtest_points: list[dict[str, Any]],
) -> dict[str, dict[str, float]]:
    grouped: dict[str, dict[str, list[float]]] = {}

    for row in forward_observations:
        value = safe_float(row.get("result_return_pct"), None)

        if value is None:
            continue

        status = str(row.get("result_status", "")).lower()

        if (
            status not in (
                "completed",
                "done",
                "reviewed",
                "calculated",
            )
            and "completed" not in status
        ):
            continue

        module_id = clean_id(row.get("module_id"))
        period_key = (
            f"FW|{row.get('horizon_days', '--')}|"
            f"{row.get('due_date') or row.get('observation_date') or '--'}"
        )

        grouped.setdefault(module_id, {}).setdefault(period_key, []).append(value)

    for row in backtest_points:
        value = safe_float(row.get("result_return_pct"), None)

        if value is None:
            continue

        module_id = clean_id(row.get("module_id"))
        period_key = str(row.get("period_key", "BT|aggregate"))

        grouped.setdefault(module_id, {}).setdefault(period_key, []).append(value)

    series: dict[str, dict[str, float]] = {}

    for module_id, period_map in grouped.items():
        series[module_id] = {}

        for period_key, values in period_map.items():
            if values:
                series[module_id][period_key] = sum(values) / len(values)

    return series


# ============================================================
# 相关性计算
# ============================================================

def empirical_pair_correlation(
    left_id: str,
    right_id: str,
    return_series: dict[str, dict[str, float]],
) -> dict[str, Any]:
    left_series = return_series.get(clean_id(left_id), {})
    right_series = return_series.get(clean_id(right_id), {})

    common_keys = sorted(set(left_series.keys()) & set(right_series.keys()))

    left_values = [left_series[key] for key in common_keys]
    right_values = [right_series[key] for key in common_keys]

    correlation = None

    if len(common_keys) >= MIN_EMPIRICAL_OVERLAP:
        correlation = pearson_correlation(left_values, right_values)

    return {
        "empirical_available": correlation is not None,
        "empirical_correlation": None if correlation is None else round(correlation, 4),
        "overlap_observation_count": len(common_keys),
        "common_period_keys": common_keys[:20],
        "left_sample_count": len(left_series),
        "right_sample_count": len(right_series),
    }


def structural_similarity(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    alpha_overlap = jaccard_similarity(left.get("alpha_ids", []), right.get("alpha_ids", []))
    symbol_overlap = jaccard_similarity(left.get("symbols", []), right.get("symbols", []))
    source_overlap = jaccard_similarity(left.get("sources", []), right.get("sources", []))
    keyword_overlap = jaccard_similarity(left.get("keywords", []), right.get("keywords", []))

    left_type = str(left.get("module_type", "")).lower()
    right_type = str(right.get("module_type", "")).lower()

    left_family = str(left.get("module_family", "")).lower()
    right_family = str(right.get("module_family", "")).lower()

    same_type_score = (
        1.0
        if left_type == right_type and left_type not in ("", "--", "unknown")
        else 0.0
    )

    same_family_score = (
        1.0
        if left_family == right_family and left_family not in ("", "--", "other")
        else 0.0
    )

    both_ready_score = (
        0.25
        if left.get("allowed_for_portfolio") and right.get("allowed_for_portfolio")
        else 0.0
    )

    score = (
        alpha_overlap * 0.26
        + symbol_overlap * 0.22
        + same_type_score * 0.12
        + same_family_score * 0.12
        + keyword_overlap * 0.13
        + source_overlap * 0.08
        + both_ready_score * 0.07
    )

    return {
        "structural_similarity_score": round(score, 4),
        "alpha_overlap": round(alpha_overlap, 4),
        "symbol_overlap": round(symbol_overlap, 4),
        "source_overlap": round(source_overlap, 4),
        "keyword_overlap": round(keyword_overlap, 4),
        "same_module_type": same_type_score == 1.0,
        "same_module_family": same_family_score == 1.0,
        "both_portfolio_ready": bool(
            left.get("allowed_for_portfolio") and right.get("allowed_for_portfolio")
        ),
    }


def classify_pair(empirical: dict[str, Any], structural: dict[str, Any]) -> dict[str, Any]:
    correlation = empirical.get("empirical_correlation")
    structural_score = float(structural.get("structural_similarity_score", 0.0))

    if empirical.get("empirical_available"):
        if correlation is not None and correlation >= HIGH_EMPIRICAL_CORRELATION:
            return {
                "pair_status": "high_positive_correlation",
                "risk_level": "high",
                "portfolio_use": "avoid_same_bucket_or_cap_weight",
                "message": "两组策略历史表现高度同向，进入组合时应限制合计权重。",
            }

        if correlation is not None and correlation >= MODERATE_EMPIRICAL_CORRELATION:
            return {
                "pair_status": "moderate_positive_correlation",
                "risk_level": "medium",
                "portfolio_use": "combine_with_weight_cap",
                "message": "两组策略有一定同向性，可以组合但需要设置权重上限。",
            }

        if correlation is not None and correlation <= -0.25:
            return {
                "pair_status": "potential_diversifier",
                "risk_level": "low",
                "portfolio_use": "diversification_candidate",
                "message": "两组策略经验表现偏负相关，可作为低相关组合候选。",
            }

        return {
            "pair_status": "low_empirical_correlation",
            "risk_level": "low",
            "portfolio_use": "diversification_candidate",
            "message": "两组策略经验相关性较低，可进入组合候选池继续观察。",
        }

    if structural_score >= HIGH_STRUCTURAL_OVERLAP:
        return {
            "pair_status": "high_structural_overlap",
            "risk_level": "medium",
            "portfolio_use": "watch_only_until_forward_history",
            "message": "经验数据不足，但结构相似度较高，暂不应视为低相关组合。",
        }

    if structural_score >= MODERATE_STRUCTURAL_OVERLAP:
        return {
            "pair_status": "moderate_structural_overlap",
            "risk_level": "medium_low",
            "portfolio_use": "small_weight_watch",
            "message": "经验数据不足，结构相似度中等，可小权重观察。",
        }

    return {
        "pair_status": "needs_more_forward_history",
        "risk_level": "unknown_low_structural",
        "portfolio_use": "watchlist_only",
        "message": "经验数据不足，结构重叠较低；需要 forward test 后才能确认真实相关性。",
    }


def pair_sort_key(pair: dict[str, Any]) -> tuple[int, float]:
    priority = {
        "potential_diversifier": 0,
        "low_empirical_correlation": 1,
        "moderate_positive_correlation": 2,
        "moderate_structural_overlap": 3,
        "needs_more_forward_history": 4,
        "high_structural_overlap": 5,
        "high_positive_correlation": 6,
    }.get(pair.get("pair_status", ""), 7)

    empirical = pair.get("empirical_correlation")

    if empirical is None:
        score = pair.get("structural_similarity_score", 0)
    else:
        score = abs(empirical)

    return priority, float(score)


def build_pair_correlations(
    modules: list[dict[str, Any]],
    return_series: dict[str, dict[str, float]],
) -> list[dict[str, Any]]:
    pairs = []

    for left, right in itertools.combinations(modules, 2):
        left_id = clean_id(left.get("module_id"))
        right_id = clean_id(right.get("module_id"))

        empirical = empirical_pair_correlation(left_id, right_id, return_series)
        structural = structural_similarity(left, right)
        classification = classify_pair(empirical, structural)

        pairs.append(
            {
                "left_module_id": left_id,
                "left_module_name": left.get("name", left_id),
                "left_module_family": left.get("module_family", "other"),
                "right_module_id": right_id,
                "right_module_name": right.get("name", right_id),
                "right_module_family": right.get("module_family", "other"),
                **empirical,
                **structural,
                **classification,
            }
        )

    return sorted(pairs, key=pair_sort_key)


# ============================================================
# 组合可用模块与权重约束
# ============================================================

def module_quality_score(module: dict[str, Any], pairs: list[dict[str, Any]]) -> float:
    explicit_quality = safe_float(module.get("quality_score"), None)

    if explicit_quality is not None:
        base = explicit_quality
    elif module.get("allowed_for_portfolio"):
        base = 72.0
    elif module.get("needs_forward_test"):
        base = 55.0
    elif module.get("needs_backtest"):
        base = 50.0
    else:
        base = 60.0

    module_id = clean_id(module.get("module_id"))
    penalty = 0.0

    for pair in pairs:
        involved = module_id in (
            clean_id(pair.get("left_module_id")),
            clean_id(pair.get("right_module_id")),
        )

        if not involved:
            continue

        status = pair.get("pair_status")

        if status == "high_positive_correlation":
            penalty += 8.0
        elif status == "high_structural_overlap":
            penalty += 5.0
        elif status == "moderate_positive_correlation":
            penalty += 3.0

    return round(max(0.0, min(100.0, base - penalty)), 2)


def module_weight_cap_pct(module: dict[str, Any], pairs: list[dict[str, Any]]) -> float:
    raw_cap = safe_float(module.get("max_weight_hint"), None)

    if raw_cap is None:
        raw_cap = DEFAULT_MODULE_WEIGHT_CAP_PCT

    module_id = clean_id(module.get("module_id"))
    cap = raw_cap

    for pair in pairs:
        involved = module_id in (
            clean_id(pair.get("left_module_id")),
            clean_id(pair.get("right_module_id")),
        )

        if not involved:
            continue

        status = pair.get("pair_status")

        if status == "high_positive_correlation":
            cap = min(cap, HIGH_CORRELATION_WEIGHT_CAP_PCT)

        elif status == "high_structural_overlap":
            cap = min(cap, STRUCTURAL_OVERLAP_WEIGHT_CAP_PCT)

        elif status in ("potential_diversifier", "low_empirical_correlation"):
            cap = min(max(cap, DEFAULT_MODULE_WEIGHT_CAP_PCT), DIVERSIFIER_WEIGHT_CAP_PCT)

    return round(cap, 2)


def module_correlation_notes(module: dict[str, Any], pairs: list[dict[str, Any]]) -> list[str]:
    module_id = clean_id(module.get("module_id"))
    notes = []

    related_pairs = [
        pair
        for pair in pairs
        if module_id in (
            clean_id(pair.get("left_module_id")),
            clean_id(pair.get("right_module_id")),
        )
    ]

    high_pairs = [
        pair
        for pair in related_pairs
        if pair.get("pair_status") in (
            "high_positive_correlation",
            "high_structural_overlap",
        )
    ]

    diversifier_pairs = [
        pair
        for pair in related_pairs
        if pair.get("portfolio_use") == "diversification_candidate"
    ]

    if high_pairs:
        names = []

        for pair in high_pairs[:3]:
            other = pair.get("right_module_name")

            if clean_id(pair.get("right_module_id")) == module_id:
                other = pair.get("left_module_name")

            names.append(str(other))

        notes.append("与 " + "、".join(names) + " 重叠较高，组合中应限制合计权重。")

    if diversifier_pairs:
        names = []

        for pair in diversifier_pairs[:3]:
            other = pair.get("right_module_name")

            if clean_id(pair.get("right_module_id")) == module_id:
                other = pair.get("left_module_name")

            names.append(str(other))

        notes.append("与 " + "、".join(names) + " 相关性较低，可作为分散候选。")

    if not notes:
        notes.append("暂无可靠经验相关性，需要继续 forward test。")

    return notes


def build_portfolio_ready_modules(
    modules: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []

    for module in modules:
        if not module.get("enabled"):
            continue

        score = module_quality_score(module, pairs)
        weight_cap = module_weight_cap_pct(module, pairs)
        allowed = bool(module.get("allowed_for_portfolio"))

        if not allowed and score < 60:
            continue

        rows.append(
            {
                "module_id": module.get("module_id"),
                "name": module.get("name"),
                "module_family": module.get("module_family"),
                "module_type": module.get("module_type"),
                "allowed_for_portfolio": allowed,
                "quality_score": score,
                "suggested_weight_cap_pct": weight_cap,
                "default_weight_hint": module.get("default_weight_hint"),
                "needs_backtest": module.get("needs_backtest"),
                "needs_forward_test": module.get("needs_forward_test"),
                "correlation_notes": module_correlation_notes(module, pairs),
            }
        )

    rows.sort(
        key=lambda item: (
            item.get("allowed_for_portfolio") is not True,
            -float(item.get("quality_score") or 0),
            str(item.get("module_family") or ""),
        )
    )

    return rows[:MAX_PORTFOLIO_READY_MODULES]


def build_pair_weight_caps(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []

    for pair in pairs:
        status = pair.get("pair_status")

        if status == "high_positive_correlation":
            cap = HIGH_CORRELATION_WEIGHT_CAP_PCT

        elif status == "high_structural_overlap":
            cap = STRUCTURAL_OVERLAP_WEIGHT_CAP_PCT

        elif status == "moderate_positive_correlation":
            cap = DEFAULT_MODULE_WEIGHT_CAP_PCT

        else:
            continue

        rows.append(
            {
                "left_module_id": pair.get("left_module_id"),
                "left_module_name": pair.get("left_module_name"),
                "right_module_id": pair.get("right_module_id"),
                "right_module_name": pair.get("right_module_name"),
                "pair_status": status,
                "risk_level": pair.get("risk_level"),
                "combined_weight_cap_pct": cap,
                "reason": pair.get("message"),
            }
        )

    return rows[:20]


def build_module_family_summary(modules: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}

    for module in modules:
        family = str(module.get("module_family") or "other")
        summary[family] = summary.get(family, 0) + 1

    return summary


def build_portfolio_recommendations(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    recommendations = []

    for pair in [
        item
        for item in pairs
        if item.get("portfolio_use") in (
            "diversification_candidate",
            "small_weight_watch",
        )
    ][:8]:
        recommendations.append(
            {
                "type": "candidate_pair",
                "pair": f"{pair.get('left_module_name')} × {pair.get('right_module_name')}",
                "portfolio_use": pair.get("portfolio_use"),
                "risk_level": pair.get("risk_level"),
                "reason": pair.get("message"),
                "empirical_correlation": pair.get("empirical_correlation"),
                "structural_similarity_score": pair.get("structural_similarity_score"),
            }
        )

    for pair in [
        item
        for item in pairs
        if item.get("pair_status") in (
            "high_positive_correlation",
            "high_structural_overlap",
        )
    ][:8]:
        recommendations.append(
            {
                "type": "weight_cap_warning",
                "pair": f"{pair.get('left_module_name')} × {pair.get('right_module_name')}",
                "portfolio_use": pair.get("portfolio_use"),
                "risk_level": pair.get("risk_level"),
                "reason": pair.get("message"),
                "empirical_correlation": pair.get("empirical_correlation"),
                "structural_similarity_score": pair.get("structural_similarity_score"),
            }
        )

    if not recommendations:
        recommendations.append(
            {
                "type": "data_gap",
                "pair": "--",
                "portfolio_use": "wait_for_forward_test",
                "risk_level": "unknown",
                "reason": "当前策略模块数量或 forward test 结果不足，暂不能形成可靠的低相关组合建议。",
            }
        )

    return recommendations


# ============================================================
# 主快照
# ============================================================

def build_module_correlation_snapshot(write_file: bool = True) -> dict[str, Any]:
    generated_at = utc_now_iso()

    registry_payload, registry_source = load_strategy_registry()
    forward_payload, forward_source = load_forward_tracker()
    backtest_payload, backtest_source = load_backtest()
    portfolio_payload, portfolio_source = load_portfolio_allocation()

    raw_modules = extract_strategy_module_rows(registry_payload)
    modules = [
        normalize_strategy_module(raw, index)
        for index, raw in enumerate(raw_modules)
    ]

    module_lookup = build_module_lookup(modules)

    forward_observations = extract_forward_observations(
        forward_payload,
        module_lookup,
    )

    backtest_points = extract_backtest_module_points(
        backtest_payload,
        module_lookup,
    )

    return_series = build_module_return_series(
        forward_observations,
        backtest_points,
    )

    pair_correlations = build_pair_correlations(
        modules,
        return_series,
    )

    empirical_pair_count = sum(
        1
        for pair in pair_correlations
        if pair.get("empirical_available")
    )

    high_correlation_pair_count = sum(
        1
        for pair in pair_correlations
        if pair.get("pair_status") in (
            "high_positive_correlation",
            "high_structural_overlap",
        )
    )

    diversification_pair_count = sum(
        1
        for pair in pair_correlations
        if pair.get("portfolio_use") == "diversification_candidate"
    )

    completed_forward_count = sum(
        1
        for row in forward_observations
        if row.get("result_return_pct") is not None
    )

    eligible_module_count = sum(
        1
        for module in modules
        if module.get("enabled") and module.get("allowed_for_portfolio")
    )

    portfolio_ready_modules = build_portfolio_ready_modules(
        modules,
        pair_correlations,
    )

    pair_weight_caps = build_pair_weight_caps(
        pair_correlations,
    )

    module_family_summary = build_module_family_summary(
        modules,
    )

    warnings = []

    if not registry_source.get("strategy_registry_file_exists"):
        warnings.append("尚未找到 strategy_module_registry_latest.json，无法评估策略模块。")

    if len(modules) < 2:
        warnings.append("策略模块数量少于 2，暂不能计算模块两两相关性。")

    if empirical_pair_count == 0:
        warnings.append(
            "当前没有足够重叠的 forward/backtest 收益序列，经验相关性暂不可用；页面中的相关性主要是结构重叠提示。"
        )

    if completed_forward_count < MIN_EMPIRICAL_OVERLAP:
        warnings.append(
            f"已完成 forward observation 数少于 {MIN_EMPIRICAL_OVERLAP}，需要继续积累纸面观察结果。"
        )

    if portfolio_source.get("portfolio_allocation_file_exists"):
        portfolio_message = "已读取 portfolio_allocation_latest.json，可把相关性约束作为组合模块参考。"
    else:
        portfolio_message = "尚未读取到 portfolio_allocation_latest.json，当前只输出模块相关性本身。"

    payload = {
        "ok": True,
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": generated_at,
        "message": "策略模块相关性快照已生成。经验相关性只在 forward/backtest 结果充足时启用，数据不足时不伪造相关性。",
        "data_sources": {
            **registry_source,
            **forward_source,
            **backtest_source,
            **portfolio_source,
        },
        "summary": {
            "module_count": len(modules),
            "eligible_module_count": eligible_module_count,
            "portfolio_ready_module_count": len(portfolio_ready_modules),
            "pair_count": len(pair_correlations),
            "empirical_pair_count": empirical_pair_count,
            "structural_only_pair_count": len(pair_correlations) - empirical_pair_count,
            "high_correlation_pair_count": high_correlation_pair_count,
            "diversification_pair_count": diversification_pair_count,
            "pair_weight_cap_count": len(pair_weight_caps),
            "forward_observation_count": len(forward_observations),
            "completed_forward_observation_count": completed_forward_count,
            "backtest_module_point_count": len(backtest_points),
            "module_with_return_series_count": len(return_series),
            "minimum_empirical_overlap": MIN_EMPIRICAL_OVERLAP,
            "module_family_counts": module_family_summary,
            "portfolio_allocation_status": portfolio_message,
            "status": "empirical_ready" if empirical_pair_count > 0 else "needs_more_forward_history",
        },
        "modules": modules,
        "pair_correlations": pair_correlations,
        "portfolio_ready_modules": portfolio_ready_modules,
        "pair_weight_caps": pair_weight_caps,
        "recommendations": build_portfolio_recommendations(pair_correlations),
        "warnings": warnings,
        "notes": [
            "本模块只用于研究模拟，不执行真实交易。",
            "empirical_correlation 只有在共同样本达到 minimum_empirical_overlap 后才会启用。",
            "portfolio_ready_modules 是给 portfolio_allocator.py 的低相关候选参考，不是最终仓位。",
            "pair_weight_caps 用于提醒组合模块限制高度重叠策略的合计权重。",
        ],
    }

    if write_file:
        ensure_output_dirs()
        write_json_atomic(LATEST_MODULE_CORRELATION_FILE, payload)
        append_jsonl(HISTORY_DIR / f"{today_text()}.jsonl", payload)

    return payload


# ============================================================
# API 辅助函数
# ============================================================

def get_module_correlation_latest(auto_build: bool = True) -> dict[str, Any]:
    if LATEST_MODULE_CORRELATION_FILE.exists():
        payload = read_json_file(LATEST_MODULE_CORRELATION_FILE)

        if payload:
            return payload

    if auto_build:
        return build_module_correlation_snapshot(write_file=True)

    return {
        "ok": False,
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "message": "尚未生成策略模块相关性快照",
        "summary": {},
        "modules": [],
        "pair_correlations": [],
        "portfolio_ready_modules": [],
        "pair_weight_caps": [],
        "recommendations": [],
        "warnings": [],
    }


def get_module_correlation_pairs(limit: int = 80) -> dict[str, Any]:
    clean_limit = max(1, min(int(limit), MAX_PAIR_OUTPUT))
    payload = get_module_correlation_latest(auto_build=True)
    pairs = as_list(payload.get("pair_correlations"))

    return {
        "ok": bool(payload.get("ok")),
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": payload.get("generated_at", "--"),
        "message": "策略模块两两相关性读取成功",
        "summary": payload.get("summary", {}),
        "pair_count": len(pairs),
        "rows": pairs[:clean_limit],
    }


def get_portfolio_ready_modules(limit: int = 80) -> dict[str, Any]:
    clean_limit = max(1, min(int(limit), MAX_PAIR_OUTPUT))
    payload = get_module_correlation_latest(auto_build=True)
    rows = as_list(payload.get("portfolio_ready_modules"))

    return {
        "ok": bool(payload.get("ok")),
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": payload.get("generated_at", "--"),
        "message": "组合可用策略模块读取成功",
        "summary": payload.get("summary", {}),
        "row_count": len(rows),
        "rows": rows[:clean_limit],
    }


def get_pair_weight_caps(limit: int = 80) -> dict[str, Any]:
    clean_limit = max(1, min(int(limit), MAX_PAIR_OUTPUT))
    payload = get_module_correlation_latest(auto_build=True)
    rows = as_list(payload.get("pair_weight_caps"))

    return {
        "ok": bool(payload.get("ok")),
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": payload.get("generated_at", "--"),
        "message": "策略模块组合权重约束读取成功",
        "summary": payload.get("summary", {}),
        "row_count": len(rows),
        "rows": rows[:clean_limit],
    }


def get_module_correlation_status() -> dict[str, Any]:
    latest_exists = LATEST_MODULE_CORRELATION_FILE.exists()
    payload = read_json_file(LATEST_MODULE_CORRELATION_FILE) if latest_exists else {}
    summary = payload.get("summary", {}) if isinstance(payload, dict) else {}

    return {
        "module": MODULE_NAME,
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "latest_file_exists": latest_exists,
        "latest_file_path": str(LATEST_MODULE_CORRELATION_FILE),
        "latest_generated_at": payload.get("generated_at", "--") if isinstance(payload, dict) else "--",
        "latest_ok": bool(payload.get("ok", False)) if isinstance(payload, dict) else False,
        "latest_message": (
            payload.get("message", "尚未生成策略模块相关性快照")
            if isinstance(payload, dict)
            else "尚未生成策略模块相关性快照"
        ),
        "summary": summary,
        "module_count": summary.get("module_count", 0),
        "pair_count": summary.get("pair_count", 0),
        "empirical_pair_count": summary.get("empirical_pair_count", 0),
        "portfolio_ready_module_count": summary.get("portfolio_ready_module_count", 0),
        "status": summary.get("status", "not_generated"),
    }


# ============================================================
# 终端输出
# ============================================================

def print_module_correlation_report(snapshot: dict[str, Any]) -> None:
    print(
        json.dumps(
            {
                "ok": snapshot.get("ok"),
                "module": snapshot.get("module"),
                "version": snapshot.get("module_version"),
                "message": snapshot.get("message"),
                "generated_at": snapshot.get("generated_at"),
                "summary": snapshot.get("summary"),
                "warnings": snapshot.get("warnings"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    snapshot = build_module_correlation_snapshot(write_file=True)
    print_module_correlation_report(snapshot)