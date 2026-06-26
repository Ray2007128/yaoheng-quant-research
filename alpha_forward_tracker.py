"""
曜衡投研台 - Alpha Forward Test 跟踪模块

目标：
1. 在历史回测数据覆盖不足时，先建立 Alpha 的纸面前向验证台账。
2. 每天读取 alpha_idea_library.py 生成的候选 Alpha。
3. 对 can_forward_test_now=True 的 Alpha 生成观察任务。
4. 记录 Alpha 当前状态、推荐占位、检查周期、未来 1/5/20 日待复盘节点。
5. 到期后读取本地历史分钟线聚合日线，自动回填真实 forward return。
6. 计算相对 SPY / QQQ benchmark 的平均超额收益。

设计原则：
- 研究模拟使用，不执行真实交易。
- 不直接影响决策中心和模拟持仓。
- 不伪造收益；没有足够价格数据时保持 pending 或标记 missing_price。
- 不依赖 pandas，避免新增 Railway 依赖。
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MODULE_VERSION = "1.1.0"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

FORWARD_DIR = DATA_DIR / "alpha_forward_tracker"
HISTORY_DIR = FORWARD_DIR / "history"
LATEST_FORWARD_FILE = FORWARD_DIR / "alpha_forward_tracker_latest.json"

ALPHA_IDEA_FILE = DATA_DIR / "alpha_idea_library" / "alpha_idea_library_latest.json"
DATA_QUALITY_FILE = DATA_DIR / "data_quality" / "data_quality_latest.json"

MARKET_SNAPSHOT_FILE_CANDIDATES = [
    DATA_DIR / "market_snapshot_latest.json",
    DATA_DIR / "market" / "market_snapshot_latest.json",
    DATA_DIR / "signals" / "market_signal_latest.json",
    DATA_DIR / "signal_store" / "latest.json",
]

try:
    import historical_research
except Exception:
    historical_research = None


@dataclass
class ForwardTrackerConfig:
    horizons_days: List[int] = field(default_factory=lambda: [1, 5, 20])
    max_alpha_ideas: int = 80
    max_symbols_per_alpha: int = 8
    min_priority: int = 60
    allow_needs_more_history: bool = True
    allow_external_only: bool = False
    default_benchmark_symbols: List[str] = field(default_factory=lambda: ["SPY", "QQQ"])
    max_history_files: int = 1200
    max_rows_per_file: int = 250000
    result_round_digits: int = 4


@dataclass
class ForwardObservation:
    observation_id: str
    alpha_id: str
    alpha_name: str
    source: str
    category: str
    strategy_module: str
    status: str
    observation_date: str
    created_at: str
    horizon_days: int
    due_date: str
    symbol: str
    entry_price: Optional[float]
    benchmark_symbols: List[str]
    expected_edge: str
    where_it_works: str
    risk_notes: List[str]
    result_status: str
    exit_price: Optional[float] = None
    exit_date: Optional[str] = None
    benchmark_entry_price: Optional[float] = None
    benchmark_exit_price: Optional[float] = None
    benchmark_symbol_returns: Optional[Dict[str, float]] = None
    result_return_pct: Optional[float] = None
    benchmark_return_pct: Optional[float] = None
    excess_return_pct: Optional[float] = None
    result_completed_at: Optional[str] = None
    result_message: str = "等待到期复盘"


@dataclass
class AlphaForwardTask:
    alpha_id: str
    alpha_name: str
    source: str
    category: str
    strategy_module: str
    status: str
    can_compute_now: bool
    can_forward_test_now: bool
    needs_more_history: bool
    priority: int
    formula_hint: str
    expected_holding_period: str
    expected_edge: str
    where_it_works: str
    failure_modes: List[str]
    risk_notes: List[str]
    candidate_symbols: List[str]
    observations: List[ForwardObservation]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def today_utc() -> date:
    return utc_now().date()


def ensure_dirs() -> None:
    FORWARD_DIR.mkdir(parents=True, exist_ok=True)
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


def clean_text(value: Any, fallback: str = "--") -> str:
    if value is None:
        return fallback

    text = str(value).strip()

    if not text:
        return fallback

    return text


def safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None

    try:
        number = float(str(value).replace(",", "").strip())
    except Exception:
        return None

    if not math.isfinite(number):
        return None

    return number


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in [None, "", "--"]:
            return default

        return int(value)
    except Exception:
        return default


def round_number(value: Any, digits: int = 4) -> Optional[float]:
    number = safe_float(value)

    if number is None:
        return None

    return round(number, digits)


def normalize_symbol(value: Any) -> Optional[str]:
    if value is None:
        return None

    text = str(value).strip().upper()

    if not text:
        return None

    allowed = []

    for char in text:
        if char.isalnum() or char in {".", "-", "_"}:
            allowed.append(char)

    clean = "".join(allowed).strip("._-")

    if not clean:
        return None

    return clean[:24]


def parse_date(value: Any) -> Optional[date]:
    if value is None:
        return None

    if isinstance(value, date) and not isinstance(value, datetime):
        return value

    if isinstance(value, datetime):
        return value.date()

    text = str(value).strip()

    if not text:
        return None

    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except Exception:
        pass

    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def add_calendar_days(start: date, days: int) -> date:
    return start + timedelta(days=days)


def alpha_idea_rows() -> List[Dict[str, Any]]:
    payload = read_json_file(ALPHA_IDEA_FILE)

    return [
        row
        for row in as_array(payload.get("rows"))
        if isinstance(row, dict)
    ]


def data_quality_rows() -> List[Dict[str, Any]]:
    payload = read_json_file(DATA_QUALITY_FILE)

    return [
        row
        for row in as_array(payload.get("rows"))
        if isinstance(row, dict)
    ]


def market_snapshot_rows() -> List[Dict[str, Any]]:
    for path in MARKET_SNAPSHOT_FILE_CANDIDATES:
        payload = read_json_file(path)

        if not payload:
            continue

        candidates = [
            payload.get("rows"),
            payload.get("items"),
            payload.get("signals"),
            payload.get("data"),
            payload.get("snapshots"),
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


def symbol_price_map() -> Dict[str, float]:
    result: Dict[str, float] = {}

    for row in market_snapshot_rows():
        symbol = normalize_symbol(
            row.get("symbol")
            or row.get("ticker")
            or row.get("Symbol")
        )

        if not symbol:
            continue

        price = safe_float(
            row.get("price")
            or row.get("close")
            or row.get("latest_price")
            or row.get("last")
        )

        if price is not None and price > 0:
            result[symbol] = price

    return result


def quality_ready_symbols(limit: int = 100) -> List[str]:
    rows = data_quality_rows()

    scored = []

    for row in rows:
        symbol = normalize_symbol(row.get("symbol"))

        if not symbol:
            continue

        if not row.get("usable_for_alpha_scoring"):
            continue

        score = safe_float(row.get("quality_score")) or 0
        row_count = safe_float(row.get("row_count")) or 0

        scored.append((score, row_count, symbol))

    scored.sort(reverse=True)

    return [symbol for _, _, symbol in scored[:limit]]


def infer_candidate_symbols_for_alpha(
    alpha: Dict[str, Any],
    config: ForwardTrackerConfig,
) -> List[str]:
    explicit_symbols = []

    for key in ["symbols", "candidate_symbols", "universe", "tickers"]:
        value = alpha.get(key)

        if isinstance(value, list):
            explicit_symbols.extend(value)

        if isinstance(value, str):
            explicit_symbols.extend(
                value.replace("/", ",").replace(";", ",").split(",")
            )

    normalized = []

    for value in explicit_symbols:
        symbol = normalize_symbol(value)

        if symbol and symbol not in normalized:
            normalized.append(symbol)

    if normalized:
        return normalized[: config.max_symbols_per_alpha]

    ready_symbols = quality_ready_symbols(limit=80)

    if not ready_symbols:
        ready_symbols = [
            "SPY",
            "QQQ",
            "NVDA",
            "AAPL",
            "MSFT",
            "AMZN",
            "META",
            "AVGO",
        ]

    category = clean_text(alpha.get("category"), "").lower()
    module = clean_text(alpha.get("strategy_module"), "").lower()

    if "防御" in category or "防御" in module or "低波" in module:
        preferred = [
            "SPY",
            "QQQ",
            "MSFT",
            "AAPL",
            "COST",
            "WMT",
            "JNJ",
            "PG",
        ]

        selected = [symbol for symbol in preferred if symbol in ready_symbols]
        selected.extend([symbol for symbol in ready_symbols if symbol not in selected])

        return selected[: config.max_symbols_per_alpha]

    if "趋势" in category or "动量" in category or "趋势" in module:
        preferred = [
            "NVDA",
            "AVGO",
            "MSFT",
            "AAPL",
            "AMZN",
            "META",
            "QQQ",
            "SPY",
        ]

        selected = [symbol for symbol in preferred if symbol in ready_symbols]
        selected.extend([symbol for symbol in ready_symbols if symbol not in selected])

        return selected[: config.max_symbols_per_alpha]

    return ready_symbols[: config.max_symbols_per_alpha]


def should_track_alpha(
    alpha: Dict[str, Any],
    config: ForwardTrackerConfig,
) -> Tuple[bool, str]:
    priority = int(alpha.get("priority", 0) or 0)

    if priority < config.min_priority:
        return False, f"priority {priority} below minimum {config.min_priority}"

    if alpha.get("can_forward_test_now") is True:
        return True, "can_forward_test_now"

    if alpha.get("can_compute_now") is True and config.allow_needs_more_history:
        return True, "can_compute_now"

    if clean_text(alpha.get("status"), "") == "needs_more_history" and config.allow_needs_more_history:
        return True, "needs_more_history_allowed"

    if clean_text(alpha.get("status"), "") == "external_only" and config.allow_external_only:
        return True, "external_only_allowed"

    return False, "not eligible for forward test"


def build_observation_id(
    alpha_id: str,
    symbol: str,
    observation_date: date,
    horizon_days: int,
) -> str:
    return f"{alpha_id}__{symbol}__{observation_date.isoformat()}__{horizon_days}D"


def make_observations(
    alpha: Dict[str, Any],
    symbols: List[str],
    price_map: Dict[str, float],
    config: ForwardTrackerConfig,
) -> List[ForwardObservation]:
    obs_date = today_utc()
    created_at = utc_now().isoformat()

    observations: List[ForwardObservation] = []

    alpha_id = clean_text(alpha.get("alpha_id"), "UNKNOWN_ALPHA")
    alpha_name = clean_text(alpha.get("name"), alpha_id)
    source = clean_text(alpha.get("source"), "--")
    category = clean_text(alpha.get("category"), "--")
    strategy_module = clean_text(alpha.get("strategy_module"), "--")
    status = clean_text(alpha.get("status"), "--")
    expected_edge = clean_text(alpha.get("expected_edge"), "--")
    where_it_works = clean_text(alpha.get("where_it_works"), "--")

    risk_notes = [
        clean_text(item)
        for item in as_array(alpha.get("risk_notes"))
    ]

    for symbol in symbols:
        entry_price = price_map.get(symbol)

        for horizon in config.horizons_days:
            due_date = add_calendar_days(obs_date, horizon)

            observations.append(
                ForwardObservation(
                    observation_id=build_observation_id(
                        alpha_id=alpha_id,
                        symbol=symbol,
                        observation_date=obs_date,
                        horizon_days=horizon,
                    ),
                    alpha_id=alpha_id,
                    alpha_name=alpha_name,
                    source=source,
                    category=category,
                    strategy_module=strategy_module,
                    status=status,
                    observation_date=obs_date.isoformat(),
                    created_at=created_at,
                    horizon_days=horizon,
                    due_date=due_date.isoformat(),
                    symbol=symbol,
                    entry_price=entry_price,
                    benchmark_symbols=list(config.default_benchmark_symbols),
                    expected_edge=expected_edge,
                    where_it_works=where_it_works,
                    risk_notes=risk_notes,
                    result_status="pending",
                    result_message="等待到期复盘；到期后自动读取历史价格计算 forward return",
                )
            )

    return observations


def build_alpha_forward_tasks(config: ForwardTrackerConfig) -> List[AlphaForwardTask]:
    alpha_rows = alpha_idea_rows()
    price_map = symbol_price_map()

    tasks: List[AlphaForwardTask] = []

    for alpha in alpha_rows[: config.max_alpha_ideas]:
        eligible, _reason = should_track_alpha(alpha, config)

        if not eligible:
            continue

        candidate_symbols = infer_candidate_symbols_for_alpha(alpha, config)

        observations = make_observations(
            alpha=alpha,
            symbols=candidate_symbols,
            price_map=price_map,
            config=config,
        )

        task = AlphaForwardTask(
            alpha_id=clean_text(alpha.get("alpha_id"), "UNKNOWN_ALPHA"),
            alpha_name=clean_text(alpha.get("name"), "--"),
            source=clean_text(alpha.get("source"), "--"),
            category=clean_text(alpha.get("category"), "--"),
            strategy_module=clean_text(alpha.get("strategy_module"), "--"),
            status=clean_text(alpha.get("status"), "--"),
            can_compute_now=bool(alpha.get("can_compute_now")),
            can_forward_test_now=bool(alpha.get("can_forward_test_now")),
            needs_more_history=bool(alpha.get("needs_more_history")),
            priority=int(alpha.get("priority", 0) or 0),
            formula_hint=clean_text(alpha.get("formula_hint"), "--"),
            expected_holding_period=clean_text(alpha.get("expected_holding_period"), "--"),
            expected_edge=clean_text(alpha.get("expected_edge"), "--"),
            where_it_works=clean_text(alpha.get("where_it_works"), "--"),
            failure_modes=[
                clean_text(item)
                for item in as_array(alpha.get("failure_modes"))
            ],
            risk_notes=[
                clean_text(item)
                for item in as_array(alpha.get("risk_notes"))
            ],
            candidate_symbols=candidate_symbols,
            observations=observations,
        )

        tasks.append(task)

    tasks.sort(
        key=lambda item: (
            item.status != "needs_more_history",
            -item.priority,
            item.strategy_module,
            item.alpha_name,
        )
    )

    return tasks


def load_existing_latest() -> Dict[str, Any]:
    return read_json_file(LATEST_FORWARD_FILE)


def task_to_dict(task: AlphaForwardTask) -> Dict[str, Any]:
    return {
        **asdict(task),
        "observations": [
            asdict(obs)
            for obs in task.observations
        ],
    }


def normalize_observation_dict(obs: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(obs)

    result.setdefault("exit_price", None)
    result.setdefault("exit_date", None)
    result.setdefault("benchmark_entry_price", None)
    result.setdefault("benchmark_exit_price", None)
    result.setdefault("benchmark_symbol_returns", None)
    result.setdefault("result_completed_at", None)
    result.setdefault("result_message", "等待到期复盘")

    if not result.get("result_status"):
        result["result_status"] = "pending"

    return result


def merge_existing_and_new_tasks(
    existing_payload: Dict[str, Any],
    new_tasks: List[AlphaForwardTask],
) -> List[Dict[str, Any]]:
    task_map: Dict[str, Dict[str, Any]] = {}

    for task in as_array(existing_payload.get("tasks")):
        if not isinstance(task, dict):
            continue

        alpha_id = clean_text(task.get("alpha_id"), "")

        if not alpha_id:
            continue

        clean_task = dict(task)
        clean_task["observations"] = [
            normalize_observation_dict(obs)
            for obs in as_array(task.get("observations"))
            if isinstance(obs, dict) and obs.get("observation_id")
        ]

        task_map[alpha_id] = clean_task

    for task in new_tasks:
        task_dict = task_to_dict(task)
        alpha_id = clean_text(task_dict.get("alpha_id"), "")

        if not alpha_id:
            continue

        existing_task = task_map.get(alpha_id)

        if existing_task is None:
            task_map[alpha_id] = task_dict
            continue

        existing_obs_by_id = {
            obs.get("observation_id"): normalize_observation_dict(obs)
            for obs in as_array(existing_task.get("observations"))
            if isinstance(obs, dict) and obs.get("observation_id")
        }

        for new_obs in as_array(task_dict.get("observations")):
            if not isinstance(new_obs, dict):
                continue

            obs_id = new_obs.get("observation_id")

            if not obs_id:
                continue

            if obs_id not in existing_obs_by_id:
                existing_obs_by_id[obs_id] = normalize_observation_dict(new_obs)
                continue

            existing_obs = existing_obs_by_id[obs_id]

            if existing_obs.get("entry_price") is None and new_obs.get("entry_price") is not None:
                existing_obs["entry_price"] = new_obs.get("entry_price")

        updated_task = dict(existing_task)

        for key, value in task_dict.items():
            if key == "observations":
                continue

            if value not in [None, "", "--", []]:
                updated_task[key] = value

        updated_task["observations"] = list(existing_obs_by_id.values())
        task_map[alpha_id] = updated_task

    tasks = list(task_map.values())

    tasks.sort(
        key=lambda item: (
            item.get("status") != "needs_more_history",
            -safe_int(item.get("priority"), 0),
            clean_text(item.get("strategy_module"), ""),
            clean_text(item.get("alpha_name"), ""),
        )
    )

    return tasks


def raw_bars_dir() -> Path:
    if historical_research is not None and hasattr(historical_research, "RAW_BARS_DIR"):
        return Path(getattr(historical_research, "RAW_BARS_DIR"))

    return DATA_DIR / "raw_bars"


def parse_bar_datetime(row: Dict[str, Any]) -> Optional[datetime]:
    candidates = [
        row.get("timestamp"),
        row.get("time"),
        row.get("t"),
        row.get("datetime"),
        row.get("date"),
    ]

    for value in candidates:
        if value in [None, "", "--"]:
            continue

        text = str(value).strip()

        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except Exception:
            pass

        try:
            return datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
        except Exception:
            pass

        try:
            return datetime.strptime(text[:10], "%Y-%m-%d")
        except Exception:
            pass

    return None


def extract_bar_symbol(row: Dict[str, Any], fallback_symbol: Optional[str] = None) -> Optional[str]:
    return normalize_symbol(
        row.get("symbol")
        or row.get("ticker")
        or row.get("S")
        or row.get("s")
        or fallback_symbol
    )


def infer_symbol_from_path(path: Path) -> Optional[str]:
    stem = path.stem

    if not stem:
        return None

    parts = stem.replace("-", "_").split("_")

    for part in parts:
        symbol = normalize_symbol(part)

        if symbol and 1 <= len(symbol) <= 8:
            return symbol

    return normalize_symbol(stem)


def update_daily_bucket_fallback(
    daily_data: Dict[str, Dict[str, Dict[str, Any]]],
    row: Dict[str, Any],
    fallback_symbol: Optional[str] = None,
) -> None:
    symbol = extract_bar_symbol(row, fallback_symbol=fallback_symbol)

    if not symbol:
        return

    bar_time = parse_bar_datetime(row)

    if bar_time is None:
        return

    day = bar_time.date().isoformat()

    open_price = safe_float(row.get("open") or row.get("o"))
    high_price = safe_float(row.get("high") or row.get("h"))
    low_price = safe_float(row.get("low") or row.get("l"))
    close_price = safe_float(row.get("close") or row.get("c") or row.get("price"))
    volume = safe_float(row.get("volume") or row.get("v")) or 0

    if close_price is None or close_price <= 0:
        return

    symbol_days = daily_data.setdefault(symbol, {})
    bucket = symbol_days.setdefault(
        day,
        {
            "date": day,
            "symbol": symbol,
            "open": open_price or close_price,
            "high": high_price or close_price,
            "low": low_price or close_price,
            "close": close_price,
            "volume": 0,
            "row_count": 0,
            "last_timestamp": "",
        },
    )

    if bucket.get("row_count", 0) == 0:
        bucket["open"] = open_price or close_price

    bucket["high"] = max(
        safe_float(bucket.get("high")) or close_price,
        high_price or close_price,
    )

    bucket["low"] = min(
        safe_float(bucket.get("low")) or close_price,
        low_price or close_price,
    )

    previous_timestamp = clean_text(bucket.get("last_timestamp"), "")
    current_timestamp = bar_time.isoformat()

    if not previous_timestamp or current_timestamp >= previous_timestamp:
        bucket["close"] = close_price
        bucket["last_timestamp"] = current_timestamp

    bucket["volume"] = safe_float(bucket.get("volume")) or 0
    bucket["volume"] += volume
    bucket["row_count"] = safe_int(bucket.get("row_count"), 0) + 1


def load_daily_price_data(config: ForwardTrackerConfig) -> Dict[str, Any]:
    directory = raw_bars_dir()

    daily_data: Dict[str, Dict[str, Dict[str, Any]]] = {}
    file_count = 0
    parsed_file_count = 0
    row_count = 0

    if not directory.exists():
        return {
            "ok": False,
            "message": "历史价格目录不存在",
            "data_directory": str(directory),
            "daily_data": {},
            "file_count": 0,
            "parsed_file_count": 0,
            "row_count": 0,
        }

    files = sorted(directory.glob("*.jsonl"))[-config.max_history_files :]

    for path in files:
        file_count += 1
        fallback_symbol = infer_symbol_from_path(path)
        parsed_any = False

        try:
            with path.open("r", encoding="utf-8") as handle:
                for index, line in enumerate(handle):
                    if index >= config.max_rows_per_file:
                        break

                    try:
                        row = json.loads(line)
                    except Exception:
                        continue

                    if not isinstance(row, dict):
                        continue

                    try:
                        if historical_research is not None and hasattr(historical_research, "update_daily_bucket"):
                            if fallback_symbol and not row.get("symbol"):
                                row = {
                                    **row,
                                    "symbol": fallback_symbol,
                                }

                            historical_research.update_daily_bucket(daily_data, row)
                        else:
                            update_daily_bucket_fallback(daily_data, row, fallback_symbol=fallback_symbol)

                        parsed_any = True
                        row_count += 1

                    except Exception:
                        try:
                            update_daily_bucket_fallback(daily_data, row, fallback_symbol=fallback_symbol)
                            parsed_any = True
                            row_count += 1
                        except Exception:
                            continue

        except Exception:
            continue

        if parsed_any:
            parsed_file_count += 1

    return {
        "ok": True,
        "message": "历史价格日线聚合完成",
        "data_directory": str(directory),
        "daily_data": daily_data,
        "file_count": file_count,
        "parsed_file_count": parsed_file_count,
        "row_count": row_count,
        "symbol_count": len(daily_data),
    }


def build_symbol_date_index(
    daily_data: Dict[str, Dict[str, Dict[str, Any]]]
) -> Dict[str, List[str]]:
    return {
        symbol: sorted(day_map.keys())
        for symbol, day_map in daily_data.items()
    }


def closest_date_on_or_before(
    symbol_dates: List[str],
    target_date: date,
) -> Optional[str]:
    target = target_date.isoformat()
    eligible = [item for item in symbol_dates if item <= target]

    if not eligible:
        return None

    return eligible[-1]


def future_date_by_trading_horizon(
    symbol_dates: List[str],
    entry_date_text: str,
    horizon_days: int,
) -> Optional[str]:
    if entry_date_text not in symbol_dates:
        return None

    entry_index = symbol_dates.index(entry_date_text)
    exit_index = entry_index + int(horizon_days)

    if exit_index >= len(symbol_dates):
        return None

    return symbol_dates[exit_index]


def get_close_price(
    daily_data: Dict[str, Dict[str, Dict[str, Any]]],
    symbol: str,
    date_text: str,
) -> Optional[float]:
    price = safe_float(
        daily_data
        .get(symbol, {})
        .get(date_text, {})
        .get("close")
    )

    if price is None or price <= 0:
        return None

    return price


def calculate_symbol_forward_return(
    symbol: str,
    observation_date: date,
    horizon_days: int,
    daily_data: Dict[str, Dict[str, Dict[str, Any]]],
    symbol_date_index: Dict[str, List[str]],
    preferred_entry_price: Optional[float] = None,
) -> Dict[str, Any]:
    symbol = normalize_symbol(symbol) or ""

    symbol_dates = symbol_date_index.get(symbol, [])

    if not symbol_dates:
        return {
            "ok": False,
            "message": "缺少该股票历史价格",
            "symbol": symbol,
        }

    entry_date_text = closest_date_on_or_before(
        symbol_dates=symbol_dates,
        target_date=observation_date,
    )

    if not entry_date_text:
        return {
            "ok": False,
            "message": "找不到观察日前的 entry close",
            "symbol": symbol,
        }

    historical_entry_price = get_close_price(
        daily_data=daily_data,
        symbol=symbol,
        date_text=entry_date_text,
    )

    entry_price = preferred_entry_price or historical_entry_price

    if entry_price is None or entry_price <= 0:
        return {
            "ok": False,
            "message": "entry price 缺失",
            "symbol": symbol,
            "entry_date": entry_date_text,
        }

    exit_date_text = future_date_by_trading_horizon(
        symbol_dates=symbol_dates,
        entry_date_text=entry_date_text,
        horizon_days=horizon_days,
    )

    if not exit_date_text:
        return {
            "ok": False,
            "message": "未来交易日不足，暂不能完成该 horizon",
            "symbol": symbol,
            "entry_date": entry_date_text,
        }

    exit_price = get_close_price(
        daily_data=daily_data,
        symbol=symbol,
        date_text=exit_date_text,
    )

    if exit_price is None or exit_price <= 0:
        return {
            "ok": False,
            "message": "exit price 缺失",
            "symbol": symbol,
            "entry_date": entry_date_text,
            "exit_date": exit_date_text,
        }

    result_return_pct = (
        (exit_price - entry_price)
        / entry_price
        * 100
    )

    return {
        "ok": True,
        "symbol": symbol,
        "entry_date": entry_date_text,
        "exit_date": exit_date_text,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "return_pct": result_return_pct,
    }


def calculate_benchmark_return(
    benchmark_symbols: List[str],
    observation_date: date,
    horizon_days: int,
    daily_data: Dict[str, Dict[str, Dict[str, Any]]],
    symbol_date_index: Dict[str, List[str]],
) -> Dict[str, Any]:
    symbol_returns: Dict[str, float] = {}
    entry_prices = []
    exit_prices = []

    for symbol in benchmark_symbols:
        clean_symbol = normalize_symbol(symbol)

        if not clean_symbol:
            continue

        result = calculate_symbol_forward_return(
            symbol=clean_symbol,
            observation_date=observation_date,
            horizon_days=horizon_days,
            daily_data=daily_data,
            symbol_date_index=symbol_date_index,
            preferred_entry_price=None,
        )

        if not result.get("ok"):
            continue

        return_pct = round_number(result.get("return_pct"), 6)

        if return_pct is None:
            continue

        symbol_returns[clean_symbol] = return_pct

        if result.get("entry_price") is not None:
            entry_prices.append(safe_float(result.get("entry_price")))

        if result.get("exit_price") is not None:
            exit_prices.append(safe_float(result.get("exit_price")))

    if not symbol_returns:
        return {
            "ok": False,
            "message": "benchmark 价格不足",
            "benchmark_return_pct": None,
            "symbol_returns": {},
        }

    benchmark_return = sum(symbol_returns.values()) / len(symbol_returns)

    benchmark_entry_price = (
        sum(item for item in entry_prices if item is not None)
        / len([item for item in entry_prices if item is not None])
        if any(item is not None for item in entry_prices)
        else None
    )

    benchmark_exit_price = (
        sum(item for item in exit_prices if item is not None)
        / len([item for item in exit_prices if item is not None])
        if any(item is not None for item in exit_prices)
        else None
    )

    return {
        "ok": True,
        "message": "benchmark return 已计算",
        "benchmark_return_pct": benchmark_return,
        "benchmark_entry_price": benchmark_entry_price,
        "benchmark_exit_price": benchmark_exit_price,
        "symbol_returns": symbol_returns,
    }


def complete_observation_if_due(
    obs: Dict[str, Any],
    daily_data: Dict[str, Dict[str, Dict[str, Any]]],
    symbol_date_index: Dict[str, List[str]],
    config: ForwardTrackerConfig,
    reference_date: date,
) -> Dict[str, Any]:
    result = normalize_observation_dict(obs)

    if result.get("result_status") == "completed":
        return result

    due = parse_date(result.get("due_date"))

    if due is None:
        result["result_status"] = "invalid"
        result["result_message"] = "due_date 无法解析"
        return result

    if due > reference_date:
        result["result_status"] = "pending"
        result["result_message"] = "等待到期复盘"
        return result

    observation_date = parse_date(result.get("observation_date"))

    if observation_date is None:
        result["result_status"] = "invalid"
        result["result_message"] = "observation_date 无法解析"
        return result

    symbol = normalize_symbol(result.get("symbol"))

    if not symbol:
        result["result_status"] = "invalid"
        result["result_message"] = "symbol 无效"
        return result

    horizon_days = safe_int(result.get("horizon_days"), 0)

    if horizon_days <= 0:
        result["result_status"] = "invalid"
        result["result_message"] = "horizon_days 无效"
        return result

    forward_result = calculate_symbol_forward_return(
        symbol=symbol,
        observation_date=observation_date,
        horizon_days=horizon_days,
        daily_data=daily_data,
        symbol_date_index=symbol_date_index,
        preferred_entry_price=safe_float(result.get("entry_price")),
    )

    if not forward_result.get("ok"):
        result["result_status"] = "pending"
        result["result_message"] = forward_result.get(
            "message",
            "价格数据不足，等待后续历史数据补齐",
        )

        return result

    benchmark_result = calculate_benchmark_return(
        benchmark_symbols=as_array(result.get("benchmark_symbols")),
        observation_date=observation_date,
        horizon_days=horizon_days,
        daily_data=daily_data,
        symbol_date_index=symbol_date_index,
    )

    result_return_pct = round_number(
        forward_result.get("return_pct"),
        config.result_round_digits,
    )

    benchmark_return_pct = round_number(
        benchmark_result.get("benchmark_return_pct"),
        config.result_round_digits,
    )

    excess_return_pct = None

    if result_return_pct is not None and benchmark_return_pct is not None:
        excess_return_pct = round_number(
            result_return_pct - benchmark_return_pct,
            config.result_round_digits,
        )

    result["entry_price"] = round_number(
        forward_result.get("entry_price"),
        6,
    )

    result["exit_price"] = round_number(
        forward_result.get("exit_price"),
        6,
    )

    result["exit_date"] = forward_result.get("exit_date")
    result["result_return_pct"] = result_return_pct
    result["benchmark_return_pct"] = benchmark_return_pct
    result["excess_return_pct"] = excess_return_pct

    result["benchmark_entry_price"] = round_number(
        benchmark_result.get("benchmark_entry_price"),
        6,
    )

    result["benchmark_exit_price"] = round_number(
        benchmark_result.get("benchmark_exit_price"),
        6,
    )

    result["benchmark_symbol_returns"] = benchmark_result.get("symbol_returns", {})
    result["result_status"] = "completed"
    result["result_completed_at"] = utc_now().isoformat()

    if excess_return_pct is None:
        result["result_message"] = "已完成 forward return；benchmark 不足，暂未计算超额收益"
    else:
        result["result_message"] = "已完成 forward return 与 benchmark excess return"

    return result


def complete_due_observations_in_tasks(
    tasks: List[Dict[str, Any]],
    config: ForwardTrackerConfig,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    ref_date = reference_date or today_utc()

    loaded = load_daily_price_data(config)

    daily_data = loaded.get("daily_data", {}) if loaded.get("ok") else {}
    symbol_date_index = build_symbol_date_index(daily_data)

    completed_now = 0
    pending_due_count = 0

    for task in tasks:
        observations = []

        for obs in as_array(task.get("observations")):
            if not isinstance(obs, dict):
                continue

            before_status = obs.get("result_status")
            due = parse_date(obs.get("due_date"))
            was_due = due is not None and due <= ref_date

            updated = complete_observation_if_due(
                obs=obs,
                daily_data=daily_data,
                symbol_date_index=symbol_date_index,
                config=config,
                reference_date=ref_date,
            )

            if before_status != "completed" and updated.get("result_status") == "completed":
                completed_now += 1

            if was_due and updated.get("result_status") == "pending":
                pending_due_count += 1

            observations.append(updated)

        task["observations"] = observations

    return {
        "ok": loaded.get("ok", False),
        "message": loaded.get("message", "历史价格未加载"),
        "data_directory": loaded.get("data_directory", str(raw_bars_dir())),
        "price_file_count": loaded.get("file_count", 0),
        "parsed_price_file_count": loaded.get("parsed_file_count", 0),
        "price_row_count": loaded.get("row_count", 0),
        "price_symbol_count": loaded.get("symbol_count", 0),
        "completed_now": completed_now,
        "pending_due_count": pending_due_count,
        "reference_date": ref_date.isoformat(),
    }


def flatten_observation_dicts(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    observations: List[Dict[str, Any]] = []

    for task in tasks:
        for obs in as_array(task.get("observations")):
            if isinstance(obs, dict):
                observations.append(obs)

    return observations


def existing_observation_ids() -> set:
    payload = load_existing_latest()
    ids = set()

    for task in as_array(payload.get("tasks")):
        if not isinstance(task, dict):
            continue

        for obs in as_array(task.get("observations")):
            if isinstance(obs, dict) and obs.get("observation_id"):
                ids.add(obs["observation_id"])

    return ids


def remove_duplicate_observations(
    tasks: List[AlphaForwardTask]
) -> List[AlphaForwardTask]:
    seen = existing_observation_ids()
    local_seen = set()

    filtered_tasks: List[AlphaForwardTask] = []

    for task in tasks:
        filtered_observations = []

        for obs in task.observations:
            obs_id = obs.observation_id

            if obs_id in seen or obs_id in local_seen:
                continue

            local_seen.add(obs_id)
            filtered_observations.append(obs)

        if not filtered_observations:
            continue

        task.observations = filtered_observations
        filtered_tasks.append(task)

    return filtered_tasks


def build_summary(
    tasks: List[Dict[str, Any]],
    observations: List[Dict[str, Any]],
    config: ForwardTrackerConfig,
    completion_status: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    status_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    module_counts: Dict[str, int] = {}
    horizon_counts: Dict[str, int] = {}
    result_status_counts: Dict[str, int] = {}

    for task in tasks:
        task_status = clean_text(task.get("status"), "--")
        task_source = clean_text(task.get("source"), "--")
        task_module = clean_text(task.get("strategy_module"), "--")

        status_counts[task_status] = status_counts.get(task_status, 0) + 1
        source_counts[task_source] = source_counts.get(task_source, 0) + 1
        module_counts[task_module] = module_counts.get(task_module, 0) + 1

    for obs in observations:
        key = f"{obs.get('horizon_days')}D"
        horizon_counts[key] = horizon_counts.get(key, 0) + 1

        result_status = clean_text(obs.get("result_status"), "unknown")
        result_status_counts[result_status] = result_status_counts.get(result_status, 0) + 1

    unique_alpha_count = len({task.get("alpha_id") for task in tasks})
    unique_symbol_count = len({obs.get("symbol") for obs in observations})

    pending_count = sum(
        1
        for obs in observations
        if obs.get("result_status") == "pending"
    )

    completed_count = sum(
        1
        for obs in observations
        if obs.get("result_status") == "completed"
    )

    with_entry_price_count = sum(
        1
        for obs in observations
        if obs.get("entry_price") is not None
    )

    due_count = len(due_observations_from_payload(
        {
            "ok": True,
            "tasks": tasks,
        }
    ))

    completed_returns = [
        safe_float(obs.get("result_return_pct"))
        for obs in observations
        if obs.get("result_status") == "completed"
        and safe_float(obs.get("result_return_pct")) is not None
    ]

    completed_excess_returns = [
        safe_float(obs.get("excess_return_pct"))
        for obs in observations
        if obs.get("result_status") == "completed"
        and safe_float(obs.get("excess_return_pct")) is not None
    ]

    average_completed_return_pct = (
        sum(completed_returns) / len(completed_returns)
        if completed_returns
        else None
    )

    average_completed_excess_return_pct = (
        sum(completed_excess_returns) / len(completed_excess_returns)
        if completed_excess_returns
        else None
    )

    return {
        "task_count": len(tasks),
        "unique_alpha_count": unique_alpha_count,
        "unique_symbol_count": unique_symbol_count,
        "observation_count": len(observations),
        "pending_observation_count": pending_count,
        "completed_observation_count": completed_count,
        "due_observation_count": due_count,
        "with_entry_price_count": with_entry_price_count,
        "missing_entry_price_count": len(observations) - with_entry_price_count,
        "average_completed_return_pct": round_number(average_completed_return_pct, 4),
        "average_completed_excess_return_pct": round_number(average_completed_excess_return_pct, 4),
        "status_counts": status_counts,
        "source_counts": source_counts,
        "strategy_module_counts": module_counts,
        "horizon_counts": horizon_counts,
        "result_status_counts": result_status_counts,
        "horizons_days": config.horizons_days,
        "max_symbols_per_alpha": config.max_symbols_per_alpha,
        "completion_status": completion_status or {},
    }


def write_history_snapshot(snapshot: Dict[str, Any]) -> None:
    history_file = HISTORY_DIR / f"{today_utc().isoformat()}.jsonl"

    append_jsonl(
        history_file,
        {
            "written_at": utc_now().isoformat(),
            "module": snapshot.get("module"),
            "module_version": snapshot.get("module_version"),
            "summary": snapshot.get("summary", {}),
            "tasks": snapshot.get("tasks", []),
        },
    )


def build_alpha_forward_tracker_snapshot(
    write_file: bool = True,
    append_history: bool = True,
    deduplicate_against_latest: bool = False,
) -> Dict[str, Any]:
    config = ForwardTrackerConfig()

    existing_payload = load_existing_latest()
    new_tasks = build_alpha_forward_tasks(config)

    if deduplicate_against_latest:
        new_tasks = remove_duplicate_observations(new_tasks)

    merged_tasks = merge_existing_and_new_tasks(
        existing_payload=existing_payload,
        new_tasks=new_tasks,
    )

    completion_status = complete_due_observations_in_tasks(
        tasks=merged_tasks,
        config=config,
    )

    observations = flatten_observation_dicts(merged_tasks)

    summary = build_summary(
        tasks=merged_tasks,
        observations=observations,
        config=config,
        completion_status=completion_status,
    )

    snapshot = {
        "ok": True,
        "module": "alpha_forward_tracker",
        "module_version": MODULE_VERSION,
        "generated_at": utc_now().isoformat(),
        "message": "Alpha forward test 台账已生成并完成到期结果回填",
        "research_mode": "paper_forward_test_only",
        "config": asdict(config),
        "summary": summary,
        "tasks": merged_tasks,
        "notes": [
            "当前模块只建立纸面 forward test 观察台账，不执行真实交易。",
            "到期 observation 会读取本地历史分钟线聚合日线，计算真实 forward return。",
            "benchmark_return_pct 使用可用的 SPY / QQQ 平均收益；若 benchmark 数据不足，则只计算个股收益。",
            "如果未来交易日不足，observation 会保持 pending，等待后续历史数据补齐。",
            "Alpha forward test 通过后，才可进入策略模块评分和模拟持仓配置。",
        ],
    }

    if write_file:
        write_json_file(LATEST_FORWARD_FILE, snapshot)

    if append_history:
        write_history_snapshot(snapshot)

    return snapshot


def get_alpha_forward_tracker_latest() -> Dict[str, Any]:
    if not LATEST_FORWARD_FILE.exists():
        return {
            "ok": False,
            "module": "alpha_forward_tracker",
            "module_version": MODULE_VERSION,
            "message": "尚未生成 Alpha forward test 台账",
            "latest_file_exists": False,
            "latest_file": str(LATEST_FORWARD_FILE),
        }

    try:
        payload = json.loads(LATEST_FORWARD_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "module": "alpha_forward_tracker",
            "module_version": MODULE_VERSION,
            "message": "读取 Alpha forward test 台账失败",
            "detail": str(exc),
            "latest_file_exists": True,
            "latest_file": str(LATEST_FORWARD_FILE),
        }

    payload["latest_file_exists"] = True
    payload["latest_file"] = str(LATEST_FORWARD_FILE)

    return payload


def due_observations_from_payload(
    payload: Dict[str, Any],
    reference_date: Optional[date] = None,
) -> List[Dict[str, Any]]:
    ref_date = reference_date or today_utc()
    due_rows: List[Dict[str, Any]] = []

    for task in as_array(payload.get("tasks")):
        if not isinstance(task, dict):
            continue

        for obs in as_array(task.get("observations")):
            if not isinstance(obs, dict):
                continue

            due = parse_date(obs.get("due_date"))

            if due and due <= ref_date and obs.get("result_status") == "pending":
                due_rows.append(obs)

    return due_rows


def due_observations(reference_date: Optional[date] = None) -> List[Dict[str, Any]]:
    payload = get_alpha_forward_tracker_latest()

    if not payload.get("ok"):
        return []

    return due_observations_from_payload(
        payload=payload,
        reference_date=reference_date,
    )


def completed_observations(limit: int = 200) -> List[Dict[str, Any]]:
    payload = get_alpha_forward_tracker_latest()

    if not payload.get("ok"):
        return []

    rows = []

    for task in as_array(payload.get("tasks")):
        if not isinstance(task, dict):
            continue

        for obs in as_array(task.get("observations")):
            if not isinstance(obs, dict):
                continue

            if obs.get("result_status") == "completed":
                rows.append(obs)

    rows.sort(
        key=lambda item: clean_text(item.get("result_completed_at"), ""),
        reverse=True,
    )

    return rows[: max(1, limit)]


def print_alpha_forward_tracker_report(snapshot: Dict[str, Any]) -> None:
    summary = snapshot.get("summary", {})
    tasks = snapshot.get("tasks", [])

    print(f"alpha_forward_tracker module: {snapshot.get('module_version', MODULE_VERSION)}")
    print(f"generated_at: {snapshot.get('generated_at', '--')}")
    print(f"message: {snapshot.get('message', '--')}")
    print(f"task_count: {summary.get('task_count', 0)}")
    print(f"unique_alpha_count: {summary.get('unique_alpha_count', 0)}")
    print(f"unique_symbol_count: {summary.get('unique_symbol_count', 0)}")
    print(f"observation_count: {summary.get('observation_count', 0)}")
    print(f"pending_observation_count: {summary.get('pending_observation_count', 0)}")
    print(f"completed_observation_count: {summary.get('completed_observation_count', 0)}")
    print(f"due_observation_count: {summary.get('due_observation_count', 0)}")
    print(f"with_entry_price_count: {summary.get('with_entry_price_count', 0)}")
    print(f"missing_entry_price_count: {summary.get('missing_entry_price_count', 0)}")
    print(f"average_completed_return_pct: {summary.get('average_completed_return_pct')}")
    print(f"average_completed_excess_return_pct: {summary.get('average_completed_excess_return_pct')}")
    print(f"strategy_module_counts: {summary.get('strategy_module_counts', {})}")
    print(f"horizon_counts: {summary.get('horizon_counts', {})}")
    print(f"result_status_counts: {summary.get('result_status_counts', {})}")
    print(f"completion_status: {summary.get('completion_status', {})}")

    print("\nTop forward test tasks:")

    for task in tasks[:20]:
        print(
            f"- {task.get('alpha_id', '--')}: "
            f"{task.get('alpha_name', '--')} | "
            f"module={task.get('strategy_module', '--')} | "
            f"symbols={','.join(task.get('candidate_symbols', [])[:5])} | "
            f"obs={len(task.get('observations', []))}"
        )

    due = due_observations()
    completed = completed_observations(limit=20)

    print(f"\nDue observations today: {len(due)}")
    print(f"Completed observations: {len(completed)}")

    if completed:
        print("\nLatest completed observations:")

        for obs in completed[:10]:
            print(
                f"- {obs.get('alpha_id')} "
                f"{obs.get('symbol')} "
                f"{obs.get('horizon_days')}D "
                f"return={obs.get('result_return_pct')}% "
                f"excess={obs.get('excess_return_pct')}%"
            )


if __name__ == "__main__":
    result = build_alpha_forward_tracker_snapshot()
    print_alpha_forward_tracker_report(result)