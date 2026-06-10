import copy
import datetime
import json
import os
import threading
import time

from pathlib import Path

import requests

import market_data


# ============================================================
# 曜衡 AI 投研台
# 历史分钟线自动补漏模块 v2
#
# 功能：
# 1. 从 Alpaca 拉取缺失的 1 分钟 K 线
# 2. 将原始分钟线保存到 data/raw_bars/
# 3. 按 symbol + timestamp 自动去重
# 4. 优先修补最近缺口，再逐轮向前扩展至 180 天
# 5. 每次只处理有限时间分段，避免 Railway 单次任务过重
# 6. 保留原有对外函数，兼容 main.py 与 Dashboard
#
# 当前仅用于研究与模拟分析，不涉及真实交易。
# ============================================================


# ============================================================
# 项目目录
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

DATA_DIR = (
    BASE_DIR
    / "data"
)

RAW_BARS_DIR = (
    DATA_DIR
    / "research_bars_v2"
)

STATE_FILE = (
    DATA_DIR
    / "history_backfill_state_v2.json"
)


# ============================================================
# Alpaca 历史行情接口
# ============================================================

HISTORICAL_BARS_URL = (
    "https://data.alpaca.markets"
    "/v2/stocks/bars"
)


# ============================================================
# 环境变量工具
# ============================================================

def env_int(
    name,
    default
):
    try:
        return int(
            os.getenv(
                name,
                str(
                    default
                )
            )
        )

    except Exception:
        return default


def env_float(
    name,
    default
):
    try:
        return float(
            os.getenv(
                name,
                str(
                    default
                )
            )
        )

    except Exception:
        return default


# ============================================================
# 参数设置
#
# 可在 Railway Variables 中覆盖，不需要修改代码。
# ============================================================

# 没有任何本地历史时，先补最近多少天，确保页面尽快可用。
DEFAULT_INITIAL_LOOKBACK_DAYS = env_int(
    "HISTORY_INITIAL_LOOKBACK_DAYS",
    5
)

# 历史研究最长目标窗口。
TARGET_HISTORY_DAYS = env_int(
    "HISTORY_TARGET_DAYS",
    180
)

# 兼容旧变量名：单次补漏允许追溯的最长总范围。
MAX_BACKFILL_DAYS = TARGET_HISTORY_DAYS

# 默认模式下，每次向更早时间扩展多少天。
BACKWARD_CHUNK_DAYS = env_int(
    "HISTORY_BACKWARD_CHUNK_DAYS",
    5
)

# 默认模式下，如果最近数据存在缺口，每次向最新方向推进多少天。
FORWARD_CHUNK_DAYS = env_int(
    "HISTORY_FORWARD_CHUNK_DAYS",
    3
)

# 显式指定长区间时，按多少天拆分请求。
REQUEST_WINDOW_DAYS = env_int(
    "HISTORY_REQUEST_WINDOW_DAYS",
    5
)

# 避免刚写入数据后反复请求几分钟级微小缺口。
MIN_FORWARD_GAP_MINUTES = env_int(
    "HISTORY_MIN_FORWARD_GAP_MINUTES",
    5
)

# 每批最多向 Alpaca 提交多少只股票。
SYMBOL_BATCH_SIZE = env_int(
    "HISTORY_SYMBOL_BATCH_SIZE",
    20
)

# Alpaca 单页最多返回多少条分钟线。
PAGE_LIMIT = env_int(
    "HISTORY_PAGE_LIMIT",
    10000
)

# HTTP 请求超时。
REQUEST_TIMEOUT_SECONDS = env_int(
    "HISTORY_REQUEST_TIMEOUT_SECONDS",
    30
)

# 请求之间短暂停顿，降低突发请求压力。
REQUEST_PAUSE_SECONDS = env_float(
    "HISTORY_REQUEST_PAUSE_SECONDS",
    0.15
)

# 分钟线周期。
TIMEFRAME = "1Min"

# 行情来源。
FEED = "iex"

# 复权方式。
ADJUSTMENT = "all"


# ============================================================
# 全局状态
# ============================================================

backfill_lock = threading.Lock()

backfill_running = False

backfill_last_attempt = "--"

backfill_last_success = "--"

backfill_last_message = (
    "尚未执行历史分钟线补漏"
)

backfill_last_error = "--"

backfill_last_start = "--"

backfill_last_end = "--"

backfill_last_symbol_count = 0

backfill_last_fetched_rows = 0

backfill_last_saved_rows = 0

backfill_last_files_updated = 0

backfill_last_mode = "--"

backfill_last_window_count = 0

backfill_oldest_local_timestamp = "--"

backfill_latest_local_timestamp = "--"


# ============================================================
# 时间工具
# ============================================================

def utc_now():
    return datetime.datetime.now(
        datetime.timezone.utc
    )


def now_text():
    return datetime.datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def utc_text(
    value
):
    if value is None:
        return "--"

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=datetime.timezone.utc
        )

    return (
        value
        .astimezone(
            datetime.timezone.utc
        )
        .isoformat()
        .replace(
            "+00:00",
            "Z"
        )
    )


def parse_timestamp(
    value
):
    if value in [
        None,
        "",
        "--"
    ]:
        return None

    try:
        clean_value = str(
            value
        ).strip()

        if clean_value.endswith(
            "Z"
        ):
            clean_value = (
                clean_value[:-1]
                + "+00:00"
            )

        result = (
            datetime.datetime
            .fromisoformat(
                clean_value
            )
        )

        if result.tzinfo is None:
            result = result.replace(
                tzinfo=datetime.timezone.utc
            )

        return result.astimezone(
            datetime.timezone.utc
        )

    except Exception:
        return None


def date_text_from_timestamp(
    value
):
    parsed = parse_timestamp(
        value
    )

    if parsed is None:
        return "unknown-date"

    return parsed.strftime(
        "%Y-%m-%d"
    )


def normalize_utc_datetime(
    value,
    fallback=None
):
    if value is None:
        return fallback

    if isinstance(
        value,
        str
    ):
        parsed = parse_timestamp(
            value
        )

        return parsed or fallback

    if not isinstance(
        value,
        datetime.datetime
    ):
        return fallback

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=datetime.timezone.utc
        )

    return value.astimezone(
        datetime.timezone.utc
    )


# ============================================================
# 文件工具
# ============================================================

def ensure_directories():
    DATA_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    RAW_BARS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


def read_json_file(
    path,
    default=None
):
    if default is None:
        default = {}

    try:
        if not path.exists():
            return copy.deepcopy(
                default
            )

        with path.open(
            "r",
            encoding="utf-8"
        ) as file:
            return json.load(
                file
            )

    except Exception:
        return copy.deepcopy(
            default
        )


def write_json_file(
    path,
    data
):
    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = (
        path.parent
        / (
            path.name
            + ".tmp"
        )
    )

    with temporary_path.open(
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2
        )

    temporary_path.replace(
        path
    )


def read_jsonl_file(
    path
):
    rows = []

    if not path.exists():
        return rows

    try:
        with path.open(
            "r",
            encoding="utf-8"
        ) as file:
            for line in file:
                clean_line = (
                    line.strip()
                )

                if not clean_line:
                    continue

                try:
                    rows.append(
                        json.loads(
                            clean_line
                        )
                    )

                except Exception:
                    continue

    except Exception:
        return []

    return rows


def iter_jsonl_file(
    path
):
    if not path.exists():
        return

    try:
        with path.open(
            "r",
            encoding="utf-8"
        ) as file:
            for line in file:
                clean_line = line.strip()

                if not clean_line:
                    continue

                try:
                    row = json.loads(
                        clean_line
                    )

                except Exception:
                    continue

                if isinstance(
                    row,
                    dict
                ):
                    yield row

    except Exception:
        return


def write_jsonl_file(
    path,
    rows
):
    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = (
        path.parent
        / (
            path.name
            + ".tmp"
        )
    )

    with temporary_path.open(
        "w",
        encoding="utf-8"
    ) as file:
        for row in rows:
            file.write(
                json.dumps(
                    row,
                    ensure_ascii=False
                )
            )

            file.write(
                "\n"
            )

    temporary_path.replace(
        path
    )


# ============================================================
# 股票池工具
# ============================================================

def unique_symbols(
    symbols
):
    result = []

    seen = set()

    for symbol in symbols or []:
        clean_symbol = str(
            symbol
        ).strip().upper()

        if not clean_symbol:
            continue

        if clean_symbol in seen:
            continue

        seen.add(
            clean_symbol
        )

        result.append(
            clean_symbol
        )

    return result


def chunk_symbols(
    symbols,
    chunk_size=SYMBOL_BATCH_SIZE
):
    clean_symbols = unique_symbols(
        symbols
    )

    for index in range(
        0,
        len(
            clean_symbols
        ),
        max(
            1,
            int(
                chunk_size
            )
        )
    ):
        yield clean_symbols[
            index:
            index
            + max(
                1,
                int(
                    chunk_size
                )
            )
        ]


def get_scan_symbols():
    """
    优先使用动态扫描池。

    如果 universe_manager.py 尚未准备完成，
    则自动退回 market_data.py 的核心观察池。
    """

    try:
        import universe_manager

        dynamic_symbols = (
            universe_manager
            .get_scan_universe()
        )

        dynamic_symbols = unique_symbols(
            dynamic_symbols
        )

        if dynamic_symbols:
            return dynamic_symbols

    except Exception:
        pass

    return unique_symbols(
        market_data.WATCHLIST
    )


# ============================================================
# 状态文件
# ============================================================

def load_state():
    ensure_directories()

    return read_json_file(
        STATE_FILE,
        default={}
    )


def serialize_windows(
    windows
):
    result = []

    for item in windows or []:
        result.append({
            "kind":
                item.get(
                    "kind",
                    "--"
                ),

            "symbol_count":
                len(
                    item.get(
                        "symbols",
                        []
                    )
                ),

            "start":
                utc_text(
                    item.get(
                        "start"
                    )
                ),

            "end":
                utc_text(
                    item.get(
                        "end"
                    )
                )
        })

    return result


def save_state(
    extra_data=None
):
    state = {
        "updated_at":
            now_text(),

        "backfill_running":
            backfill_running,

        "backfill_last_attempt":
            backfill_last_attempt,

        "backfill_last_success":
            backfill_last_success,

        "backfill_last_message":
            backfill_last_message,

        "backfill_last_error":
            backfill_last_error,

        "backfill_last_start":
            backfill_last_start,

        "backfill_last_end":
            backfill_last_end,

        "backfill_last_symbol_count":
            backfill_last_symbol_count,

        "backfill_last_fetched_rows":
            backfill_last_fetched_rows,

        "backfill_last_saved_rows":
            backfill_last_saved_rows,

        "backfill_last_files_updated":
            backfill_last_files_updated,

        "backfill_last_mode":
            backfill_last_mode,

        "backfill_last_window_count":
            backfill_last_window_count,

        "backfill_oldest_local_timestamp":
            backfill_oldest_local_timestamp,

        "backfill_latest_local_timestamp":
            backfill_latest_local_timestamp,

        "target_history_days":
            TARGET_HISTORY_DAYS,

        "backward_chunk_days":
            BACKWARD_CHUNK_DAYS,

        "forward_chunk_days":
            FORWARD_CHUNK_DAYS,

        "request_window_days":
            REQUEST_WINDOW_DAYS
    }

    if isinstance(
        extra_data,
        dict
    ):
        state.update(
            extra_data
        )

    write_json_file(
        STATE_FILE,
        state
    )

    return state


# ============================================================
# 检查本地分钟线覆盖区间
# ============================================================

def scan_local_symbol_coverage(
    symbols=None
):
    ensure_directories()

    selected_symbols = (
        set(
            unique_symbols(
                symbols
            )
        )

        if symbols is not None

        else None
    )

    coverage = {}

    for path in sorted(
        RAW_BARS_DIR.glob(
            "*.jsonl"
        )
    ):
        for row in iter_jsonl_file(
            path
        ):
            symbol = str(
                row.get(
                    "symbol",
                    ""
                )
            ).strip().upper()

            if not symbol:
                continue

            if (
                selected_symbols is not None

                and

                symbol not in selected_symbols
            ):
                continue

            parsed = parse_timestamp(
                row.get(
                    "timestamp"
                )
            )

            if parsed is None:
                continue

            item = coverage.setdefault(
                symbol,
                {
                    "earliest":
                        parsed,

                    "latest":
                        parsed,

                    "row_count":
                        0
                }
            )

            if parsed < item[
                "earliest"
            ]:
                item[
                    "earliest"
                ] = parsed

            if parsed > item[
                "latest"
            ]:
                item[
                    "latest"
                ] = parsed

            item[
                "row_count"
            ] += 1

    return coverage


def summarize_coverage(
    coverage
):
    values = list(
        (
            coverage
            or
            {}
        ).values()
    )

    if not values:
        return {
            "symbol_count":
                0,

            "row_count":
                0,

            "earliest":
                None,

            "latest":
                None
        }

    return {
        "symbol_count":
            len(
                values
            ),

        "row_count":
            sum(
                int(
                    item.get(
                        "row_count",
                        0
                    )
                )

                for item in values
            ),

        "earliest":
            min(
                item[
                    "earliest"
                ]

                for item in values
            ),

        "latest":
            max(
                item[
                    "latest"
                ]

                for item in values
            )
    }


def find_latest_local_bar_timestamp():
    """
    兼容旧调用：返回全部本地分钟线中最新时间。
    """

    return summarize_coverage(
        scan_local_symbol_coverage()
    ).get(
        "latest"
    )


def find_earliest_local_bar_timestamp():
    return summarize_coverage(
        scan_local_symbol_coverage()
    ).get(
        "earliest"
    )


# ============================================================
# 构造分段补漏计划
# ============================================================

def split_time_window(
    start_time,
    end_time,
    segment_days=REQUEST_WINDOW_DAYS,
    kind="manual_range",
    symbols=None
):
    start = normalize_utc_datetime(
        start_time
    )

    end = normalize_utc_datetime(
        end_time
    )

    if (
        start is None

        or

        end is None

        or

        start >= end
    ):
        return []

    clean_segment_days = max(
        1,
        int(
            segment_days
        )
    )

    result = []

    cursor = start

    while cursor < end:
        segment_end = min(
            end,
            cursor
            + datetime.timedelta(
                days=
                    clean_segment_days
            )
        )

        result.append({
            "kind":
                kind,

            "symbols":
                unique_symbols(
                    symbols
                ),

            "start":
                cursor,

            "end":
                segment_end
        })

        cursor = segment_end

    return result


def build_default_backfill_plan(
    symbols,
    current_time=None
):
    clean_symbols = unique_symbols(
        symbols
    )

    current = normalize_utc_datetime(
        current_time,
        fallback=utc_now()
    )

    coverage = scan_local_symbol_coverage(
        clean_symbols
    )

    summary = summarize_coverage(
        coverage
    )

    target_start = (
        current
        - datetime.timedelta(
            days=
                TARGET_HISTORY_DAYS
        )
    )

    if not summary.get(
        "symbol_count"
    ):
        return [
            {
                "kind":
                    "seed_recent",

                "symbols":
                    clean_symbols,

                "start":
                    current
                    - datetime.timedelta(
                        days=
                            DEFAULT_INITIAL_LOOKBACK_DAYS
                    ),

                "end":
                    current
            }
        ], coverage

    windows = []

    # 1. 先修补最近缺口。每只股票独立判断最后保存时间，
    #    避免某一只股票较新而掩盖其他股票的缺口。
    forward_needed = {}

    for symbol in clean_symbols:
        item = coverage.get(
            symbol
        )

        if item is None:
            needed_start = (
                current
                - datetime.timedelta(
                    days=
                        DEFAULT_INITIAL_LOOKBACK_DAYS
                )
            )

        else:
            needed_start = (
                item[
                    "latest"
                ]
                + datetime.timedelta(
                    minutes=1
                )
            )

        if (
            current
            - needed_start
        ) >= datetime.timedelta(
            minutes=
                MIN_FORWARD_GAP_MINUTES
        ):
            forward_needed[
                symbol
            ] = needed_start

    if forward_needed:
        forward_start = min(
            forward_needed.values()
        )

        forward_end = min(
            current,
            forward_start
            + datetime.timedelta(
                days=
                    FORWARD_CHUNK_DAYS
            )
        )

        forward_symbols = [
            symbol

            for symbol, needed_start
            in forward_needed.items()

            if needed_start <= forward_end
        ]

        windows.append({
            "kind":
                "fill_forward_gap",

            "symbols":
                forward_symbols,

            "start":
                forward_start,

            "end":
                forward_end
        })

    # 2. 每轮再向更早时间扩展一小段，逐步补齐 180 天。
    oldest_local = summary.get(
        "earliest"
    )

    if (
        oldest_local is not None

        and

        oldest_local > target_start
    ):
        backward_end = oldest_local

        backward_start = max(
            target_start,
            backward_end
            - datetime.timedelta(
                days=
                    BACKWARD_CHUNK_DAYS
            )
        )

        if backward_start < backward_end:
            windows.append({
                "kind":
                    "extend_backward",

                "symbols":
                    clean_symbols,

                "start":
                    backward_start,

                "end":
                    backward_end
            })

    return windows, coverage


def determine_backfill_window(
    start_time=None,
    end_time=None
):
    """
    兼容旧调用：返回一个安全区间。

    新版默认任务由 build_default_backfill_plan() 生成多个小窗口。
    """

    current = normalize_utc_datetime(
        end_time,
        fallback=utc_now()
    )

    if start_time is not None:
        start = normalize_utc_datetime(
            start_time,
            fallback=(
                current
                - datetime.timedelta(
                    days=
                        DEFAULT_INITIAL_LOOKBACK_DAYS
                )
            )
        )

    else:
        latest = find_latest_local_bar_timestamp()

        start = (
            latest
            + datetime.timedelta(
                minutes=1
            )

            if latest is not None

            else current
            - datetime.timedelta(
                days=
                    DEFAULT_INITIAL_LOOKBACK_DAYS
            )
        )

    earliest_allowed = (
        current
        - datetime.timedelta(
            days=
                TARGET_HISTORY_DAYS
        )
    )

    return (
        max(
            start,
            earliest_allowed
        ),
        current
    )


# ============================================================
# Alpaca 分钟线拉取
# ============================================================

def fetch_minute_bars_for_batch(
    symbols,
    start_time,
    end_time
):
    selected_symbols = unique_symbols(
        symbols
    )

    if not selected_symbols:
        return {
            "ok":
                True,

            "message":
                "本批次没有需要读取的股票",

            "rows":
                []
        }

    if not market_data.credentials_ready():
        return {
            "ok":
                False,

            "message":
                "尚未填写 Alpaca API Key",

            "detail": (
                "请在本地 .env 或 Railway Variables 中填写 "
                "ALPACA_API_KEY 和 ALPACA_SECRET_KEY。"
            ),

            "rows":
                []
        }

    rows = []

    page_token = None

    while True:
        params = {
            "symbols":
                ",".join(
                    selected_symbols
                ),

            "timeframe":
                TIMEFRAME,

            "start":
                utc_text(
                    start_time
                ),

            "end":
                utc_text(
                    end_time
                ),

            "feed":
                FEED,

            "adjustment":
                ADJUSTMENT,

            "limit":
                PAGE_LIMIT
        }

        if page_token:
            params[
                "page_token"
            ] = page_token

        try:
            response = requests.get(
                HISTORICAL_BARS_URL,
                headers=
                    market_data.build_headers(),
                params=
                    params,
                timeout=
                    REQUEST_TIMEOUT_SECONDS
            )

        except Exception as exc:
            return {
                "ok":
                    False,

                "message":
                    "读取 Alpaca 历史分钟线异常",

                "detail":
                    repr(
                        exc
                    ),

                "rows":
                    rows
            }

        if response.status_code != 200:
            return {
                "ok":
                    False,

                "message": (
                    "读取 Alpaca 历史分钟线失败，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:1000],

                "rows":
                    rows
            }

        try:
            data = response.json()

        except Exception as exc:
            return {
                "ok":
                    False,

                "message":
                    "解析 Alpaca 历史分钟线失败",

                "detail":
                    repr(
                        exc
                    ),

                "rows":
                    rows
            }

        bars = data.get(
            "bars",
            {}
        )

        if isinstance(
            bars,
            dict
        ):
            for symbol, symbol_bars in bars.items():
                if not isinstance(
                    symbol_bars,
                    list
                ):
                    continue

                for bar in symbol_bars:
                    if not isinstance(
                        bar,
                        dict
                    ):
                        continue

                    timestamp = (
                        bar.get(
                            "t"
                        )
                    )

                    if not timestamp:
                        continue

                    rows.append({
                        "symbol":
                            str(
                                symbol
                            ).strip().upper(),

                        "timestamp":
                            timestamp,

                        "open":
                            bar.get(
                                "o",
                                0.0
                            ),

                        "high":
                            bar.get(
                                "h",
                                0.0
                            ),

                        "low":
                            bar.get(
                                "l",
                                0.0
                            ),

                        "close":
                            bar.get(
                                "c",
                                0.0
                            ),

                        "volume":
                            bar.get(
                                "v",
                                0
                            ),

                        "trade_count":
                            bar.get(
                                "n",
                                0
                            ),

                        "vwap":
                            bar.get(
                                "vw",
                                0.0
                            ),

                        "source":
                            "Alpaca 历史分钟线补漏"
                    })

        page_token = (
            data.get(
                "next_page_token"
            )
        )

        if not page_token:
            break

        if REQUEST_PAUSE_SECONDS > 0:
            time.sleep(
                REQUEST_PAUSE_SECONDS
            )

    return {
        "ok":
            True,

        "message": (
            f"已读取 {len(rows)} 条历史分钟线"
        ),

        "rows":
            rows
    }


def fetch_missing_minute_bars(
    symbols,
    start_time,
    end_time
):
    all_rows = []

    for batch in chunk_symbols(
        symbols
    ):
        print(
            ">>> 正在读取分钟线：",
            ", ".join(
                batch
            )
        )

        result = (
            fetch_minute_bars_for_batch(
                symbols=
                    batch,

                start_time=
                    start_time,

                end_time=
                    end_time
            )
        )

        if not result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    result.get(
                        "message",
                        "历史分钟线读取失败"
                    ),

                "detail":
                    result.get(
                        "detail",
                        "--"
                    ),

                "rows":
                    all_rows
            }

        all_rows.extend(
            result.get(
                "rows",
                []
            )
        )

        if REQUEST_PAUSE_SECONDS > 0:
            time.sleep(
                REQUEST_PAUSE_SECONDS
            )

    return {
        "ok":
            True,

        "message": (
            f"共读取 {len(all_rows)} 条历史分钟线"
        ),

        "rows":
            all_rows
    }


# ============================================================
# 保存分钟线
# ============================================================

def row_key(
    row
):
    return (
        str(
            row.get(
                "symbol",
                ""
            )
        ).strip().upper(),

        str(
            row.get(
                "timestamp",
                ""
            )
        ).strip()
    )


def save_raw_bars(
    rows
):
    ensure_directories()

    grouped_rows = {}

    for row in rows:
        if not isinstance(
            row,
            dict
        ):
            continue

        symbol = str(
            row.get(
                "symbol",
                ""
            )
        ).strip().upper()

        timestamp = row.get(
            "timestamp"
        )

        if not symbol:
            continue

        if not timestamp:
            continue

        date_text = (
            date_text_from_timestamp(
                timestamp
            )
        )

        grouped_rows.setdefault(
            date_text,
            []
        ).append(
            row
        )

    total_saved_rows = 0

    files_updated = 0

    for date_text, new_rows in grouped_rows.items():
        path = (
            RAW_BARS_DIR
            / f"{date_text}.jsonl"
        )

        existing_rows = (
            read_jsonl_file(
                path
            )
        )

        merged = {}

        for row in existing_rows:
            merged[
                row_key(
                    row
                )
            ] = row

        before_count = len(
            merged
        )

        for row in new_rows:
            merged[
                row_key(
                    row
                )
            ] = row

        after_count = len(
            merged
        )

        sorted_rows = sorted(
            merged.values(),

            key=lambda item: (
                str(
                    item.get(
                        "timestamp",
                        ""
                    )
                ),

                str(
                    item.get(
                        "symbol",
                        ""
                    )
                )
            )
        )

        write_jsonl_file(
            path,
            sorted_rows
        )

        total_saved_rows += (
            after_count
            - before_count
        )

        files_updated += 1

    return {
        "ok":
            True,

        "message": (
            f"历史分钟线保存完成，"
            f"新增 {total_saved_rows} 条记录，"
            f"更新 {files_updated} 个文件"
        ),

        "saved_rows":
            total_saved_rows,

        "files_updated":
            files_updated
    }


# ============================================================
# 执行一次自动补漏
# ============================================================

def backfill_missing_history(
    symbols=None,
    start_time=None,
    end_time=None
):
    global backfill_running
    global backfill_last_attempt
    global backfill_last_success
    global backfill_last_message
    global backfill_last_error
    global backfill_last_start
    global backfill_last_end
    global backfill_last_symbol_count
    global backfill_last_fetched_rows
    global backfill_last_saved_rows
    global backfill_last_files_updated
    global backfill_last_mode
    global backfill_last_window_count
    global backfill_oldest_local_timestamp
    global backfill_latest_local_timestamp

    acquired = backfill_lock.acquire(
        blocking=False
    )

    if not acquired:
        return {
            "ok":
                False,

            "message":
                "历史分钟线补漏任务正在运行，请稍后再试"
        }

    backfill_running = True

    backfill_last_attempt = now_text()

    backfill_last_error = "--"

    backfill_last_fetched_rows = 0

    backfill_last_saved_rows = 0

    backfill_last_files_updated = 0

    backfill_last_window_count = 0

    windows = []

    try:
        ensure_directories()

        selected_symbols = unique_symbols(
            symbols

            if symbols is not None

            else get_scan_symbols()
        )

        backfill_last_symbol_count = len(
            selected_symbols
        )

        current_time = normalize_utc_datetime(
            end_time,
            fallback=utc_now()
        )

        if start_time is not None:
            manual_start = normalize_utc_datetime(
                start_time
            )

            earliest_allowed = (
                current_time
                - datetime.timedelta(
                    days=
                        TARGET_HISTORY_DAYS
                )
            )

            if manual_start is None:
                return {
                    "ok":
                        False,

                    "message":
                        "手动补漏开始时间格式无效"
                }

            manual_start = max(
                manual_start,
                earliest_allowed
            )

            windows = split_time_window(
                start_time=
                    manual_start,

                end_time=
                    current_time,

                segment_days=
                    REQUEST_WINDOW_DAYS,

                kind=
                    "manual_range",

                symbols=
                    selected_symbols
            )

            backfill_last_mode = (
                "manual_range"
            )

        else:
            windows, _ = build_default_backfill_plan(
                symbols=
                    selected_symbols,

                current_time=
                    current_time
            )

            backfill_last_mode = (
                "staged_auto"
            )

        backfill_last_window_count = len(
            windows
        )

        if windows:
            backfill_last_start = utc_text(
                min(
                    item[
                        "start"
                    ]

                    for item in windows
                )
            )

            backfill_last_end = utc_text(
                max(
                    item[
                        "end"
                    ]

                    for item in windows
                )
            )

        else:
            backfill_last_start = "--"

            backfill_last_end = "--"

        print("=" * 76)

        print(
            "曜衡 AI 投研台：历史分钟线自动补漏 v2"
        )

        print("=" * 76)

        print(
            "股票数量：",
            backfill_last_symbol_count
        )

        print(
            "执行模式：",
            backfill_last_mode
        )

        print(
            "分段数量：",
            backfill_last_window_count
        )

        if not windows:
            coverage = scan_local_symbol_coverage(
                selected_symbols
            )

            coverage_summary = summarize_coverage(
                coverage
            )

            backfill_oldest_local_timestamp = utc_text(
                coverage_summary.get(
                    "earliest"
                )
            )

            backfill_latest_local_timestamp = utc_text(
                coverage_summary.get(
                    "latest"
                )
            )

            backfill_last_message = (
                "本地历史分钟线已经覆盖目标窗口，暂无需要补漏的分段"
            )

            save_state({
                "planned_windows":
                    []
            })

            return {
                "ok":
                    True,

                "message":
                    backfill_last_message,

                "fetched_rows":
                    0,

                "saved_rows":
                    0,

                "window_count":
                    0
            }

        for index, window in enumerate(
            windows,
            start=1
        ):
            print("-" * 76)

            print(
                f">>> 分段 {index} / {len(windows)} | "
                f"{window.get('kind', '--')} | "
                f"{utc_text(window.get('start'))} -> "
                f"{utc_text(window.get('end'))}"
            )

            fetch_result = fetch_missing_minute_bars(
                symbols=
                    window.get(
                        "symbols",
                        []
                    ),

                start_time=
                    window.get(
                        "start"
                    ),

                end_time=
                    window.get(
                        "end"
                    )
            )

            fetched_rows = fetch_result.get(
                "rows",
                []
            )

            backfill_last_fetched_rows += len(
                fetched_rows
            )

            if not fetch_result.get(
                "ok"
            ):
                backfill_last_message = (
                    fetch_result.get(
                        "message",
                        "历史分钟线补漏失败"
                    )
                )

                backfill_last_error = (
                    fetch_result.get(
                        "detail",
                        "--"
                    )
                )

                save_state({
                    "planned_windows":
                        serialize_windows(
                            windows
                        ),

                    "failed_window":
                        serialize_windows([
                            window
                        ])[0]
                })

                return {
                    "ok":
                        False,

                    "message":
                        backfill_last_message,

                    "detail":
                        backfill_last_error,

                    "fetched_rows":
                        backfill_last_fetched_rows,

                    "saved_rows":
                        backfill_last_saved_rows
                }

            save_result = save_raw_bars(
                fetched_rows
            )

            backfill_last_saved_rows += int(
                save_result.get(
                    "saved_rows",
                    0
                )
            )

            backfill_last_files_updated += int(
                save_result.get(
                    "files_updated",
                    0
                )
            )

        coverage = scan_local_symbol_coverage(
            selected_symbols
        )

        coverage_summary = summarize_coverage(
            coverage
        )

        backfill_oldest_local_timestamp = utc_text(
            coverage_summary.get(
                "earliest"
            )
        )

        backfill_latest_local_timestamp = utc_text(
            coverage_summary.get(
                "latest"
            )
        )

        backfill_last_success = now_text()

        backfill_last_error = "--"

        backfill_last_message = (
            f"历史分钟线分段补漏完成，"
            f"处理 {len(windows)} 个分段，"
            f"拉取 {backfill_last_fetched_rows} 条，"
            f"新增保存 {backfill_last_saved_rows} 条"
        )

        save_state({
            "latest_completed_end":
                backfill_last_end,

            "planned_windows":
                serialize_windows(
                    windows
                )
        })

        print(
            backfill_last_message
        )

        print("=" * 76)

        return {
            "ok":
                True,

            "message":
                backfill_last_message,

            "mode":
                backfill_last_mode,

            "start_time":
                backfill_last_start,

            "end_time":
                backfill_last_end,

            "symbol_count":
                backfill_last_symbol_count,

            "window_count":
                len(
                    windows
                ),

            "windows":
                serialize_windows(
                    windows
                ),

            "fetched_rows":
                backfill_last_fetched_rows,

            "saved_rows":
                backfill_last_saved_rows,

            "files_updated":
                backfill_last_files_updated,

            "oldest_local_timestamp":
                backfill_oldest_local_timestamp,

            "latest_local_timestamp":
                backfill_latest_local_timestamp,

            "target_history_days":
                TARGET_HISTORY_DAYS,

            "data_directory":
                str(
                    RAW_BARS_DIR
                )
        }

    except Exception as exc:
        backfill_last_error = repr(
            exc
        )

        backfill_last_message = (
            "历史分钟线补漏异常"
        )

        save_state({
            "planned_windows":
                serialize_windows(
                    windows
                )
        })

        return {
            "ok":
                False,

            "message":
                backfill_last_message,

            "detail":
                backfill_last_error
        }

    finally:
        backfill_running = False

        backfill_lock.release()


# ============================================================
# 对外状态接口
# ============================================================

def get_backfill_status():
    saved_state = load_state()

    return {
        "running":
            backfill_running,

        "last_attempt":
            (
                backfill_last_attempt

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_attempt",
                    "--"
                )
            ),

        "last_success":
            (
                backfill_last_success

                if backfill_last_success != "--"

                else saved_state.get(
                    "backfill_last_success",
                    "--"
                )
            ),

        "last_message":
            (
                backfill_last_message

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_message",
                    backfill_last_message
                )
            ),

        "last_error":
            (
                backfill_last_error

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_error",
                    "--"
                )
            ),

        "last_start":
            (
                backfill_last_start

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_start",
                    "--"
                )
            ),

        "last_end":
            (
                backfill_last_end

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_end",
                    "--"
                )
            ),

        "last_symbol_count":
            (
                backfill_last_symbol_count

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_symbol_count",
                    0
                )
            ),

        "last_fetched_rows":
            (
                backfill_last_fetched_rows

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_fetched_rows",
                    0
                )
            ),

        "last_saved_rows":
            (
                backfill_last_saved_rows

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_saved_rows",
                    0
                )
            ),

        "last_files_updated":
            (
                backfill_last_files_updated

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_files_updated",
                    0
                )
            ),

        "last_mode":
            (
                backfill_last_mode

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_mode",
                    "--"
                )
            ),

        "last_window_count":
            (
                backfill_last_window_count

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_last_window_count",
                    0
                )
            ),

        "oldest_local_timestamp":
            (
                backfill_oldest_local_timestamp

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_oldest_local_timestamp",
                    "--"
                )
            ),

        "latest_local_timestamp":
            (
                backfill_latest_local_timestamp

                if backfill_last_attempt != "--"

                else saved_state.get(
                    "backfill_latest_local_timestamp",
                    "--"
                )
            ),

        "target_history_days":
            TARGET_HISTORY_DAYS,

        "backward_chunk_days":
            BACKWARD_CHUNK_DAYS,

        "forward_chunk_days":
            FORWARD_CHUNK_DAYS,

        "request_window_days":
            REQUEST_WINDOW_DAYS,

        "data_directory":
            str(
                RAW_BARS_DIR
            )
    }


# ============================================================
# 独立测试模式
#
# 在终端运行：
#
# python3 history_backfill.py
# ============================================================

def main():
    print("=" * 76)

    print(
        "曜衡 AI 投研台：历史分钟线补漏测试 v2"
    )

    print("=" * 76)

    result = backfill_missing_history()

    print()

    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2
        )
    )

    print()

    print(
        "本地保存目录："
    )

    print(
        RAW_BARS_DIR
    )


if __name__ == "__main__":
    main()
