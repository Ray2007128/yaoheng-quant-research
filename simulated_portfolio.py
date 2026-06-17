"""
曜衡投研台：模拟持仓账本
只用于研究模拟，不执行真实交易。

输入：
- data/realtime_decisions/latest.json

输出：
- data/simulated_portfolio/current_portfolio.json
- data/simulated_portfolio/latest_rebalance.json
- data/simulated_portfolio/status.json
- data/simulated_portfolio/trades/YYYY-MM-DD.jsonl
- data/simulated_portfolio/snapshots/YYYY-MM-DD.jsonl

说明：
- 本模块不会调用任何券商下单接口。
- 本模块不会连接实盘账户。
- 所有买入、卖出与调仓均为模拟记录。
"""

from __future__ import annotations

import argparse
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
OVERLAY_PATH = DATA_DIR / "realtime_decisions" / "latest.json"
PORTFOLIO_DIR = DATA_DIR / "simulated_portfolio"
CURRENT_PORTFOLIO_PATH = PORTFOLIO_DIR / "current_portfolio.json"
LATEST_REBALANCE_PATH = PORTFOLIO_DIR / "latest_rebalance.json"
STATUS_PATH = PORTFOLIO_DIR / "status.json"
TRADES_DIR = PORTFOLIO_DIR / "trades"
SNAPSHOTS_DIR = PORTFOLIO_DIR / "snapshots"
MODULE_VERSION = "1.1.0"
DEFAULT_REFRESH_SECONDS = 60
DEFAULT_INITIAL_CASH = 100000.0


@dataclass(frozen=True)
class PortfolioConfig:
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS
    initial_cash: float = DEFAULT_INITIAL_CASH
    max_total_exposure_pct: float = 1.0
    max_symbol_weight_pct: float = 0.10
    minimum_trade_notional: float = 50.0
    minimum_weight_delta_pct: float = 0.001
    quantity_precision: int = 6
    stale_after_seconds: int = 300
    overlay_stale_after_seconds: int = 180
    allow_fractional_shares: bool = True
    persist_history: bool = True


_state_lock = threading.RLock()
_run_lock = threading.Lock()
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
    "last_trade_count": 0,
    "last_position_count": 0,
    "last_total_equity": None,
    "frozen_due_to_stale_overlay": False,
    "last_overlay_generated_at": None,
    "last_overlay_age_seconds": None,
    "last_freeze_reason": None,
    "module_version": MODULE_VERSION,
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: Optional[datetime] = None) -> str:
    return (value or utc_now()).astimezone(timezone.utc).isoformat()


def parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None

    if isinstance(value, datetime):
        parsed = value

    else:
        text = str(
            value
        ).strip()

        if text.endswith(
            "Z"
        ):
            text = (
                f"{text[:-1]}+00:00"
            )

        try:
            parsed = (
                datetime
                .fromisoformat(
                    text
                )
            )

        except ValueError:
            return None

    if parsed.tzinfo is None:
        parsed = (
            parsed
            .replace(
                tzinfo=
                    timezone.utc
            )
        )

    return (
        parsed
        .astimezone(
            timezone.utc
        )
    )


def age_seconds(value: Any) -> Optional[float]:
    parsed = parse_datetime(
        value
    )

    if parsed is None:
        return None

    return max(
        0.0,
        (
            utc_now()
            -
            parsed
        )
        .total_seconds(),
    )


def utc_date_text() -> str:
    return utc_now().date().isoformat()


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


def rounded(value: Any, digits: int = 4) -> float:
    return round(safe_float(value), digits)


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def ensure_dirs() -> None:
    PORTFOLIO_DIR.mkdir(parents=True, exist_ok=True)
    TRADES_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)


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


def load_overlay() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    payload = load_json(OVERLAY_PATH, {})
    metadata = {
        "source": str(OVERLAY_PATH.relative_to(BASE_DIR)),
        "exists": OVERLAY_PATH.exists(),
        "generated_at": payload.get("generated_at") if isinstance(payload, dict) else None,
        "module_version": payload.get("module_version") if isinstance(payload, dict) else None,
        "error": None,
    }
    if not isinstance(payload, dict) or not payload:
        metadata["error"] = "盘中实时决策文件不存在或为空"
        return {}, metadata
    return payload, metadata


def evaluate_overlay_freshness(
    metadata: Dict[str, Any],
    config: PortfolioConfig,
) -> Dict[str, Any]:
    result = dict(
        metadata
    )

    stale_after_seconds = max(
        1,
        safe_int(
            config.overlay_stale_after_seconds,
            180,
        ),
    )

    current_age_seconds = age_seconds(
        result.get(
            "generated_at"
        )
    )

    stale = (
        current_age_seconds
        is None

        or

        current_age_seconds
        >
        stale_after_seconds
    )

    freeze_reason = None

    if current_age_seconds is None:
        freeze_reason = (
            "盘中实时决策缺少有效生成时间，"
            "模拟持仓账本已冻结调仓"
        )

    elif stale:
        freeze_reason = (
            "盘中实时决策已经过期 "
            f"{round(current_age_seconds, 2)} 秒，"
            "模拟持仓账本已冻结调仓"
        )

    result.update({
        "age_seconds":
            (
                None

                if current_age_seconds is None

                else round(
                    current_age_seconds,
                    2,
                )
            ),

        "stale_after_seconds":
            stale_after_seconds,

        "stale":
            stale,

        "fresh":
            not stale,

        "freeze_reason":
            freeze_reason,
    })

    return result


def normalize_overlay_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_items = payload.get("items", [])
    if not isinstance(raw_items, list):
        return []
    items: List[Dict[str, Any]] = []
    for raw_item in raw_items:
        if not isinstance(raw_item, dict):
            continue
        symbol = normalize_symbol(raw_item.get("symbol"))
        if not symbol:
            continue
        item = dict(raw_item)
        item["symbol"] = symbol
        items.append(item)
    return items


def overlay_index(items: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {
        normalize_symbol(item.get("symbol")): dict(item)
        for item in items
        if normalize_symbol(item.get("symbol"))
    }


def overlay_price(item: Dict[str, Any]) -> float:
    return max(
        0.0,
        safe_float(item.get("price") or item.get("close") or item.get("latest_price")),
    )


def overlay_is_stale(item: Dict[str, Any], config: PortfolioConfig) -> bool:
    if item.get("stale") is True:
        return True
    age = safe_float(item.get("data_age_seconds"), -1.0)
    return age >= 0 and age > config.stale_after_seconds


def empty_portfolio(config: PortfolioConfig) -> Dict[str, Any]:
    initial_cash = max(0.0, safe_float(config.initial_cash, DEFAULT_INITIAL_CASH))
    now = utc_iso()
    return {
        "ok": True,
        "module": "simulated_portfolio",
        "module_version": MODULE_VERSION,
        "research_mode": "simulation_only",
        "real_trading_enabled": False,
        "created_at": now,
        "updated_at": now,
        "last_rebalanced_at": None,
        "config": asdict(config),
        "cash": rounded(initial_cash, 2),
        "initial_cash": rounded(initial_cash, 2),
        "total_equity": rounded(initial_cash, 2),
        "invested_value": 0.0,
        "gross_exposure_pct": 0.0,
        "cash_pct": 1.0,
        "cumulative_return_pct": 0.0,
        "peak_equity": rounded(initial_cash, 2),
        "current_drawdown_pct": 0.0,
        "max_drawdown_pct": 0.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "total_pnl": 0.0,
        "position_count": 0,
        "trade_count": 0,
        "rebalance_count": 0,
        "positions": {},
        "last_overlay_generated_at": None,
        "last_overlay_module_version": None,
        "last_message": "模拟持仓账本已初始化",
    }


def normalize_position(symbol: str, raw: Any) -> Dict[str, Any]:
    item = dict(raw) if isinstance(raw, dict) else {}
    quantity = max(0.0, safe_float(item.get("quantity")))
    average_cost = max(0.0, safe_float(item.get("average_cost")))
    market_price = max(0.0, safe_float(item.get("market_price")))
    return {
        "symbol": symbol,
        "quantity": quantity,
        "average_cost": average_cost,
        "market_price": market_price,
        "market_value": quantity * market_price,
        "cost_basis": quantity * average_cost,
        "unrealized_pnl": quantity * (market_price - average_cost),
        "actual_weight": max(0.0, safe_float(item.get("actual_weight"))),
        "target_weight": max(0.0, safe_float(item.get("target_weight"))),
        "last_action": item.get("last_action", "持有观察"),
        "opened_at": item.get("opened_at"),
        "updated_at": item.get("updated_at"),
        "last_price_at": item.get("last_price_at"),
    }


def load_portfolio(config: PortfolioConfig) -> Dict[str, Any]:
    payload = load_json(CURRENT_PORTFOLIO_PATH, {})
    if not isinstance(payload, dict) or not payload:
        return empty_portfolio(config)
    portfolio = empty_portfolio(config)
    portfolio.update(payload)
    positions: Dict[str, Dict[str, Any]] = {}
    raw_positions = portfolio.get("positions", {})
    if isinstance(raw_positions, dict):
        for raw_symbol, raw_position in raw_positions.items():
            symbol = normalize_symbol(raw_symbol)
            position = normalize_position(symbol, raw_position)
            if symbol and position["quantity"] > 0:
                positions[symbol] = position
    portfolio["positions"] = positions
    return portfolio


def mark_to_market(portfolio: Dict[str, Any], prices: Dict[str, Dict[str, Any]]) -> None:
    positions = portfolio.get("positions", {})
    for symbol, position in positions.items():
        item = prices.get(symbol, {})
        price = overlay_price(item)
        if price > 0:
            position["market_price"] = price
            position["last_price_at"] = utc_iso()
        quantity = max(0.0, safe_float(position.get("quantity")))
        average_cost = max(0.0, safe_float(position.get("average_cost")))
        market_price = max(0.0, safe_float(position.get("market_price")))
        position["quantity"] = quantity
        position["average_cost"] = average_cost
        position["market_value"] = quantity * market_price
        position["cost_basis"] = quantity * average_cost
        position["unrealized_pnl"] = quantity * (market_price - average_cost)


def refresh_metrics(portfolio: Dict[str, Any]) -> None:
    positions = portfolio.get("positions", {})
    cash = safe_float(portfolio.get("cash"))
    invested = sum(safe_float(item.get("market_value")) for item in positions.values())
    unrealized = sum(safe_float(item.get("unrealized_pnl")) for item in positions.values())
    realized = safe_float(portfolio.get("realized_pnl"))
    equity = cash + invested
    peak = max(safe_float(portfolio.get("peak_equity")), equity)
    drawdown = (peak - equity) / peak if peak > 0 else 0.0
    initial_cash = max(0.0, safe_float(portfolio.get("initial_cash")))
    cumulative_return = (equity - initial_cash) / initial_cash if initial_cash > 0 else 0.0
    for item in positions.values():
        item["actual_weight"] = safe_float(item.get("market_value")) / equity if equity > 0 else 0.0
    portfolio.update({
        "cash": rounded(cash, 2),
        "invested_value": rounded(invested, 2),
        "total_equity": rounded(equity, 2),
        "gross_exposure_pct": rounded(invested / equity if equity > 0 else 0.0, 8),
        "cash_pct": rounded(cash / equity if equity > 0 else 0.0, 8),
        "cumulative_return_pct": rounded(cumulative_return, 8),
        "peak_equity": rounded(peak, 2),
        "current_drawdown_pct": rounded(drawdown, 8),
        "max_drawdown_pct": rounded(max(safe_float(portfolio.get("max_drawdown_pct")), drawdown), 8),
        "unrealized_pnl": rounded(unrealized, 2),
        "total_pnl": rounded(realized + unrealized, 2),
        "position_count": len(positions),
    })


def build_targets(
    items: Sequence[Dict[str, Any]],
    config: PortfolioConfig,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    targets: Dict[str, float] = {}
    frozen: List[str] = []
    missing_price: List[str] = []
    for item in items:
        symbol = normalize_symbol(item.get("symbol"))
        if not symbol:
            continue
        if overlay_price(item) <= 0:
            missing_price.append(symbol)
            continue
        if overlay_is_stale(item, config):
            frozen.append(symbol)
            continue
        targets[symbol] = clamp(
            max(0.0, safe_float(item.get("adjusted_simulated_weight"))),
            0.0,
            max(0.0, config.max_symbol_weight_pct),
        )
    raw_total = sum(targets.values())
    max_total = clamp(config.max_total_exposure_pct, 0.0, 1.0)
    scale = max_total / raw_total if raw_total > max_total and raw_total > 0 else 1.0
    scaled_targets = {symbol: rounded(weight * scale, 8) for symbol, weight in targets.items()}
    return scaled_targets, {
        "raw_target_exposure_pct": rounded(raw_total, 8),
        "scaled_target_exposure_pct": rounded(sum(scaled_targets.values()), 8),
        "target_scale_factor": rounded(scale, 8),
        "frozen_stale_symbols": sorted(frozen),
        "skipped_missing_price_symbols": sorted(missing_price),
    }


def trade_threshold(portfolio: Dict[str, Any], config: PortfolioConfig) -> float:
    return max(
        max(0.0, config.minimum_trade_notional),
        max(0.0, safe_float(portfolio.get("total_equity"))) * max(0.0, config.minimum_weight_delta_pct),
    )


def quantity_for_notional(notional: float, price: float, config: PortfolioConfig) -> float:
    if price <= 0:
        return 0.0
    quantity = max(0.0, notional) / price
    if config.allow_fractional_shares:
        return round(quantity, max(0, config.quantity_precision))
    return float(math.floor(quantity))


def build_plan(
    portfolio: Dict[str, Any],
    prices: Dict[str, Dict[str, Any]],
    targets: Dict[str, float],
    config: PortfolioConfig,
) -> List[Dict[str, Any]]:
    equity = max(0.0, safe_float(portfolio.get("total_equity")))
    threshold = trade_threshold(portfolio, config)
    positions = portfolio.get("positions", {})
    # 只对本轮存在有效目标的股票调仓。
    # 缺失行情或过期行情的持仓保持冻结，避免因数据暂时缺失而误触发模拟卖出。
    symbols = sorted(set(targets))
    plan: List[Dict[str, Any]] = []
    for symbol in symbols:
        position = positions.get(symbol, {})
        price = overlay_price(prices.get(symbol, {})) or max(0.0, safe_float(position.get("market_price")))
        current_notional = max(0.0, safe_float(position.get("market_value")))
        target_weight = max(0.0, safe_float(targets.get(symbol, 0.0)))
        target_notional = equity * target_weight
        delta = target_notional - current_notional
        plan.append({
            "symbol": symbol,
            "side": "BUY" if delta > 0 else "SELL",
            "price": rounded(price, 6),
            "current_notional": rounded(current_notional, 2),
            "target_notional": rounded(target_notional, 2),
            "delta_notional": rounded(delta, 2),
            "target_weight": rounded(target_weight, 8),
            "eligible": price > 0 and abs(delta) >= threshold,
        })
    return plan


def make_trade(
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    target_weight: float,
    realized_pnl: float,
    overlay_item: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "trade_id": f"{utc_now().strftime('%Y%m%dT%H%M%S%fZ')}-{symbol}-{side}",
        "executed_at": utc_iso(),
        "research_mode": "simulation_only",
        "real_order_sent": False,
        "symbol": symbol,
        "side": side,
        "quantity": rounded(quantity, 6),
        "price": rounded(price, 6),
        "notional": rounded(quantity * price, 2),
        "target_weight": rounded(target_weight, 8),
        "realized_pnl": rounded(realized_pnl, 2),
        "overlay_action": overlay_item.get("realtime_action", "继续观察"),
    }


def execute_sell(
    portfolio: Dict[str, Any],
    item: Dict[str, Any],
    overlay_item: Dict[str, Any],
    config: PortfolioConfig,
) -> Optional[Dict[str, Any]]:
    symbol = item["symbol"]
    position = portfolio["positions"].get(symbol)
    if not position:
        return None
    price = safe_float(item.get("price"))
    available = max(0.0, safe_float(position.get("quantity")))
    quantity = min(available, quantity_for_notional(abs(safe_float(item.get("delta_notional"))), price, config))
    if quantity <= 0:
        return None
    average_cost = max(0.0, safe_float(position.get("average_cost")))
    notional = quantity * price
    realized_pnl = quantity * (price - average_cost)
    position["quantity"] = max(0.0, available - quantity)
    position["market_price"] = price
    position["target_weight"] = safe_float(item.get("target_weight"))
    position["last_action"] = "模拟卖出"
    position["updated_at"] = utc_iso()
    portfolio["cash"] = safe_float(portfolio.get("cash")) + notional
    portfolio["realized_pnl"] = safe_float(portfolio.get("realized_pnl")) + realized_pnl
    if position["quantity"] <= 1e-9:
        portfolio["positions"].pop(symbol, None)
    return make_trade(symbol, "SELL", quantity, price, item["target_weight"], realized_pnl, overlay_item)


def execute_buy(
    portfolio: Dict[str, Any],
    item: Dict[str, Any],
    overlay_item: Dict[str, Any],
    config: PortfolioConfig,
) -> Optional[Dict[str, Any]]:
    symbol = item["symbol"]
    price = safe_float(item.get("price"))
    cash = max(0.0, safe_float(portfolio.get("cash")))
    notional_limit = min(cash, abs(safe_float(item.get("delta_notional"))))
    quantity = quantity_for_notional(notional_limit, price, config)
    notional = quantity * price
    if quantity <= 0 or notional <= 0:
        return None
    position = portfolio["positions"].get(symbol) or normalize_position(symbol, {})
    old_quantity = max(0.0, safe_float(position.get("quantity")))
    old_average_cost = max(0.0, safe_float(position.get("average_cost")))
    new_quantity = old_quantity + quantity
    position["quantity"] = new_quantity
    position["average_cost"] = ((old_quantity * old_average_cost) + notional) / new_quantity
    position["market_price"] = price
    position["target_weight"] = safe_float(item.get("target_weight"))
    position["last_action"] = "模拟买入"
    position["opened_at"] = position.get("opened_at") or utc_iso()
    position["updated_at"] = utc_iso()
    portfolio["positions"][symbol] = position
    portfolio["cash"] = cash - notional
    return make_trade(symbol, "BUY", quantity, price, item["target_weight"], 0.0, overlay_item)


def execute_plan(
    portfolio: Dict[str, Any],
    plan: Sequence[Dict[str, Any]],
    prices: Dict[str, Dict[str, Any]],
    config: PortfolioConfig,
) -> List[Dict[str, Any]]:
    trades: List[Dict[str, Any]] = []
    for side in ("SELL", "BUY"):
        for item in plan:
            if not item.get("eligible") or item.get("side") != side:
                continue
            overlay_item = prices.get(item["symbol"], {})
            trade = (
                execute_sell(portfolio, item, overlay_item, config)
                if side == "SELL"
                else execute_buy(portfolio, item, overlay_item, config)
            )
            if trade:
                trades.append(trade)
        mark_to_market(portfolio, prices)
        refresh_metrics(portfolio)
    return trades


def sorted_positions(portfolio: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for symbol, position in portfolio.get("positions", {}).items():
        row = dict(position)
        row["symbol"] = symbol
        for key in ("quantity", "average_cost", "market_price"):
            row[key] = rounded(row.get(key), 6)
        for key in ("market_value", "cost_basis", "unrealized_pnl"):
            row[key] = rounded(row.get(key), 2)
        for key in ("actual_weight", "target_weight"):
            row[key] = rounded(row.get(key), 8)
        rows.append(row)
    rows.sort(key=lambda item: safe_float(item.get("market_value")), reverse=True)
    return rows


def public_snapshot(portfolio: Dict[str, Any]) -> Dict[str, Any]:
    snapshot = dict(portfolio)
    snapshot["positions"] = sorted_positions(portfolio)
    return snapshot


def persist_portfolio(
    portfolio: Dict[str, Any],
    rebalance: Dict[str, Any],
    trades: Sequence[Dict[str, Any]],
    config: PortfolioConfig,
) -> None:
    ensure_dirs()
    atomic_write_json(CURRENT_PORTFOLIO_PATH, portfolio)
    atomic_write_json(LATEST_REBALANCE_PATH, rebalance)
    if not config.persist_history:
        return
    date_text = utc_date_text()
    for trade in trades:
        append_jsonl(TRADES_DIR / f"{date_text}.jsonl", trade)
    append_jsonl(SNAPSHOTS_DIR / f"{date_text}.jsonl", public_snapshot(portfolio))


def run_once(config: Optional[PortfolioConfig] = None) -> Dict[str, Any]:
    active_config = (
        config
        or
        PortfolioConfig()
    )

    if not _run_lock.acquire(
        blocking=
            False
    ):
        return {
            "ok":
                False,

            "message":
                "模拟持仓账本正在刷新，请勿重复执行"
        }

    started = (
        time.perf_counter()
    )

    with _state_lock:
        _runtime_state[
            "last_run_at"
        ] = utc_iso()

        _runtime_state[
            "run_count"
        ] += 1

        _runtime_state[
            "last_error"
        ] = None

    try:
        (
            overlay_payload,
            raw_overlay_metadata,
        ) = load_overlay()

        overlay_metadata = (
            evaluate_overlay_freshness(
                raw_overlay_metadata,
                active_config,
            )
        )

        frozen_due_to_stale_overlay = bool(
            overlay_metadata.get(
                "stale"
            )
        )

        items = normalize_overlay_items(
            overlay_payload
        )

        if not items:
            raise RuntimeError(
                "盘中决策列表为空，暂不执行模拟调仓"
            )

        prices = overlay_index(
            items
        )

        portfolio = load_portfolio(
            active_config
        )

        mark_to_market(
            portfolio,
            prices,
        )

        refresh_metrics(
            portfolio
        )

        if frozen_due_to_stale_overlay:
            targets: Dict[str, float] = {}

            target_metadata = {
                "raw_target_exposure_pct":
                    0.0,

                "scaled_target_exposure_pct":
                    0.0,

                "target_scale_factor":
                    1.0,

                "frozen_stale_symbols":
                    sorted(
                        prices
                    ),

                "skipped_missing_price_symbols":
                    [],

                "frozen_due_to_stale_overlay":
                    True,

                "freeze_reason":
                    overlay_metadata.get(
                        "freeze_reason"
                    ),
            }

            plan: List[
                Dict[str, Any]
            ] = []

            trades: List[
                Dict[str, Any]
            ] = []

        else:
            (
                targets,
                target_metadata,
            ) = build_targets(
                items,
                active_config,
            )

            target_metadata[
                "frozen_due_to_stale_overlay"
            ] = False

            target_metadata[
                "freeze_reason"
            ] = None

            plan = build_plan(
                portfolio,
                prices,
                targets,
                active_config,
            )

            trades = execute_plan(
                portfolio,
                plan,
                prices,
                active_config,
            )

        mark_to_market(
            portfolio,
            prices,
        )

        refresh_metrics(
            portfolio
        )

        now = utc_iso()

        portfolio[
            "module_version"
        ] = MODULE_VERSION

        portfolio[
            "config"
        ] = asdict(
            active_config
        )

        portfolio[
            "updated_at"
        ] = now

        if not frozen_due_to_stale_overlay:
            portfolio[
                "last_rebalanced_at"
            ] = now

            portfolio[
                "rebalance_count"
            ] = (
                safe_int(
                    portfolio.get(
                        "rebalance_count"
                    )
                )
                +
                1
            )

        portfolio[
            "trade_count"
        ] = (
            safe_int(
                portfolio.get(
                    "trade_count"
                )
            )
            +
            len(
                trades
            )
        )

        portfolio[
            "last_overlay_generated_at"
        ] = overlay_payload.get(
            "generated_at"
        )

        portfolio[
            "last_overlay_module_version"
        ] = overlay_payload.get(
            "module_version"
        )

        portfolio[
            "overlay_age_seconds"
        ] = overlay_metadata.get(
            "age_seconds"
        )

        portfolio[
            "frozen_due_to_stale_overlay"
        ] = frozen_due_to_stale_overlay

        portfolio[
            "last_freeze_reason"
        ] = overlay_metadata.get(
            "freeze_reason"
        )

        if frozen_due_to_stale_overlay:
            portfolio[
                "last_message"
            ] = (
                overlay_metadata.get(
                    "freeze_reason"
                )
                or
                "盘中实时决策已过期，模拟持仓账本已冻结调仓"
            )

        else:
            portfolio[
                "last_message"
            ] = (
                "模拟持仓刷新完成，"
                f"本轮生成 {len(trades)} 条模拟成交"
            )

        rebalance = {
            "ok":
                True,

            "module":
                "simulated_portfolio",

            "module_version":
                MODULE_VERSION,

            "research_mode":
                "simulation_only",

            "real_trading_enabled":
                False,

            "generated_at":
                now,

            "frozen_due_to_stale_overlay":
                frozen_due_to_stale_overlay,

            "freeze_reason":
                overlay_metadata.get(
                    "freeze_reason"
                ),

            "overlay":
                overlay_metadata,

            "target":
                target_metadata,

            "trade_count":
                len(
                    trades
                ),

            "trades":
                trades,

            "plan":
                plan,

            "portfolio_summary": {
                "cash":
                    portfolio.get(
                        "cash"
                    ),

                "total_equity":
                    portfolio.get(
                        "total_equity"
                    ),

                "invested_value":
                    portfolio.get(
                        "invested_value"
                    ),

                "gross_exposure_pct":
                    portfolio.get(
                        "gross_exposure_pct"
                    ),

                "position_count":
                    portfolio.get(
                        "position_count"
                    ),

                "cumulative_return_pct":
                    portfolio.get(
                        "cumulative_return_pct"
                    ),

                "max_drawdown_pct":
                    portfolio.get(
                        "max_drawdown_pct"
                    ),

                "frozen_due_to_stale_overlay":
                    frozen_due_to_stale_overlay,
            },
        }

        persist_portfolio(
            portfolio,
            rebalance,
            trades,
            active_config,
        )

        with _state_lock:
            _runtime_state[
                "last_success_at"
            ] = utc_iso()

            _runtime_state[
                "success_count"
            ] += 1

            _runtime_state[
                "last_trade_count"
            ] = len(
                trades
            )

            _runtime_state[
                "last_position_count"
            ] = safe_int(
                portfolio.get(
                    "position_count"
                )
            )

            _runtime_state[
                "last_total_equity"
            ] = portfolio.get(
                "total_equity"
            )

            _runtime_state[
                "frozen_due_to_stale_overlay"
            ] = frozen_due_to_stale_overlay

            _runtime_state[
                "last_overlay_generated_at"
            ] = overlay_metadata.get(
                "generated_at"
            )

            _runtime_state[
                "last_overlay_age_seconds"
            ] = overlay_metadata.get(
                "age_seconds"
            )

            _runtime_state[
                "last_freeze_reason"
            ] = overlay_metadata.get(
                "freeze_reason"
            )

        return {
            "ok":
                True,

            "message":
                portfolio[
                    "last_message"
                ],

            "portfolio":
                public_snapshot(
                    portfolio
                ),

            "rebalance":
                rebalance,
        }

    except Exception as exc:
        with _state_lock:
            _runtime_state[
                "failure_count"
            ] += 1

            _runtime_state[
                "last_error"
            ] = (
                f"{type(exc).__name__}: {exc}"
            )

        raise

    finally:
        with _state_lock:
            _runtime_state[
                "last_duration_ms"
            ] = rounded(
                (
                    time.perf_counter()
                    -
                    started
                )
                *
                1000.0,
                2,
            )

        write_status()

        _run_lock.release()


def get_current_portfolio(config: Optional[PortfolioConfig] = None) -> Dict[str, Any]:
    return public_snapshot(load_portfolio(config or PortfolioConfig()))


def get_latest_rebalance() -> Dict[str, Any]:
    payload = load_json(LATEST_REBALANCE_PATH, {})
    return payload if isinstance(payload, dict) else {}


def get_simulated_portfolio_status() -> Dict[str, Any]:
    with _state_lock:
        payload = deepcopy(_runtime_state)
    payload.update({
        "portfolio_exists": CURRENT_PORTFOLIO_PATH.exists(),
        "portfolio_path": str(CURRENT_PORTFOLIO_PATH.relative_to(BASE_DIR)),
        "latest_rebalance_exists": LATEST_REBALANCE_PATH.exists(),
        "latest_rebalance_path": str(LATEST_REBALANCE_PATH.relative_to(BASE_DIR)),
        "trades_dir": str(TRADES_DIR.relative_to(BASE_DIR)),
        "snapshots_dir": str(SNAPSHOTS_DIR.relative_to(BASE_DIR)),
        "updated_at": utc_iso(),
    })
    return payload


def reset_simulated_portfolio(initial_cash: float = DEFAULT_INITIAL_CASH) -> Dict[str, Any]:
    config = PortfolioConfig(initial_cash=max(0.0, safe_float(initial_cash, DEFAULT_INITIAL_CASH)))
    portfolio = empty_portfolio(config)
    ensure_dirs()
    atomic_write_json(CURRENT_PORTFOLIO_PATH, portfolio)
    atomic_write_json(LATEST_REBALANCE_PATH, {
        "ok": True,
        "message": "模拟持仓账本已重置",
        "research_mode": "simulation_only",
        "real_trading_enabled": False,
        "generated_at": utc_iso(),
    })
    return {"ok": True, "message": "模拟持仓账本已重置", "portfolio": public_snapshot(portfolio)}


def _worker_loop(config: PortfolioConfig) -> None:
    while not _stop_event.is_set():
        try:
            run_once(config)
        except Exception:
            pass
        _stop_event.wait(max(1, config.refresh_seconds))
    with _state_lock:
        _runtime_state["running"] = False
    write_status()


def start_simulated_portfolio_worker(
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS,
    persist_history: bool = True,
) -> Dict[str, Any]:
    global _worker_thread
    with _state_lock:
        if _worker_thread is not None and _worker_thread.is_alive():
            return get_simulated_portfolio_status()
        config = PortfolioConfig(
            refresh_seconds=max(1, safe_int(refresh_seconds, DEFAULT_REFRESH_SECONDS)),
            persist_history=bool(persist_history),
        )
        _stop_event.clear()
        _runtime_state["running"] = True
        _runtime_state["started_at"] = utc_iso()
        _runtime_state["last_error"] = None
        _worker_thread = threading.Thread(
            target=_worker_loop,
            args=(config,),
            name="yaoheng-simulated-portfolio",
            daemon=True,
        )
        _worker_thread.start()
    write_status()
    return get_simulated_portfolio_status()


def stop_simulated_portfolio_worker() -> Dict[str, Any]:
    _stop_event.set()
    if _worker_thread is not None and _worker_thread.is_alive():
        _worker_thread.join(timeout=3.0)
    with _state_lock:
        _runtime_state["running"] = False
    write_status()
    return get_simulated_portfolio_status()


def print_summary(result: Dict[str, Any]) -> None:
    portfolio = result.get("portfolio", {})
    print("曜衡模拟持仓账本运行完成")
    print(f"结果: {result.get('message', '--')}")
    print(f"总权益: {portfolio.get('total_equity', '--')}")
    print(f"现金: {portfolio.get('cash', '--')}")
    print(f"持仓市值: {portfolio.get('invested_value', '--')}")
    print(f"持仓数量: {portfolio.get('position_count', 0)}")
    print(f"累计收益率: {safe_float(portfolio.get('cumulative_return_pct')) * 100:.4f}%")
    print(f"最大回撤: {safe_float(portfolio.get('max_drawdown_pct')) * 100:.4f}%")
    print(f"当前文件: {CURRENT_PORTFOLIO_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="曜衡投研台模拟持仓账本")
    parser.add_argument("--watch", action="store_true", help="持续运行并定时刷新模拟持仓")
    parser.add_argument("--interval", type=int, default=DEFAULT_REFRESH_SECONDS)
    parser.add_argument("--initial-cash", type=float, default=DEFAULT_INITIAL_CASH)
    parser.add_argument("--reset", action="store_true", help="重置模拟持仓账本")
    parser.add_argument("--no-history", action="store_true", help="不保存历史快照与模拟成交日志")
    args = parser.parse_args()
    if args.reset:
        print_summary(reset_simulated_portfolio(initial_cash=args.initial_cash))
        return
    config = PortfolioConfig(
        refresh_seconds=max(1, args.interval),
        initial_cash=max(0.0, args.initial_cash),
        persist_history=not args.no_history,
    )
    if not args.watch:
        print_summary(run_once(config))
        return
    print(f"曜衡模拟持仓账本持续运行中，刷新间隔 {config.refresh_seconds} 秒。按 Ctrl+C 停止。")
    try:
        while True:
            print_summary(run_once(config))
            time.sleep(config.refresh_seconds)
    except KeyboardInterrupt:
        print("已停止曜衡模拟持仓账本。")


if __name__ == "__main__":
    main()
