"""
曜衡投研台 - Alpha Forward Test 跟踪模块

目标：
1. 在历史回测数据覆盖不足时，先建立 Alpha 的纸面前向验证台账。
2. 每天读取 alpha_idea_library.py 生成的候选 Alpha。
3. 对 can_forward_test_now=True 的 Alpha 生成观察任务。
4. 记录 Alpha 当前状态、推荐占位、检查周期、未来 1/5/20 日待复盘节点。
5. 后续接入 market snapshot / historical bars 后，再计算真实 forward return、相对 SPY/QQQ/主题的超额收益。

设计原则：
- 研究模拟使用，不执行真实交易。
- 不直接影响决策中心和模拟持仓。
- 不伪造收益；第一版只建立跟踪台账和待检查任务。
- 不依赖 pandas，避免新增 Railway 依赖。
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


MODULE_VERSION = "1.0.0"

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


@dataclass
class ForwardTrackerConfig:
    horizons_days: List[int] = field(default_factory=lambda: [1, 5, 20])
    max_alpha_ideas: int = 80
    max_symbols_per_alpha: int = 8
    min_priority: int = 60
    allow_needs_more_history: bool = True
    allow_external_only: bool = False
    default_benchmark_symbols: List[str] = field(default_factory=lambda: ["SPY", "QQQ"])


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
    result_return_pct: Optional[float] = None
    benchmark_return_pct: Optional[float] = None
    excess_return_pct: Optional[float] = None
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


def infer_candidate_symbols_for_alpha(alpha: Dict[str, Any], config: ForwardTrackerConfig) -> List[str]:
    explicit_symbols = []

    for key in ["symbols", "candidate_symbols", "universe", "tickers"]:
        value = alpha.get(key)

        if isinstance(value, list):
            explicit_symbols.extend(value)

        if isinstance(value, str):
            explicit_symbols.extend(value.replace("/", ",").replace(";", ",").split(","))

    normalized = []
    for value in explicit_symbols:
        symbol = normalize_symbol(value)

        if symbol and symbol not in normalized:
            normalized.append(symbol)

    if normalized:
        return normalized[:config.max_symbols_per_alpha]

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
        return selected[:config.max_symbols_per_alpha]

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
        return selected[:config.max_symbols_per_alpha]

    return ready_symbols[:config.max_symbols_per_alpha]


def should_track_alpha(alpha: Dict[str, Any], config: ForwardTrackerConfig) -> Tuple[bool, str]:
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
                    result_message=(
                        "等待到期复盘；第一版仅建立观察台账，"
                        "后续接入历史价格后计算 Alpha forward return"
                    ),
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


def remove_duplicate_observations(tasks: List[AlphaForwardTask]) -> List[AlphaForwardTask]:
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


def flatten_observations(tasks: List[AlphaForwardTask]) -> List[ForwardObservation]:
    observations: List[ForwardObservation] = []

    for task in tasks:
        observations.extend(task.observations)

    return observations


def build_summary(
    tasks: List[AlphaForwardTask],
    observations: List[ForwardObservation],
    config: ForwardTrackerConfig,
) -> Dict[str, Any]:
    status_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    module_counts: Dict[str, int] = {}
    horizon_counts: Dict[str, int] = {}

    for task in tasks:
        status_counts[task.status] = status_counts.get(task.status, 0) + 1
        source_counts[task.source] = source_counts.get(task.source, 0) + 1
        module_counts[task.strategy_module] = module_counts.get(task.strategy_module, 0) + 1

    for obs in observations:
        key = f"{obs.horizon_days}D"
        horizon_counts[key] = horizon_counts.get(key, 0) + 1

    unique_alpha_count = len({task.alpha_id for task in tasks})
    unique_symbol_count = len({obs.symbol for obs in observations})
    pending_count = sum(1 for obs in observations if obs.result_status == "pending")
    with_entry_price_count = sum(1 for obs in observations if obs.entry_price is not None)

    return {
        "task_count": len(tasks),
        "unique_alpha_count": unique_alpha_count,
        "unique_symbol_count": unique_symbol_count,
        "observation_count": len(observations),
        "pending_observation_count": pending_count,
        "with_entry_price_count": with_entry_price_count,
        "missing_entry_price_count": len(observations) - with_entry_price_count,
        "status_counts": status_counts,
        "source_counts": source_counts,
        "strategy_module_counts": module_counts,
        "horizon_counts": horizon_counts,
        "horizons_days": config.horizons_days,
        "max_symbols_per_alpha": config.max_symbols_per_alpha,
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

    tasks = build_alpha_forward_tasks(config)

    if deduplicate_against_latest:
        tasks = remove_duplicate_observations(tasks)

    observations = flatten_observations(tasks)
    summary = build_summary(tasks, observations, config)

    snapshot = {
        "ok": True,
        "module": "alpha_forward_tracker",
        "module_version": MODULE_VERSION,
        "generated_at": utc_now().isoformat(),
        "message": "Alpha forward test 观察台账已生成",
        "research_mode": "paper_forward_test_only",
        "config": asdict(config),
        "summary": summary,
        "tasks": [
            {
                **asdict(task),
                "observations": [
                    asdict(obs)
                    for obs in task.observations
                ],
            }
            for task in tasks
        ],
        "notes": [
            "当前模块只建立纸面 forward test 观察台账，不执行真实交易。",
            "entry_price 若为空，说明当前没有可读取的最新行情快照；后续接入 market snapshot 后会补齐。",
            "第一版不会伪造收益，等到 due_date 后再由后续版本读取历史价格计算 1/5/20 日表现。",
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


def due_observations(reference_date: Optional[date] = None) -> List[Dict[str, Any]]:
    payload = get_alpha_forward_tracker_latest()

    if not payload.get("ok"):
        return []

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


def print_alpha_forward_tracker_report(snapshot: Dict[str, Any]) -> None:
    summary = snapshot.get("summary", {})
    tasks = snapshot.get("tasks", [])

    print(f"alpha_forward_tracker module: {snapshot.get('module_version', MODULE_VERSION)}")
    print(f"generated_at: {snapshot.get('generated_at', '--')}")
    print(f"task_count: {summary.get('task_count', 0)}")
    print(f"unique_alpha_count: {summary.get('unique_alpha_count', 0)}")
    print(f"unique_symbol_count: {summary.get('unique_symbol_count', 0)}")
    print(f"observation_count: {summary.get('observation_count', 0)}")
    print(f"pending_observation_count: {summary.get('pending_observation_count', 0)}")
    print(f"with_entry_price_count: {summary.get('with_entry_price_count', 0)}")
    print(f"missing_entry_price_count: {summary.get('missing_entry_price_count', 0)}")
    print(f"strategy_module_counts: {summary.get('strategy_module_counts', {})}")
    print(f"horizon_counts: {summary.get('horizon_counts', {})}")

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
    print(f"\nDue observations today: {len(due)}")


if __name__ == "__main__":
    result = build_alpha_forward_tracker_snapshot()
    print_alpha_forward_tracker_report(result)