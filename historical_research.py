import copy
import datetime
import json
import math
import threading
import time
from pathlib import Path

import market_data

# ============================================================
# 曜衡 AI 投研台：历史研究指标模块
#
# 只读取 history_backfill.py 保存的 data/raw_bars/*.jsonl。
# 不修改 WebSocket，不触发补漏，不涉及真实交易。
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
RAW_BARS_DIR = BASE_DIR / "data" / "research_bars_v2"

SUPPORTED_WINDOWS = (30, 90, 180)
DEFAULT_WINDOW_DAYS = 90
DEFAULT_LIMIT = 100
MAX_LIMIT = 300
CACHE_TTL_SECONDS = 60
MIN_RESEARCH_COVERAGE_PCT = 70.0

# 研究榜单质量门槛。
# 这些门槛不会删除数据，只会阻止异常标的进入正式排名。
MIN_RESEARCH_PRICE = 1.0

MIN_RESEARCH_AVERAGE_DAILY_VOLUME = 100000

MAX_RESEARCH_ABS_PERIOD_RETURN_PCT = 80.0

MAX_RESEARCH_DRAWDOWN_PCT = 80.0
MAX_ABS_DAILY_RETURN_PCT = 100.0

# 覆盖进度面板参数
TARGET_COVERAGE_WINDOW_DAYS = 180
TARGET_COVERAGE_THRESHOLD_PCT = 90.0

research_lock = threading.Lock()
cache_lock = threading.Lock()
snapshot_cache = {}

coverage_cache_lock = threading.Lock()
coverage_cache = {
    "created_at": 0.0,
    "file_signature": None,
    "payload": None,
}

research_status = {
    "last_attempt": "--",
    "last_refresh": "--",
    "last_message": "尚未读取历史研究指标",
    "last_error": "--",
    "last_window_days": DEFAULT_WINDOW_DAYS,
    "last_symbol_count": 0,
    "last_row_count": 0,
    "last_file_count": 0,
}


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_timestamp(value):
    if value in (None, "", "--"):
        return None

    try:
        clean = str(value).strip()

        if clean.endswith("Z"):
            clean = clean[:-1] + "+00:00"

        parsed = datetime.datetime.fromisoformat(clean)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)

        return parsed.astimezone(datetime.timezone.utc)

    except Exception:
        return None


def safe_float(value, default=0.0):
    try:
        if value in (None, "", "--"):
            return default

        return float(value)

    except Exception:
        return default


def safe_int(value, default=0):
    try:
        if value in (None, "", "--"):
            return default

        return int(value)

    except Exception:
        return default


def average(values):
    clean = [
        safe_float(value)

        for value in values

        if value is not None
    ]

    return (
        sum(clean) / len(clean)

        if clean

        else 0.0
    )

def is_research_symbol_allowed(
    symbol
):
    clean_symbol = str(
        symbol
        or
        ""
    ).strip().upper()

    if not clean_symbol:
        return False

    # 常见美股特殊证券：
    # W / WS：warrant 权证
    # U：unit 单位证券
    # R：right 权利证券
    #
    # 仅过滤长度不少于 5 的代码，
    # 避免误删普通股票中本身以 W、U、R 结尾的短代码。
    if (
        len(
            clean_symbol
        )
        >=
        5

        and

        clean_symbol.endswith(
            (
                "WS",
                "W",
                "U",
                "R"
            )
        )
    ):
        return False

    return True

def unique_symbols(symbols):
    result = []
    seen = set()

    for symbol in symbols or []:
        clean = str(symbol).strip().upper()

        if (
            clean
            and
            clean not in seen
            and
            is_research_symbol_allowed(
                clean
            )
        ):
            result.append(clean)
            seen.add(clean)

    return result


def normalize_window_days(window_days):
    try:
        clean = int(window_days)

    except Exception:
        clean = DEFAULT_WINDOW_DAYS

    return (
        clean

        if clean in SUPPORTED_WINDOWS

        else DEFAULT_WINDOW_DAYS
    )


def normalize_limit(limit):
    try:
        clean = int(limit)

    except Exception:
        clean = DEFAULT_LIMIT

    return max(
        1,
        min(
            clean,
            MAX_LIMIT
        )
    )


def get_default_symbols():
    try:
        import universe_manager

        symbols = unique_symbols(
            universe_manager.get_scan_universe()
        )

        if symbols:
            return symbols

    except Exception:
        pass

    return unique_symbols(
        market_data.WATCHLIST
    )


def list_relevant_files(window_days):
    if not RAW_BARS_DIR.exists():
        return []

    end_date = utc_now().date()

    start_date = (
        end_date
        -
        datetime.timedelta(
            days=window_days
        )
    )

    result = []

    for path in sorted(
        RAW_BARS_DIR.glob(
            "*.jsonl"
        )
    ):
        try:
            file_date = (
                datetime.datetime
                .strptime(
                    path.stem,
                    "%Y-%m-%d"
                )
                .date()
            )

        except Exception:
            continue

        if (
            start_date
            <=
            file_date
            <=
            end_date
        ):
            result.append(
                path
            )

    return result


def build_file_signature(paths):
    signature = []

    for path in paths:
        try:
            stat = path.stat()

            signature.append(
                (
                    path.name,
                    stat.st_mtime_ns,
                    stat.st_size
                )
            )

        except Exception:
            signature.append(
                (
                    path.name,
                    0,
                    0
                )
            )

    return tuple(
        signature
    )


def update_daily_bucket(daily_data, row):
    symbol = str(
        row.get(
            "symbol",
            ""
        )
    ).strip().upper()

    timestamp = parse_timestamp(
        row.get(
            "timestamp"
        )
    )

    close_price = safe_float(
        row.get(
            "close"
        )
    )

    if (
        not symbol
        or
        timestamp is None
        or
        close_price <= 0
    ):
        return

    date_text = timestamp.strftime(
        "%Y-%m-%d"
    )

    symbol_days = daily_data.setdefault(
        symbol,
        {}
    )

    bucket = symbol_days.get(
        date_text
    )

    row_open = safe_float(
        row.get(
            "open"
        ),
        close_price
    )

    row_high = safe_float(
        row.get(
            "high"
        ),
        close_price
    )

    row_low = safe_float(
        row.get(
            "low"
        ),
        close_price
    )

    row_volume = safe_int(
        row.get(
            "volume"
        )
    )

    if bucket is None:
        symbol_days[
            date_text
        ] = {
            "date":
                date_text,

            "first_timestamp":
                timestamp,

            "last_timestamp":
                timestamp,

            "open":
                row_open,

            "high":
                row_high,

            "low":
                row_low,

            "close":
                close_price,

            "volume":
                row_volume,

            "minute_count":
                1,
        }

        return

    if (
        timestamp
        <
        bucket[
            "first_timestamp"
        ]
    ):
        bucket[
            "first_timestamp"
        ] = timestamp

        bucket[
            "open"
        ] = row_open

    if (
        timestamp
        >=
        bucket[
            "last_timestamp"
        ]
    ):
        bucket[
            "last_timestamp"
        ] = timestamp

        bucket[
            "close"
        ] = close_price

    bucket[
        "high"
    ] = max(
        bucket[
            "high"
        ],
        row_high
    )

    bucket[
        "low"
    ] = min(
        bucket[
            "low"
        ],
        row_low
    )

    bucket[
        "volume"
    ] += row_volume

    bucket[
        "minute_count"
    ] += 1


def load_daily_data(paths, symbols):
    selected = set(
        unique_symbols(
            symbols
        )
    )

    daily_data = {}

    total_minute_rows = 0

    for path in paths:
        try:
            with path.open(
                "r",
                encoding="utf-8"
            ) as file:
                for line in file:
                    try:
                        row = json.loads(
                            line
                        )

                    except Exception:
                        continue

                    symbol = str(
                        row.get(
                            "symbol",
                            ""
                        )
                    ).strip().upper()

                    if (
                        selected

                        and

                        symbol not in selected
                    ):
                        continue

                    total_minute_rows += 1

                    update_daily_bucket(
                        daily_data,
                        row
                    )

        except Exception:
            continue

    return (
        daily_data,
        total_minute_rows
    )


def filter_daily_data(
    daily_data,
    window_days
):
    end_date = utc_now().date()

    start_date = (
        end_date
        -
        datetime.timedelta(
            days=window_days
        )
    )

    result = {}

    for symbol, day_map in daily_data.items():
        selected_days = {}

        for date_text, bucket in day_map.items():
            try:
                day_date = (
                    datetime.datetime
                    .strptime(
                        date_text,
                        "%Y-%m-%d"
                    )
                    .date()
                )

            except Exception:
                continue

            if (
                start_date
                <=
                day_date
                <=
                end_date
            ):
                selected_days[
                    date_text
                ] = bucket

        if selected_days:
            result[
                symbol
            ] = selected_days

    return result


def calculate_pct_change(current_price, previous_price):
    current = safe_float(
        current_price
    )

    previous = safe_float(
        previous_price
    )

    return (
        (
            current
            -
            previous
        )
        /
        previous
        *
        100

        if previous > 0

        else 0.0
    )


def calculate_daily_returns(closes):
    result = []

    for index in range(
        1,
        len(
            closes
        )
    ):
        previous = safe_float(
            closes[
                index - 1
            ]
        )

        current = safe_float(
            closes[
                index
            ]
        )

        if previous > 0:
            result.append(
                (
                    current
                    -
                    previous
                )
                /
                previous
            )

    return result


def calculate_annualized_volatility_pct(daily_returns):
    if len(
        daily_returns
    ) < 2:
        return 0.0

    mean_return = average(
        daily_returns
    )

    variance = sum(
        (
            value
            -
            mean_return
        )
        **
        2

        for value in daily_returns
    )

    variance /= (
        len(
            daily_returns
        )
        -
        1
    )

    return (
        math.sqrt(
            max(
                variance,
                0.0
            )
        )
        *
        math.sqrt(
            252
        )
        *
        100
    )


def calculate_max_drawdown_pct(closes):
    peak = 0.0

    max_drawdown = 0.0

    for close_price in closes:
        price = safe_float(
            close_price
        )

        if price <= 0:
            continue

        peak = max(
            peak,
            price
        )

        max_drawdown = min(
            max_drawdown,
            (
                price
                -
                peak
            )
            /
            peak
            *
            100
        )

    return abs(
        max_drawdown
    )


def calculate_recent_volume_ratio(daily_volumes):
    if len(
        daily_volumes
    ) < 2:
        return 1.0

    recent_count = min(
        5,
        len(
            daily_volumes
        )
    )

    recent_values = daily_volumes[
        -recent_count:
    ]

    baseline_values = daily_volumes[
        :-recent_count
    ][
        -20:
    ]

    baseline_average = average(
        baseline_values
    )

    return (
        average(
            recent_values
        )
        /
        baseline_average

        if baseline_average > 0

        else 1.0
    )


def calculate_sma(values, window):
    return (
        average(
            values[
                -min(
                    window,
                    len(
                        values
                    )
                ):
            ]
        )

        if values

        else 0.0
    )


def classify_trend(
    period_return_pct,
    last_close,
    sma_20,
    sma_60
):
    if (
        period_return_pct >= 12

        and

        last_close >= sma_20 >= sma_60
    ):
        return "强势上行"

    if (
        period_return_pct >= 4

        and

        last_close >= sma_20
    ):
        return "温和上行"

    if (
        period_return_pct <= -12

        and

        last_close <= sma_20 <= sma_60
    ):
        return "弱势下行"

    if (
        period_return_pct <= -4

        and

        last_close <= sma_20
    ):
        return "温和下行"

    return "区间震荡"


def build_symbol_metrics(
    symbol,
    day_map,
    window_days
):
    days = sorted(
        day_map.values(),
        key=lambda item:
            item[
                "date"
            ]
    )

    if not days:
        return None

    closes = [
        safe_float(
            item[
                "close"
            ]
        )

        for item in days
    ]

    highs = [
        safe_float(
            item[
                "high"
            ]
        )

        for item in days
    ]

    lows = [
        safe_float(
            item[
                "low"
            ]
        )

        for item in days
    ]

    volumes = [
        safe_int(
            item[
                "volume"
            ]
        )

        for item in days
    ]

    first_close = closes[
        0
    ]

    last_close = closes[
        -1
    ]

    period_return_pct = calculate_pct_change(
        last_close,
        first_close
    )

    daily_returns = (
        calculate_daily_returns(
            closes
        )
    )

    max_abs_daily_return_pct = round(
        max(
            (
                abs(
                    value
                )
                *
                100

                for value in daily_returns
            ),

            default=
                0.0
        ),

        2
    )

    has_abnormal_jump = (
        max_abs_daily_return_pct
        >
        MAX_ABS_DAILY_RETURN_PCT
    )

    sma_20 = calculate_sma(
        closes,
        20
    )

    sma_60 = calculate_sma(
        closes,
        60
    )

    expected_days = max(
        1,
        round(
            window_days
            *
            5
            /
            7
        )
    )

    coverage_pct = round(
        min(
            100.0,
            len(days)
            /
            expected_days
            *
            100
        ),
        1
    )

    period_low = (
        min(
            lows
        )
        if lows
        else 0.0
    )

    average_daily_volume = (
        average(
            volumes
        )
    )

    max_drawdown_pct = (
        calculate_max_drawdown_pct(
            closes
        )
    )

    coverage_enough = (
        coverage_pct
        >=
        MIN_RESEARCH_COVERAGE_PCT
    )

    price_enough = (
        period_low
        >=
        MIN_RESEARCH_PRICE
    )

    volume_enough = (
        average_daily_volume
        >=
        MIN_RESEARCH_AVERAGE_DAILY_VOLUME
    )

    period_return_reasonable = (
        abs(
            period_return_pct
        )
        <=
        MAX_RESEARCH_ABS_PERIOD_RETURN_PCT
    )

    drawdown_reasonable = (
        max_drawdown_pct
        <=
        MAX_RESEARCH_DRAWDOWN_PCT
    )

    research_quality_enough = (
        price_enough
        and
        volume_enough
        and
        period_return_reasonable
        and
        drawdown_reasonable
    )

    rankable = (
        coverage_enough
        and
        not has_abnormal_jump
        and
        research_quality_enough
    )

    if (
        has_abnormal_jump
        or
        not research_quality_enough
    ):
        quality_status = (
            "待复核"
        )

    elif not coverage_enough:
        quality_status = (
            "数据不足"
        )

    else:
        quality_status = (
            "可用"
        )

    if rankable:
        trend = (
            classify_trend(
                period_return_pct,
                last_close,
                sma_20,
                sma_60
            )
        )

    elif (
        has_abnormal_jump
        or
        not research_quality_enough
    ):
        trend = (
            "待复核"
        )

    else:
        trend = (
            "数据不足"
        )

    return {
        "symbol":
            symbol,

        "window_days":
            window_days,

        "trading_days":
            len(
                days
            ),

        "minute_rows":
            sum(
                safe_int(
                    item[
                        "minute_count"
                    ]
                )

                for item in days
            ),
              
        "coverage_pct":
            coverage_pct,

        "quality_status":
            quality_status,

        "rankable":
            rankable,

        "max_abs_daily_return_pct":
            max_abs_daily_return_pct,

        "has_abnormal_jump":
            has_abnormal_jump,

        "first_date":
            days[
                0
            ][
                "date"
            ],

        "last_date":
            days[
                -1
            ][
                "date"
            ],

        "first_close":
            round(
                first_close,
                4
            ),

        "last_close":
            round(
                last_close,
                4
            ),

        "period_return_pct":
            round(
                period_return_pct,
                2
            ),

        "max_drawdown_pct":
            round(
                calculate_max_drawdown_pct(
                    closes
                ),
                2
            ),

        "annualized_volatility_pct":
            round(
                calculate_annualized_volatility_pct(
                    calculate_daily_returns(
                        closes
                    )
                ),
                2
            ),

        "period_high":
            round(
                max(
                    highs
                ),
                4
            ),

        "period_low":
            round(
                min(
                    lows
                ),
                4
            ),

        "average_daily_volume":
            round(
                average(
                    volumes
                )
            ),

        "recent_volume_ratio":
            round(
                calculate_recent_volume_ratio(
                    volumes
                ),
                2
            ),

        "sma_20":
            round(
                sma_20,
                4
            ),

        "sma_60":
            round(
                sma_60,
                4
            ),

        "trend":
            trend,
    }


def build_summary(
    rows,
    window_days,
    file_count,
    total_minute_rows
):
    average_coverage = average(
        [
            item[
                "coverage_pct"
            ]

            for item in rows
        ]
    )

    return {
        "window_days":
            window_days,

        "file_count":
            file_count,

        "total_minute_rows":
            total_minute_rows,
        
        
        "symbol_count":
            len(
                rows
            ),

                "usable_count":
            sum(
                item.get(
                    "quality_status"
                )
                ==
                "可用"

                for item in rows
            ),

        "insufficient_data_count":
            sum(
                item.get(
                    "quality_status"
                )
                ==
                "数据不足"

                for item in rows
            ),

        "review_required_count":
            sum(
                item.get(
                    "quality_status"
                )
                ==
                "待复核"

                for item in rows
            ),

        "abnormal_jump_count":
            sum(
                bool(
                    item.get(
                        "has_abnormal_jump",
                        False
                    )
                )

                for item in rows
            ),
        
        "positive_count":
            sum(
                item[
                    "period_return_pct"
                ]
                >
                0

                for item in rows
            ),

        "negative_count":
            sum(
                item[
                    "period_return_pct"
                ]
                <
                0

                for item in rows
            ),

        "high_volatility_count":
            sum(
                item[
                    "annualized_volatility_pct"
                ]
                >=
                45

                for item in rows
            ),

        "low_coverage_count":
            sum(
                item[
                    "coverage_pct"
                ]
                <
                70

                for item in rows
            ),

        "average_coverage_pct":
            round(
                average_coverage,
                1
            ),
    }


def get_cached_snapshot(
    cache_key,
    file_signature
):
    with cache_lock:
        cached = snapshot_cache.get(
            cache_key
        )

        if (
            not cached

            or

            cached[
                "file_signature"
            ]
            !=
            file_signature
        ):
            return None

        if (
            time.time()
            -
            cached[
                "created_at"
            ]
            >
            CACHE_TTL_SECONDS
        ):
            return None

        return copy.deepcopy(
            cached[
                "payload"
            ]
        )


def save_cached_snapshot(
    cache_key,
    file_signature,
    payload
):
    with cache_lock:
        snapshot_cache[
            cache_key
        ] = {
            "created_at":
                time.time(),

            "file_signature":
                file_signature,

            "payload":
                copy.deepcopy(
                    payload
                ),
        }


def get_historical_research_snapshot(
    window_days=DEFAULT_WINDOW_DAYS,
    symbols=None,
    limit=DEFAULT_LIMIT
):
    clean_window_days = normalize_window_days(
        window_days
    )

    clean_limit = normalize_limit(
        limit
    )

    selected_symbols = unique_symbols(
        symbols

        if symbols is not None

        else get_default_symbols()
    )[
        :clean_limit
    ]

    paths = list_relevant_files(
        clean_window_days
    )

    file_signature = build_file_signature(
        paths
    )

    cache_key = (
        clean_window_days,
        tuple(
            selected_symbols
        ),
        clean_limit
    )

    cached = get_cached_snapshot(
        cache_key,
        file_signature
    )

    if cached is not None:
        return cached

    if not research_lock.acquire(
        blocking=False
    ):
        return {
            "ok":
                False,

            "message":
                "历史研究指标正在计算，请稍后再试",

            "window_days":
                clean_window_days,

            "summary":
                {},

            "rows":
                [],
        }

    research_status[
        "last_attempt"
    ] = now_text()

    try:
        (
            daily_data,
            total_minute_rows
        ) = load_daily_data(
            paths,
            selected_symbols
        )

        rows = []

        for symbol in selected_symbols:
            metrics = build_symbol_metrics(
                symbol,
                daily_data.get(
                    symbol,
                    {}
                ),
                clean_window_days
            )

            if metrics is not None:
                rows.append(
                    metrics
                )

        rows.sort(
            key=lambda item: (
                bool(
                    item.get(
                        "rankable",
                        False
                    )
                ),

                abs(
                    safe_float(
                        item.get(
                            "period_return_pct"
                        )
                    )
                )
            ),

            reverse=True
        )

        summary = build_summary(
            rows,
            clean_window_days,
            len(
                paths
            ),
            total_minute_rows
        )

        research_status.update({
            "last_refresh":
                now_text(),

            "last_message": (
                f"历史研究指标计算完成，"
                f"窗口 {clean_window_days} 天，"
                f"读取 {len(paths)} 个文件，"
                f"生成 {len(rows)} 只股票指标"
            ),

            "last_error":
                "--",

            "last_window_days":
                clean_window_days,

            "last_symbol_count":
                len(
                    selected_symbols
                ),

            "last_row_count":
                len(
                    rows
                ),

            "last_file_count":
                len(
                    paths
                ),
        })

        payload = {
            "ok":
                True,

            "message":
                research_status[
                    "last_message"
                ],

            "window_days":
                clean_window_days,

            "supported_windows":
                list(
                    SUPPORTED_WINDOWS
                ),

            "summary":
                summary,

            "rows":
                rows,
        }

        save_cached_snapshot(
            cache_key,
            file_signature,
            payload
        )

        return payload

    except Exception as exc:
        research_status[
            "last_error"
        ] = repr(
            exc
        )

        research_status[
            "last_message"
        ] = (
            "历史研究指标计算异常"
        )

        return {
            "ok":
                False,

            "message":
                research_status[
                    "last_message"
                ],

            "detail":
                research_status[
                    "last_error"
                ],

            "window_days":
                clean_window_days,

            "summary":
                {},

            "rows":
                [],
        }

    finally:
        research_lock.release()


def get_file_date_bounds(
    paths
):
    dates = []

    for path in paths:
        try:
            dates.append(
                datetime.datetime
                .strptime(
                    path.stem,
                    "%Y-%m-%d"
                )
                .date()
            )

        except Exception:
            continue

    if not dates:
        return (
            None,
            None
        )

    return (
        min(
            dates
        ),
        max(
            dates
        )
    )


def calculate_window_coverage(
    daily_data,
    selected_symbols,
    window_days
):
    filtered = filter_daily_data(
        daily_data,
        window_days
    )

    expected_days = max(
        1,
        round(
            window_days
            *
            5
            /
            7
        )
    )

    coverage_values = []

    symbols_with_data = 0

    for symbol in selected_symbols:
        day_map = filtered.get(
            symbol,
            {}
        )

        trading_days = len(
            day_map
        )

        if trading_days > 0:
            symbols_with_data += 1

        coverage_values.append(
            min(
                100.0,
                trading_days
                /
                expected_days
                *
                100
            )
        )

    average_coverage = average(
        coverage_values
    )

    return {
        "window_days":
            window_days,

        "expected_trading_days":
            expected_days,

        "average_coverage_pct":
            round(
                average_coverage,
                1
            ),

        "symbols_with_data_count":
            symbols_with_data,

        "symbol_count":
            len(
                selected_symbols
            ),

        "target_reached_symbol_count":
            sum(
                value
                >=
                TARGET_COVERAGE_THRESHOLD_PCT

                for value in coverage_values
            ),

        "insufficient_coverage_symbol_count":
            sum(
                value
                <
                TARGET_COVERAGE_THRESHOLD_PCT

                for value in coverage_values
            ),
    }


def build_coverage_progress():
    selected_symbols = unique_symbols(
        get_default_symbols()
    )[
        :DEFAULT_LIMIT
    ]

    paths = list_relevant_files(
        TARGET_COVERAGE_WINDOW_DAYS
    )

    file_signature = build_file_signature(
        paths
    )

    with coverage_cache_lock:
        cached_payload = coverage_cache.get(
            "payload"
        )

        if (
            cached_payload is not None

            and

            coverage_cache.get(
                "file_signature"
            )
            ==
            file_signature

            and

            time.time()
            -
            safe_float(
                coverage_cache.get(
                    "created_at"
                )
            )
            <=
            CACHE_TTL_SECONDS
        ):
            return copy.deepcopy(
                cached_payload
            )

    (
        daily_data,
        total_minute_rows
    ) = load_daily_data(
        paths,
        selected_symbols
    )

    earliest_date, latest_date = (
        get_file_date_bounds(
            paths
        )
    )

    if (
        earliest_date is not None

        and

        latest_date is not None
    ):
        covered_calendar_days = (
            latest_date
            -
            earliest_date
        ).days + 1

    else:
        covered_calendar_days = 0

    date_span_progress_pct = round(
        min(
            100.0,
            covered_calendar_days
            /
            TARGET_COVERAGE_WINDOW_DAYS
            *
            100
        ),
        1
    )

    window_progress = {
        str(
            window_days
        ):
            calculate_window_coverage(
                daily_data,
                selected_symbols,
                window_days
            )

        for window_days in SUPPORTED_WINDOWS
    }

    target_summary = window_progress[
        str(
            TARGET_COVERAGE_WINDOW_DAYS
        )
    ]

    today = utc_now().date()

    if earliest_date is None:
        next_backfill_direction = (
            "尚无本地历史分钟线，下一轮应先补最近数据"
        )

    elif (
        latest_date is None

        or

        latest_date
        <
        today
        -
        datetime.timedelta(
            days=1
        )
    ):
        next_backfill_direction = (
            "优先补齐最近缺口"
        )

    elif (
        covered_calendar_days
        <
        TARGET_COVERAGE_WINDOW_DAYS
    ):
        next_backfill_direction = (
            "继续向更早日期扩展历史分钟线"
        )

    else:
        next_backfill_direction = (
            "目标日期跨度已覆盖，继续检查分股票缺口"
        )

    payload = {
        "target_window_days":
            TARGET_COVERAGE_WINDOW_DAYS,

        "target_threshold_pct":
            TARGET_COVERAGE_THRESHOLD_PCT,

        "data_directory":
            str(
                RAW_BARS_DIR
            ),

        "file_count":
            len(
                paths
            ),

        "total_minute_rows":
            total_minute_rows,

        "earliest_local_date":
            (
                earliest_date.isoformat()

                if earliest_date is not None

                else "--"
            ),

        "latest_local_date":
            (
                latest_date.isoformat()

                if latest_date is not None

                else "--"
            ),

        "covered_calendar_days":
            covered_calendar_days,

        "date_span_progress_pct":
            date_span_progress_pct,

        "overall_progress_pct":
            target_summary[
                "average_coverage_pct"
            ],

        "symbol_universe_count":
            len(
                selected_symbols
            ),

        "symbols_with_data_count":
            target_summary[
                "symbols_with_data_count"
            ],

        "target_reached_symbol_count":
            target_summary[
                "target_reached_symbol_count"
            ],

        "insufficient_coverage_symbol_count":
            target_summary[
                "insufficient_coverage_symbol_count"
            ],

        "next_backfill_direction":
            next_backfill_direction,

        "windows":
            window_progress,

        "generated_at":
            now_text(),
    }

    with coverage_cache_lock:
        coverage_cache[
            "created_at"
        ] = time.time()

        coverage_cache[
            "file_signature"
        ] = file_signature

        coverage_cache[
            "payload"
        ] = copy.deepcopy(
            payload
        )

    return payload


def get_research_status():
    try:
        coverage = build_coverage_progress()

        return {
            "ok":
                True,

            "status": {
                "data_directory":
                    str(
                        RAW_BARS_DIR
                    ),

                "data_directory_exists":
                    RAW_BARS_DIR.exists(),

                "supported_windows":
                    list(
                        SUPPORTED_WINDOWS
                    ),

                "default_window_days":
                    DEFAULT_WINDOW_DAYS,

                "cache_ttl_seconds":
                    CACHE_TTL_SECONDS,

                **research_status,
            },

            "coverage":
                coverage,
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "读取历史覆盖进度失败",

            "detail":
                repr(
                    exc
                ),

            "status": {
                "data_directory":
                    str(
                        RAW_BARS_DIR
                    ),

                "data_directory_exists":
                    RAW_BARS_DIR.exists(),

                "supported_windows":
                    list(
                        SUPPORTED_WINDOWS
                    ),

                "default_window_days":
                    DEFAULT_WINDOW_DAYS,

                "cache_ttl_seconds":
                    CACHE_TTL_SECONDS,

                **research_status,
            },
        }


if __name__ == "__main__":
    print(
        json.dumps(
            get_historical_research_snapshot(),
            ensure_ascii=False,
            indent=2
        )
    )
