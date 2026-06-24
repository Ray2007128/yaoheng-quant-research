"""
曜衡投研台 - 数据质量检查模块

目标：
1. 在 Alpha 回测、Beta 判断、模块相关性和模拟持仓配置之前，先判断历史数据是否可用。
2. 扫描 data/ 目录下可能存在的历史行情文件。
3. 对每个 symbol 输出覆盖率、缺失情况、异常价格、异常成交量、重复时间戳和可用性判断。
4. 生成 data/data_quality/data_quality_latest.json，供后续 alpha_backtest.py 和 portfolio_allocator.py 使用。

设计原则：
- 研究模拟使用，不执行真实交易。
- 不删除任何历史数据，只做只读扫描和质量评估。
- 不依赖 pandas，避免增加 Railway 依赖。
- 对不同格式文件保持宽容：csv / json / jsonl 均尝试读取。
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


MODULE_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

QUALITY_DIR = DATA_DIR / "data_quality"
LATEST_QUALITY_FILE = QUALITY_DIR / "data_quality_latest.json"

SUPPORTED_SUFFIXES = {".csv", ".json", ".jsonl"}


@dataclass
class DataQualityConfig:
    window_days: int = 180
    min_rows_for_backtest: int = 60
    min_coverage_ratio: float = 0.55
    min_unique_trading_days: int = 20
    max_bad_price_ratio: float = 0.02
    max_bad_volume_ratio: float = 0.05
    max_duplicate_timestamp_ratio: float = 0.03
    max_stale_days: int = 14
    max_files: int = 800
    max_rows_per_file: int = 20000


@dataclass
class SymbolQuality:
    symbol: str
    file_count: int
    row_count: int
    unique_timestamp_count: int
    duplicate_timestamp_count: int
    unique_trading_days: int
    first_timestamp: Optional[str]
    last_timestamp: Optional[str]
    data_age_days: Optional[float]
    coverage_ratio: float
    bad_price_count: int
    bad_price_ratio: float
    bad_volume_count: int
    bad_volume_ratio: float
    missing_close_count: int
    missing_volume_count: int
    extreme_return_count: int
    extreme_volume_count: int
    usable_for_backtest: bool
    usable_for_alpha_scoring: bool
    quality_score: float
    quality_grade: str
    warnings: List[str]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_output_dir() -> None:
    QUALITY_DIR.mkdir(parents=True, exist_ok=True)


def safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None

    if isinstance(value, bool):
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

    text = text.replace(".CSV", "").replace(".JSON", "").replace(".JSONL", "")

    allowed = []
    for char in text:
        if char.isalnum() or char in {".", "-", "_"}:
            allowed.append(char)

    clean = "".join(allowed).strip("._-")

    if not clean:
        return None

    return clean[:24]


def parse_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None

    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()

        if not text:
            return None

        if text.isdigit():
            try:
                raw = int(text)
                if raw > 10_000_000_000:
                    return datetime.fromtimestamp(raw / 1000, tz=timezone.utc)
                return datetime.fromtimestamp(raw, tz=timezone.utc)
            except Exception:
                return None

        normalized = text.replace("Z", "+00:00")

        if " " in normalized and "T" not in normalized:
            normalized = normalized.replace(" ", "T")

        try:
            dt = datetime.fromisoformat(normalized)
        except Exception:
            patterns = [
                "%Y-%m-%d",
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S",
                "%Y/%m/%d",
                "%Y/%m/%d %H:%M:%S",
            ]

            parsed = None
            for pattern in patterns:
                try:
                    parsed = datetime.strptime(text, pattern)
                    break
                except Exception:
                    continue

            if parsed is None:
                return None

            dt = parsed

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(timezone.utc)


def pick_first(row: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in row:
            return row.get(key)

    lower_map = {str(k).lower(): k for k in row.keys()}

    for key in keys:
        matched = lower_map.get(str(key).lower())
        if matched is not None:
            return row.get(matched)

    return None


def normalize_market_row(row: Dict[str, Any], fallback_symbol: Optional[str]) -> Optional[Dict[str, Any]]:
    symbol = normalize_symbol(
        pick_first(
            row,
            [
                "symbol",
                "ticker",
                "Symbol",
                "T",
            ],
        )
    ) or fallback_symbol

    if not symbol:
        return None

    timestamp = parse_datetime(
        pick_first(
            row,
            [
                "timestamp",
                "time",
                "datetime",
                "date",
                "t",
                "updated_at",
                "saved_at",
            ],
        )
    )

    close = safe_float(
        pick_first(
            row,
            [
                "close",
                "c",
                "price",
                "last",
                "latest_price",
            ],
        )
    )

    open_price = safe_float(
        pick_first(
            row,
            [
                "open",
                "o",
            ],
        )
    )

    high = safe_float(
        pick_first(
            row,
            [
                "high",
                "h",
            ],
        )
    )

    low = safe_float(
        pick_first(
            row,
            [
                "low",
                "l",
            ],
        )
    )

    volume = safe_float(
        pick_first(
            row,
            [
                "volume",
                "v",
                "vol",
            ],
        )
    )

    return {
        "symbol": symbol,
        "timestamp": timestamp,
        "close": close,
        "open": open_price,
        "high": high,
        "low": low,
        "volume": volume,
    }


def infer_symbol_from_path(path: Path) -> Optional[str]:
    stem = path.stem

    for token in [
        "_1min",
        "_1m",
        "_minute",
        "_minutes",
        "_daily",
        "_history",
        "_signals",
        "_snapshot",
    ]:
        stem = stem.replace(token, "")

    parts = stem.replace("-", "_").split("_")

    candidates = [
        part
        for part in parts
        if 1 <= len(part) <= 8 and any(char.isalpha() for char in part)
    ]

    if candidates:
        return normalize_symbol(candidates[0])

    return normalize_symbol(stem)


def discover_history_files(max_files: int) -> List[Path]:
    if not DATA_DIR.exists():
        return []

    preferred_keywords = [
        "history",
        "minute",
        "bar",
        "signal",
        "snapshot",
        "market",
    ]

    files: List[Path] = []

    for path in DATA_DIR.rglob("*"):
        if not path.is_file():
            continue

        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue

        path_text = str(path).lower()

        if "data_quality" in path_text:
            continue

        if "internal_alpha_library" in path_text:
            continue

        if "alpha_research" in path_text:
            continue

        score = 0
        for keyword in preferred_keywords:
            if keyword in path_text:
                score += 1

        files.append(path)

    files.sort(
        key=lambda item: (
            -sum(keyword in str(item).lower() for keyword in preferred_keywords),
            str(item),
        )
    )

    return files[:max_files]


def read_csv_rows(path: Path, limit: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                rows.append(dict(row))
                if len(rows) >= limit:
                    break
    except UnicodeDecodeError:
        with path.open("r", encoding="gbk", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                rows.append(dict(row))
                if len(rows) >= limit:
                    break
    except Exception:
        return []

    return rows


def flatten_json_payload(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if not isinstance(payload, dict):
        return []

    candidate_keys = [
        "rows",
        "bars",
        "data",
        "items",
        "history",
        "snapshots",
        "records",
    ]

    for key in candidate_keys:
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]

    if "symbol" in payload and any(key in payload for key in ["close", "price", "c"]):
        return [payload]

    return []


def read_json_rows(path: Path, limit: int) -> List[Dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []

    return flatten_json_payload(payload)[:limit]


def read_jsonl_rows(path: Path, limit: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue

                try:
                    item = json.loads(text)
                except Exception:
                    continue

                if isinstance(item, dict):
                    nested = flatten_json_payload(item)
                    if nested:
                        rows.extend(nested)
                    else:
                        rows.append(item)

                if len(rows) >= limit:
                    break
    except Exception:
        return []

    return rows[:limit]


def read_file_rows(path: Path, limit: int) -> List[Dict[str, Any]]:
    suffix = path.suffix.lower()

    if suffix == ".csv":
        return read_csv_rows(path, limit)

    if suffix == ".json":
        return read_json_rows(path, limit)

    if suffix == ".jsonl":
        return read_jsonl_rows(path, limit)

    return []


def group_rows_by_symbol(config: DataQualityConfig) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    symbol_rows: Dict[str, List[Dict[str, Any]]] = {}
    symbol_files: Dict[str, set] = {}

    files = discover_history_files(config.max_files)
    scanned_files = 0
    parsed_files = 0
    parsed_rows = 0

    window_start = utc_now() - timedelta(days=config.window_days)

    for path in files:
        scanned_files += 1
        fallback_symbol = infer_symbol_from_path(path)

        raw_rows = read_file_rows(path, config.max_rows_per_file)

        if not raw_rows:
            continue

        file_added = False

        for raw_row in raw_rows:
            row = normalize_market_row(raw_row, fallback_symbol)

            if not row:
                continue

            timestamp = row.get("timestamp")
            if timestamp and timestamp < window_start:
                continue

            symbol = row["symbol"]
            symbol_rows.setdefault(symbol, []).append(row)
            symbol_files.setdefault(symbol, set()).add(str(path.relative_to(BASE_DIR)))
            parsed_rows += 1
            file_added = True

        if file_added:
            parsed_files += 1

    meta = {
        "scanned_files": scanned_files,
        "parsed_files": parsed_files,
        "parsed_rows": parsed_rows,
        "symbol_files": {
            symbol: sorted(files)
            for symbol, files in symbol_files.items()
        },
    }

    return symbol_rows, meta


def expected_trading_days(window_days: int) -> int:
    return max(1, int(window_days * 5 / 7))


def compute_return_extremes(rows: List[Dict[str, Any]]) -> Tuple[int, List[float]]:
    dated_rows = [
        row for row in rows
        if row.get("timestamp") is not None and row.get("close") is not None
    ]

    dated_rows.sort(key=lambda item: item["timestamp"])

    returns: List[float] = []
    extreme_count = 0
    previous_close: Optional[float] = None

    for row in dated_rows:
        close = row.get("close")

        if close is None or close <= 0:
            continue

        if previous_close is not None and previous_close > 0:
            ret = close / previous_close - 1
            returns.append(ret)

            if abs(ret) > 0.35:
                extreme_count += 1

        previous_close = close

    return extreme_count, returns


def compute_volume_extremes(rows: List[Dict[str, Any]]) -> int:
    volumes = [
        row.get("volume")
        for row in rows
        if row.get("volume") is not None and row.get("volume") >= 0
    ]

    if len(volumes) < 20:
        return 0

    median_volume = statistics.median(volumes)

    if median_volume <= 0:
        return 0

    extreme_count = 0

    for volume in volumes:
        if volume > median_volume * 25:
            extreme_count += 1

    return extreme_count


def grade_quality(score: float) -> str:
    if score >= 85:
        return "A"

    if score >= 70:
        return "B"

    if score >= 55:
        return "C"

    if score >= 40:
        return "D"

    return "F"


def analyze_symbol_quality(
    symbol: str,
    rows: List[Dict[str, Any]],
    file_count: int,
    config: DataQualityConfig,
) -> SymbolQuality:
    row_count = len(rows)

    timestamps = [
        row.get("timestamp")
        for row in rows
        if row.get("timestamp") is not None
    ]

    unique_timestamps = set(timestamps)
    duplicate_timestamp_count = max(0, len(timestamps) - len(unique_timestamps))

    trading_days = {
        timestamp.date().isoformat()
        for timestamp in timestamps
    }

    first_timestamp = min(timestamps).isoformat() if timestamps else None
    last_timestamp_dt = max(timestamps) if timestamps else None
    last_timestamp = last_timestamp_dt.isoformat() if last_timestamp_dt else None

    data_age_days = None
    if last_timestamp_dt:
        data_age_days = max(0.0, (utc_now() - last_timestamp_dt).total_seconds() / 86400)

    expected_days = expected_trading_days(config.window_days)
    coverage_ratio = min(1.0, len(trading_days) / expected_days)

    missing_close_count = 0
    bad_price_count = 0
    missing_volume_count = 0
    bad_volume_count = 0

    for row in rows:
        close = row.get("close")
        high = row.get("high")
        low = row.get("low")
        volume = row.get("volume")

        if close is None:
            missing_close_count += 1
            bad_price_count += 1
        elif close <= 0:
            bad_price_count += 1

        if high is not None and high <= 0:
            bad_price_count += 1

        if low is not None and low <= 0:
            bad_price_count += 1

        if high is not None and low is not None and high < low:
            bad_price_count += 1

        if volume is None:
            missing_volume_count += 1
        elif volume < 0:
            bad_volume_count += 1

    extreme_return_count, returns = compute_return_extremes(rows)
    extreme_volume_count = compute_volume_extremes(rows)

    bad_price_count += extreme_return_count
    bad_volume_count += extreme_volume_count

    bad_price_ratio = bad_price_count / row_count if row_count else 1.0
    bad_volume_ratio = bad_volume_count / row_count if row_count else 1.0
    duplicate_timestamp_ratio = duplicate_timestamp_count / row_count if row_count else 1.0

    warnings: List[str] = []

    if row_count < config.min_rows_for_backtest:
        warnings.append(f"历史记录过少：{row_count} < {config.min_rows_for_backtest}")

    if len(trading_days) < config.min_unique_trading_days:
        warnings.append(f"有效交易日过少：{len(trading_days)} < {config.min_unique_trading_days}")

    if coverage_ratio < config.min_coverage_ratio:
        warnings.append(f"覆盖率偏低：{coverage_ratio:.2%}")

    if bad_price_ratio > config.max_bad_price_ratio:
        warnings.append(f"异常价格比例偏高：{bad_price_ratio:.2%}")

    if bad_volume_ratio > config.max_bad_volume_ratio:
        warnings.append(f"异常成交量比例偏高：{bad_volume_ratio:.2%}")

    if duplicate_timestamp_ratio > config.max_duplicate_timestamp_ratio:
        warnings.append(f"重复时间戳比例偏高：{duplicate_timestamp_ratio:.2%}")

    if data_age_days is None:
        warnings.append("缺少有效时间戳")
    elif data_age_days > config.max_stale_days:
        warnings.append(f"数据过旧：{data_age_days:.1f} 天未更新")

    quality_score = 100.0
    quality_score -= max(0.0, config.min_coverage_ratio - coverage_ratio) * 80
    quality_score -= bad_price_ratio * 250
    quality_score -= bad_volume_ratio * 120
    quality_score -= duplicate_timestamp_ratio * 100

    if row_count < config.min_rows_for_backtest:
        quality_score -= 20

    if len(trading_days) < config.min_unique_trading_days:
        quality_score -= 20

    if data_age_days is None:
        quality_score -= 15
    elif data_age_days > config.max_stale_days:
        quality_score -= min(25, (data_age_days - config.max_stale_days) * 2)

    quality_score = max(0.0, min(100.0, quality_score))

    usable_for_backtest = (
        row_count >= config.min_rows_for_backtest
        and len(trading_days) >= config.min_unique_trading_days
        and coverage_ratio >= config.min_coverage_ratio
        and bad_price_ratio <= config.max_bad_price_ratio
        and duplicate_timestamp_ratio <= config.max_duplicate_timestamp_ratio
    )

    usable_for_alpha_scoring = (
        row_count >= max(20, config.min_rows_for_backtest // 3)
        and bad_price_ratio <= config.max_bad_price_ratio * 2
        and data_age_days is not None
        and data_age_days <= config.max_stale_days * 2
    )

    return SymbolQuality(
        symbol=symbol,
        file_count=file_count,
        row_count=row_count,
        unique_timestamp_count=len(unique_timestamps),
        duplicate_timestamp_count=duplicate_timestamp_count,
        unique_trading_days=len(trading_days),
        first_timestamp=first_timestamp,
        last_timestamp=last_timestamp,
        data_age_days=round(data_age_days, 2) if data_age_days is not None else None,
        coverage_ratio=round(coverage_ratio, 4),
        bad_price_count=bad_price_count,
        bad_price_ratio=round(bad_price_ratio, 4),
        bad_volume_count=bad_volume_count,
        bad_volume_ratio=round(bad_volume_ratio, 4),
        missing_close_count=missing_close_count,
        missing_volume_count=missing_volume_count,
        extreme_return_count=extreme_return_count,
        extreme_volume_count=extreme_volume_count,
        usable_for_backtest=usable_for_backtest,
        usable_for_alpha_scoring=usable_for_alpha_scoring,
        quality_score=round(quality_score, 2),
        quality_grade=grade_quality(quality_score),
        warnings=warnings,
    )


def build_summary(rows: List[SymbolQuality], meta: Dict[str, Any], config: DataQualityConfig) -> Dict[str, Any]:
    total = len(rows)
    backtest_ready = sum(1 for row in rows if row.usable_for_backtest)
    alpha_ready = sum(1 for row in rows if row.usable_for_alpha_scoring)

    grade_counts: Dict[str, int] = {}
    for row in rows:
        grade_counts[row.quality_grade] = grade_counts.get(row.quality_grade, 0) + 1

    average_quality_score = (
        round(sum(row.quality_score for row in rows) / total, 2)
        if total
        else 0
    )

    average_coverage_ratio = (
        round(sum(row.coverage_ratio for row in rows) / total, 4)
        if total
        else 0
    )

    return {
        "symbol_count": total,
        "backtest_ready_count": backtest_ready,
        "alpha_scoring_ready_count": alpha_ready,
        "backtest_ready_ratio": round(backtest_ready / total, 4) if total else 0,
        "alpha_scoring_ready_ratio": round(alpha_ready / total, 4) if total else 0,
        "average_quality_score": average_quality_score,
        "average_coverage_ratio": average_coverage_ratio,
        "grade_counts": grade_counts,
        "scanned_files": meta.get("scanned_files", 0),
        "parsed_files": meta.get("parsed_files", 0),
        "parsed_rows": meta.get("parsed_rows", 0),
        "window_days": config.window_days,
        "min_rows_for_backtest": config.min_rows_for_backtest,
        "min_coverage_ratio": config.min_coverage_ratio,
    }


def build_data_quality_snapshot(
    window_days: int = 180,
    max_files: int = 800,
    max_rows_per_file: int = 20000,
    write_file: bool = True,
) -> Dict[str, Any]:
    config = DataQualityConfig(
        window_days=window_days,
        max_files=max_files,
        max_rows_per_file=max_rows_per_file,
    )

    symbol_rows, meta = group_rows_by_symbol(config)
    symbol_files = meta.get("symbol_files", {})

    quality_rows: List[SymbolQuality] = []

    for symbol, rows in sorted(symbol_rows.items()):
        quality = analyze_symbol_quality(
            symbol=symbol,
            rows=rows,
            file_count=len(symbol_files.get(symbol, [])),
            config=config,
        )

        quality_rows.append(quality)

    quality_rows.sort(
        key=lambda item: (
            not item.usable_for_backtest,
            -item.quality_score,
            item.symbol,
        )
    )

    summary = build_summary(quality_rows, meta, config)

    snapshot = {
        "ok": True,
        "module": "data_quality",
        "module_version": MODULE_VERSION,
        "generated_at": utc_now().isoformat(),
        "message": "数据质量扫描完成",
        "config": asdict(config),
        "summary": summary,
        "rows": [asdict(row) for row in quality_rows],
        "symbol_files": symbol_files,
    }

    if write_file:
        ensure_output_dir()
        LATEST_QUALITY_FILE.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return snapshot


def get_data_quality_latest() -> Dict[str, Any]:
    if not LATEST_QUALITY_FILE.exists():
        return {
            "ok": False,
            "module": "data_quality",
            "module_version": MODULE_VERSION,
            "message": "尚未生成数据质量快照",
            "latest_file_exists": False,
            "latest_file": str(LATEST_QUALITY_FILE),
        }

    try:
        payload = json.loads(LATEST_QUALITY_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "module": "data_quality",
            "module_version": MODULE_VERSION,
            "message": "读取数据质量快照失败",
            "detail": str(exc),
            "latest_file_exists": True,
            "latest_file": str(LATEST_QUALITY_FILE),
        }

    payload["latest_file_exists"] = True
    payload["latest_file"] = str(LATEST_QUALITY_FILE)

    return payload


def print_data_quality_report(snapshot: Dict[str, Any]) -> None:
    summary = snapshot.get("summary", {})
    rows = snapshot.get("rows", [])

    print(f"data_quality module: {snapshot.get('module_version', MODULE_VERSION)}")
    print(f"generated_at: {snapshot.get('generated_at', '--')}")
    print(f"symbol_count: {summary.get('symbol_count', 0)}")
    print(f"backtest_ready_count: {summary.get('backtest_ready_count', 0)}")
    print(f"alpha_scoring_ready_count: {summary.get('alpha_scoring_ready_count', 0)}")
    print(f"average_quality_score: {summary.get('average_quality_score', 0)}")
    print(f"average_coverage_ratio: {summary.get('average_coverage_ratio', 0)}")
    print(f"scanned_files: {summary.get('scanned_files', 0)}")
    print(f"parsed_files: {summary.get('parsed_files', 0)}")
    print(f"parsed_rows: {summary.get('parsed_rows', 0)}")

    print("\nTop usable symbols:")
    for row in rows[:20]:
        print(
            f"- {row.get('symbol', '--')}: "
            f"score={row.get('quality_score', '--')} "
            f"grade={row.get('quality_grade', '--')} "
            f"rows={row.get('row_count', 0)} "
            f"coverage={row.get('coverage_ratio', 0)} "
            f"backtest={row.get('usable_for_backtest', False)}"
        )


if __name__ == "__main__":
    result = build_data_quality_snapshot()
    print_data_quality_report(result)