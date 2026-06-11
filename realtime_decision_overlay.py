"""
曜衡投研台：盘中实时决策叠加层
只用于研究模拟，不执行真实交易。

输入：
- data/decisions/daily_decision_latest.json
- market_signal.py 暴露的实时信号快照
- data/signal_history/latest_snapshot.json（独立运行时回退）

输出：
- data/realtime_decisions/latest.json
- data/realtime_decisions/history/YYYY-MM-DD.jsonl
- data/realtime_decisions/status.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import threading
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DAILY_PATH = DATA_DIR / "decisions" / "daily_decision_latest.json"
SIGNAL_SNAPSHOT_PATH = DATA_DIR / "signal_history" / "latest_snapshot.json"
REALTIME_DIR = DATA_DIR / "realtime_decisions"
LATEST_PATH = REALTIME_DIR / "latest.json"
STATUS_PATH = REALTIME_DIR / "status.json"
HISTORY_DIR = REALTIME_DIR / "history"
MODULE_VERSION = "1.2.0"
DEFAULT_REFRESH_SECONDS = 15


@dataclass(frozen=True)
class OverlayConfig:
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS
    persist_history: bool = True
    stale_after_seconds: int = 180
    intraday_score_weight: float = 0.30
    minimum_confidence: float = 0.35
    max_position_adjustment_pct: float = 0.35


_state_lock = threading.RLock()
_worker_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_runtime_state: Dict[str, Any] = {
    "running": False,
    "started_at": None,
    "last_run_at": None,
    "last_success_at": None,
    "last_error": None,
    "last_duration_ms": None,
    "run_count": 0,
    "success_count": 0,
    "failure_count": 0,
    "latest_symbol_count": 0,
    "module_version": MODULE_VERSION,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: Optional[datetime] = None) -> str:
    return (value or utc_now()).astimezone(timezone.utc).isoformat()


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def first_present(
    payload: Dict[str, Any],
    keys: Sequence[str],
    default: Any = None,
) -> Any:
    for key in keys:
        if payload.get(key) is not None:
            return payload[key]
    return default


def parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def age_seconds(value: Any) -> Optional[float]:
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    return max(0.0, (utc_now() - parsed).total_seconds())


def ensure_dirs() -> None:
    REALTIME_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except (OSError, json.JSONDecodeError):
        return deepcopy(default)


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f"{path.suffix}.tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    temporary_path.replace(path)


def append_jsonl(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(payload, ensure_ascii=False) + "\n")


def write_status() -> None:
    with _state_lock:
        payload = deepcopy(_runtime_state)
    payload["updated_at"] = utc_iso()
    try:
        atomic_write_json(STATUS_PATH, payload)
    except OSError:
        pass


def call_first_available(
    module: Any,
    names: Sequence[str],
) -> Tuple[Any, Optional[str], Optional[str]]:
    for name in names:
        function = getattr(module, name, None)
        if not callable(function):
            continue
        try:
            return function(), name, None
        except TypeError:
            continue
        except Exception as exc:
            return None, name, f"{type(exc).__name__}: {exc}"
    return None, None, None


def load_daily_decision() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    metadata = {
        "source": str(DAILY_PATH.relative_to(BASE_DIR)),
        "error": None,
    }
    payload = load_json(DAILY_PATH, {})
    if isinstance(payload, dict) and payload:
        return payload, metadata
    metadata["error"] = "daily decision file not found or empty"
    return {}, metadata


def normalize_signal_collection(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        raw_items: List[Any] = []
        for key in (
            "signals",
            "rows",
            "items",
            "data",
            "snapshot",
            "results",
        ):
            if isinstance(payload.get(key), list):
                raw_items = payload[key]
                break
        if not raw_items:
            for symbol, item in payload.items():
                if isinstance(item, dict):
                    normalized = dict(item)
                    normalized.setdefault("symbol", symbol)
                    raw_items.append(normalized)
    else:
        raw_items = []

    items: List[Dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        symbol = normalize_symbol(
            item.get("symbol") or item.get("ticker") or item.get("code")
        )
        if symbol:
            normalized = dict(item)
            normalized["symbol"] = symbol
            items.append(normalized)
    return items


def load_signal_store_snapshot() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    metadata = {
        "source": None,
        "function": None,
        "error": None,
    }

    try:
        module = importlib.import_module("signal_store")
        payload, function_name, error = call_first_available(
            module,
            (
                "get_latest_snapshot",
                "load_latest_snapshot",
                "read_latest_snapshot",
            ),
        )
        items = normalize_signal_collection(payload)
        if items:
            metadata.update(
                {
                    "source": "signal_store.py",
                    "function": function_name,
                    "error": error,
                }
            )
            return items, metadata
        if error:
            metadata["error"] = error
    except Exception as exc:
        metadata["error"] = f"{type(exc).__name__}: {exc}"

    payload = load_json(SIGNAL_SNAPSHOT_PATH, {})
    items = normalize_signal_collection(payload)
    if items:
        metadata.update(
            {
                "source": str(SIGNAL_SNAPSHOT_PATH.relative_to(BASE_DIR)),
                "function": None,
                "error": None,
            }
        )
        return items, metadata

    metadata["source"] = str(SIGNAL_SNAPSHOT_PATH.relative_to(BASE_DIR))
    if metadata["error"] is None:
        metadata["error"] = "persisted signal snapshot not found or empty"
    return [], metadata


def load_market_signals() -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    metadata = {
        "source": "market_signal.py",
        "function": None,
        "mode": "memory",
        "error": None,
        "fallback": None,
    }

    try:
        module = importlib.import_module("market_signal")
        payload, function_name, error = call_first_available(
            module,
            (
                "get_signal_snapshot",
                "get_market_signal_snapshot",
                "get_latest_signals",
                "get_signals",
            ),
        )
        metadata["function"] = function_name
        metadata["error"] = error
        items = normalize_signal_collection(payload)
        if items:
            return items, metadata
    except Exception as exc:
        metadata["error"] = f"{type(exc).__name__}: {exc}"

    fallback_items, fallback_metadata = load_signal_store_snapshot()
    metadata["mode"] = "persisted_snapshot_fallback"
    metadata["fallback"] = fallback_metadata
    if fallback_items:
        return fallback_items, metadata

    if metadata["error"] is None:
        metadata["error"] = "memory signal snapshot empty and persisted fallback unavailable"
    return [], metadata


def extract_decision_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    for key in (
        "stock_rows",
        "recommendations",
        "decisions",
        "stocks",
        "stock_scores",
        "ranked_stocks",
        "portfolio_suggestions",
        "positions",
        "items",
    ):
        candidate = payload.get(key)
        if isinstance(candidate, list):
            return [item for item in candidate if isinstance(item, dict)]
        if isinstance(candidate, dict):
            items: List[Dict[str, Any]] = []
            for symbol, item in candidate.items():
                if isinstance(item, dict):
                    normalized = dict(item)
                    normalized.setdefault("symbol", symbol)
                    items.append(normalized)
            if items:
                return items

    for key in ("decision", "report", "result", "data"):
        nested = payload.get(key)
        if isinstance(nested, dict):
            items = extract_decision_items(nested)
            if items:
                return items
    return []


def index_by_symbol(items: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for item in items:
        symbol = normalize_symbol(
            item.get("symbol") or item.get("ticker") or item.get("code")
        )
        if symbol:
            indexed[symbol] = dict(item)
    return indexed


def normalize_action(value: Any) -> str:
    text = str(value or "").strip().lower()
    mapping = {
        "buy": "关注买入",
        "strong_buy": "重点关注",
        "add": "适度加仓观察",
        "hold": "继续观察",
        "watch": "继续观察",
        "reduce": "降低关注",
        "sell": "规避",
        "avoid": "规避",
    }
    return mapping.get(text, str(value or "继续观察"))


def infer_confidence(signal: Dict[str, Any]) -> float:
    value = safe_float(
        first_present(
            signal,
            ("confidence", "signal_confidence", "reliability", "quality"),
            first_present(
                signal,
                ("score", "signal_score", "observation_score", "watch_score"),
            ),
        )
    )
    if value > 1.0:
        value /= 100.0
    return clamp(value, 0.0, 1.0)


def infer_stale(
    signal: Dict[str, Any],
    config: OverlayConfig,
) -> Tuple[bool, Optional[float]]:
    current_age = age_seconds(
        first_present(signal, ("updated_at", "timestamp", "time"))
    )
    if isinstance(signal.get("stale"), bool):
        return bool(signal["stale"]), current_age
    if current_age is None:
        return False, None
    return current_age > config.stale_after_seconds, current_age


def calculate_adjustment(
    signal: Dict[str, Any],
    config: OverlayConfig,
) -> Dict[str, Any]:
    confidence = infer_confidence(signal)
    stale, current_age = infer_stale(signal, config)
    change_pct = safe_float(
        first_present(signal, ("change_pct", "pct_change", "return_pct"))
    )
    momentum = safe_float(
        first_present(
            signal,
            (
                "short_momentum_pct",
                "momentum_pct",
                "momentum",
                "short_term_momentum",
            ),
        )
    )
    volume_ratio = safe_float(
        first_present(
            signal,
            ("volume_ratio", "relative_volume", "relative_volume_ratio"),
            1.0,
        ),
        1.0,
    )
    risk_text = str(
        first_present(signal, ("risk_label", "risk", "risk_level"), "")
    ).lower()

    score = 0.0
    reasons: List[str] = []

    if stale:
        confidence = min(confidence, 0.20)
        reasons.append("实时行情已过期，不提高模拟仓位")

    if change_pct >= 2.0:
        score += 0.18
        reasons.append("日内价格表现偏强")
    elif change_pct <= -2.0:
        score -= 0.22
        reasons.append("日内价格回落明显")

    if momentum >= 0.8:
        score += 0.16
        reasons.append("短周期动量增强")
    elif momentum <= -0.8:
        score -= 0.18
        reasons.append("短周期动量转弱")

    if volume_ratio >= 1.5:
        score += 0.12 if momentum >= 0 else -0.12
        reasons.append("量价同步增强" if momentum >= 0 else "放量走弱")
    elif 0 < volume_ratio < 0.65:
        score -= 0.05
        reasons.append("量能不足")

    if any(keyword in risk_text for keyword in ("high", "高", "危险")):
        score -= 0.20
        reasons.append("实时风险标签偏高")

    if confidence < config.minimum_confidence:
        score *= 0.45
        reasons.append("实时信号置信度有限")

    adjustment = clamp(
        score * confidence,
        -config.max_position_adjustment_pct,
        config.max_position_adjustment_pct,
    )

    return {
        "position_adjustment_pct": round(adjustment, 4),
        "intraday_score": round(score, 4),
        "realtime_confidence": round(confidence, 4),
        "stale": stale,
        "data_age_seconds": None if current_age is None else round(current_age, 2),
        "reasons": reasons,
    }


def derive_action(base_action: str, adjustment: float, stale: bool) -> str:
    base = normalize_action(base_action)
    if stale:
        return f"{base}｜等待实时行情刷新"
    if adjustment >= 0.12:
        return f"{base}｜盘中增强"
    if adjustment <= -0.12:
        return f"{base}｜盘中降级"
    return f"{base}｜维持日级判断"


def build_symbol_overlay(
    symbol: str,
    daily_item: Dict[str, Any],
    signal: Dict[str, Any],
    config: OverlayConfig,
) -> Dict[str, Any]:
    daily_score = safe_float(
        first_present(
            daily_item,
            ("score", "total_score", "final_score", "stock_score", "composite_score"),
        )
    )
    realtime_score = safe_float(
        first_present(
            signal,
            ("score", "signal_score", "observation_score", "watch_score"),
        )
    )
    base_weight = safe_float(
        first_present(
            daily_item,
            (
                "suggested_simulated_weight_pct",
                "suggested_weight",
                "position_weight",
                "weight",
                "target_weight",
                "allocation",
            ),
        )
    )

    if daily_score <= 1.0:
        daily_score *= 100.0
    if realtime_score <= 1.0:
        realtime_score *= 100.0
    if base_weight > 1.0:
        base_weight /= 100.0

    adjustment = calculate_adjustment(signal, config)
    adjustment_pct = safe_float(adjustment["position_adjustment_pct"])
    adjusted_weight = clamp(base_weight * (1.0 + adjustment_pct), 0.0, 1.0)
    blended_score = (
        daily_score * (1.0 - config.intraday_score_weight)
        + realtime_score * config.intraday_score_weight
    )
    daily_action = str(
        first_present(
            daily_item,
            ("action", "recommendation", "decision", "signal"),
            "继续观察",
        )
    )

    return {
        "symbol": symbol,
        "sector": first_present(daily_item, ("sector", "industry", "group")),
        "daily_action": normalize_action(daily_action),
        "realtime_action": derive_action(
            daily_action,
            adjustment_pct,
            bool(adjustment["stale"]),
        ),
        "daily_score": round(daily_score, 2),
        "realtime_signal_score": round(realtime_score, 2),
        "blended_score": round(blended_score, 2),
        "base_simulated_weight": round(base_weight, 4),
        "adjusted_simulated_weight": round(adjusted_weight, 4),
        "position_adjustment_pct": adjustment_pct,
        "intraday_score": adjustment["intraday_score"],
        "realtime_confidence": adjustment["realtime_confidence"],
        "stale": adjustment["stale"],
        "data_age_seconds": adjustment["data_age_seconds"],
        "price": safe_float(first_present(signal, ("price", "close", "latest_price"))),
        "change_pct": safe_float(
            first_present(signal, ("change_pct", "pct_change", "return_pct"))
        ),
        "short_momentum_pct": safe_float(
            first_present(
                signal,
                (
                    "short_momentum_pct",
                    "momentum_pct",
                    "momentum",
                    "short_term_momentum",
                ),
            )
        ),
        "volume_ratio": safe_float(
            first_present(
                signal,
                ("volume_ratio", "relative_volume", "relative_volume_ratio"),
                1.0,
            ),
            1.0,
        ),
        "risk_label": first_present(signal, ("risk_label", "risk", "risk_level")),
        "signal_label": first_present(
            signal,
            ("signal_label", "signal", "label", "direction"),
        ),
        "overlay_reasons": adjustment["reasons"],
        "daily_source": daily_item,
        "realtime_source": signal,
    }


def summarize(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    enhanced_count = sum(
        safe_float(item.get("position_adjustment_pct")) >= 0.12 for item in items
    )
    downgraded_count = sum(
        safe_float(item.get("position_adjustment_pct")) <= -0.12 for item in items
    )
    stale_count = sum(item.get("stale") is True for item in items)
    adjusted_total = sum(
        safe_float(item.get("adjusted_simulated_weight")) for item in items
    )
    top_items = sorted(
        items,
        key=lambda item: safe_float(item.get("blended_score")),
        reverse=True,
    )[:10]

    return {
        "symbol_count": len(items),
        "enhanced_count": enhanced_count,
        "downgraded_count": downgraded_count,
        "stale_count": stale_count,
        "adjusted_simulated_weight_total": round(adjusted_total, 4),
        "top_symbols": [
            {
                "symbol": item.get("symbol"),
                "blended_score": item.get("blended_score"),
                "realtime_action": item.get("realtime_action"),
                "adjusted_simulated_weight": item.get("adjusted_simulated_weight"),
            }
            for item in top_items
        ],
    }


def build_realtime_overlay(
    config: Optional[OverlayConfig] = None,
) -> Dict[str, Any]:
    active_config = config or OverlayConfig()
    daily_payload, daily_metadata = load_daily_decision()
    signal_items, signal_metadata = load_market_signals()

    daily_index = index_by_symbol(extract_decision_items(daily_payload))
    signal_index = index_by_symbol(signal_items)

    items: List[Dict[str, Any]] = []
    for symbol in sorted(set(daily_index) | set(signal_index)):
        daily_item = daily_index.get(
            symbol,
            {
                "symbol": symbol,
                "action": "继续观察",
                "score": 0.0,
                "suggested_weight": 0.0,
                "note": "仅存在实时信号，尚未进入日级决策单",
            },
        )
        items.append(
            build_symbol_overlay(
                symbol,
                daily_item,
                signal_index.get(symbol, {}),
                active_config,
            )
        )

    items.sort(
        key=lambda item: safe_float(item.get("blended_score")),
        reverse=True,
    )

    return {
        "ok": True,
        "module": "realtime_decision_overlay",
        "module_version": MODULE_VERSION,
        "research_mode": "simulation_only",
        "generated_at": utc_iso(),
        "config": asdict(active_config),
        "sources": {
            "daily_decision": daily_metadata,
            "market_signal": signal_metadata,
        },
        "summary": summarize(items),
        "items": items,
    }


def persist_overlay(payload: Dict[str, Any], persist_history: bool = True) -> None:
    ensure_dirs()
    atomic_write_json(LATEST_PATH, payload)
    if persist_history:
        append_jsonl(
            HISTORY_DIR / f"{utc_now().date().isoformat()}.jsonl",
            payload,
        )


def run_once(config: Optional[OverlayConfig] = None) -> Dict[str, Any]:
    active_config = config or OverlayConfig()
    started = time.perf_counter()

    with _state_lock:
        _runtime_state["last_run_at"] = utc_iso()
        _runtime_state["run_count"] += 1
        _runtime_state["last_error"] = None

    try:
        payload = build_realtime_overlay(active_config)
        persist_overlay(payload, active_config.persist_history)

        with _state_lock:
            _runtime_state["last_success_at"] = utc_iso()
            _runtime_state["success_count"] += 1
            _runtime_state["latest_symbol_count"] = safe_int(
                payload["summary"]["symbol_count"]
            )

        return payload

    except Exception as exc:
        with _state_lock:
            _runtime_state["failure_count"] += 1
            _runtime_state["last_error"] = f"{type(exc).__name__}: {exc}"
        raise

    finally:
        duration_ms = (time.perf_counter() - started) * 1000.0
        with _state_lock:
            _runtime_state["last_duration_ms"] = round(duration_ms, 2)
        write_status()


def get_latest_overlay() -> Dict[str, Any]:
    payload = load_json(LATEST_PATH, {})
    return payload if isinstance(payload, dict) else {}


def get_realtime_overlay_status() -> Dict[str, Any]:
    with _state_lock:
        payload = deepcopy(_runtime_state)

    payload.update(
        {
            "latest_overlay_exists": LATEST_PATH.exists(),
            "latest_overlay_path": str(LATEST_PATH.relative_to(BASE_DIR)),
            "history_dir": str(HISTORY_DIR.relative_to(BASE_DIR)),
            "updated_at": utc_iso(),
        }
    )
    return payload


def _worker_loop(config: OverlayConfig) -> None:
    while not _stop_event.is_set():
        try:
            run_once(config)
        except Exception:
            pass
        _stop_event.wait(max(1, config.refresh_seconds))

    with _state_lock:
        _runtime_state["running"] = False
    write_status()


def start_realtime_overlay_worker(
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS,
    persist_history: bool = True,
) -> Dict[str, Any]:
    global _worker_thread

    with _state_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return get_realtime_overlay_status()

        config = OverlayConfig(
            refresh_seconds=max(
                1,
                safe_int(refresh_seconds, DEFAULT_REFRESH_SECONDS),
            ),
            persist_history=bool(persist_history),
        )

        _stop_event.clear()
        _runtime_state["running"] = True
        _runtime_state["started_at"] = utc_iso()
        _runtime_state["last_error"] = None

        _worker_thread = threading.Thread(
            target=_worker_loop,
            args=(config,),
            name="yaoheng-realtime-decision-overlay",
            daemon=True,
        )
        _worker_thread.start()

    write_status()
    return get_realtime_overlay_status()


def stop_realtime_overlay_worker() -> Dict[str, Any]:
    _stop_event.set()

    if _worker_thread is not None and _worker_thread.is_alive():
        _worker_thread.join(timeout=3.0)

    with _state_lock:
        _runtime_state["running"] = False

    write_status()
    return get_realtime_overlay_status()


def print_summary(payload: Dict[str, Any]) -> None:
    summary = payload.get("summary", {})
    signal_source = payload.get("sources", {}).get("market_signal", {})

    print("曜衡盘中实时决策叠加层运行完成")
    print(f"生成时间: {payload.get('generated_at')}")
    print(f"覆盖股票数: {summary.get('symbol_count', 0)}")
    print(f"盘中增强: {summary.get('enhanced_count', 0)}")
    print(f"盘中降级: {summary.get('downgraded_count', 0)}")
    print(f"过期行情: {summary.get('stale_count', 0)}")
    print(f"信号读取模式: {signal_source.get('mode')}")
    print(f"最新文件: {LATEST_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="曜衡投研台盘中实时决策叠加层"
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="持续运行并定时刷新",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_REFRESH_SECONDS,
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
    )
    args = parser.parse_args()

    config = OverlayConfig(
        refresh_seconds=max(1, args.interval),
        persist_history=not args.no_history,
    )

    if not args.watch:
        print_summary(run_once(config))
        return

    print(
        "持续运行中，刷新间隔 "
        f"{config.refresh_seconds} 秒。"
        "按 Ctrl+C 停止。"
    )

    try:
        while True:
            print_summary(run_once(config))
            time.sleep(config.refresh_seconds)
    except KeyboardInterrupt:
        print("已停止曜衡盘中实时决策叠加层。")


if __name__ == "__main__":
    main()