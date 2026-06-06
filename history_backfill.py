import copy
import datetime
import json
import threading

from pathlib import Path

import requests

import market_data


# ============================================================
# 曜衡 AI 投研台
# 历史分钟线自动补漏模块
#
# 功能：
# 1. 检查本地已经保存的最后一条分钟线时间
# 2. 判断程序离线期间是否存在历史缺口
# 3. 从 Alpaca 拉取缺失的 1 分钟 K 线
# 4. 将缺失行情保存到 data/raw_bars/
# 5. 自动去重，避免重复写入同一条分钟线
# 6. 为后续重新计算历史信号提供原始数据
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
    / "raw_bars"
)

STATE_FILE = (
    DATA_DIR
    / "history_backfill_state.json"
)


# ============================================================
# Alpaca 历史行情接口
# ============================================================

HISTORICAL_BARS_URL = (
    "https://data.alpaca.markets"
    "/v2/stocks/bars"
)


# ============================================================
# 参数设置
# ============================================================

# 第一次运行时，默认向前补多少天。
# 之后会根据本地最后保存时间自动判断缺口。
DEFAULT_INITIAL_LOOKBACK_DAYS = 5

# 单次自动补漏最多向前追溯多少天。
# 避免第一次误操作时拉取过多数据。
MAX_BACKFILL_DAYS = 30

# 每批最多向 Alpaca 提交多少只股票。
SYMBOL_BATCH_SIZE = 20

# Alpaca 单页最多返回多少条分钟线。
PAGE_LIMIT = 10000

# HTTP 请求超时。
REQUEST_TIMEOUT_SECONDS = 30

# 分钟线周期。
TIMEFRAME = "1Min"

# 行情来源。
FEED = "iex"

# 复权方式。
ADJUSTMENT = "raw"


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
        chunk_size
    ):
        yield clean_symbols[
            index:
            index + chunk_size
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
            backfill_last_files_updated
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
# 检查本地最后保存的分钟线时间
# ============================================================

def find_latest_local_bar_timestamp():
    ensure_directories()

    latest_timestamp = None

    jsonl_files = sorted(
        RAW_BARS_DIR.glob(
            "*.jsonl"
        ),
        reverse=True
    )

    for path in jsonl_files:
        rows = read_jsonl_file(
            path
        )

        for row in rows:
            parsed = parse_timestamp(
                row.get(
                    "timestamp"
                )
            )

            if parsed is None:
                continue

            if (
                latest_timestamp is None
                or
                parsed > latest_timestamp
            ):
                latest_timestamp = (
                    parsed
                )

        if latest_timestamp is not None:
            break

    return latest_timestamp


# ============================================================
# 计算本次补漏的起止区间
# ============================================================

def determine_backfill_window(
    start_time=None,
    end_time=None
):
    current_time = (
        end_time
        or
        utc_now()
    )

    if current_time.tzinfo is None:
        current_time = (
            current_time.replace(
                tzinfo=datetime.timezone.utc
            )
        )

    current_time = (
        current_time.astimezone(
            datetime.timezone.utc
        )
    )

    if start_time is not None:
        if start_time.tzinfo is None:
            start_time = (
                start_time.replace(
                    tzinfo=datetime.timezone.utc
                )
            )

        start_time = (
            start_time.astimezone(
                datetime.timezone.utc
            )
        )

    else:
        latest_local_timestamp = (
            find_latest_local_bar_timestamp()
        )

        if latest_local_timestamp is not None:
            start_time = (
                latest_local_timestamp
                + datetime.timedelta(
                    minutes=1
                )
            )

        else:
            start_time = (
                current_time
                - datetime.timedelta(
                    days=
                        DEFAULT_INITIAL_LOOKBACK_DAYS
                )
            )

    earliest_allowed_time = (
        current_time
        - datetime.timedelta(
            days=
                MAX_BACKFILL_DAYS
        )
    )

    if start_time < earliest_allowed_time:
        start_time = (
            earliest_allowed_time
        )

    return (
        start_time,
        current_time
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
                "请先在 market_data.py 中填写 "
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

    backfill_running = (
        True
    )

    backfill_last_attempt = (
        now_text()
    )

    try:
        ensure_directories()

        selected_symbols = unique_symbols(
            symbols

            if symbols is not None

            else get_scan_symbols()
        )

        (
            calculated_start_time,
            calculated_end_time
        ) = determine_backfill_window(
            start_time=
                start_time,

            end_time=
                end_time
        )

        backfill_last_start = (
            utc_text(
                calculated_start_time
            )
        )

        backfill_last_end = (
            utc_text(
                calculated_end_time
            )
        )

        backfill_last_symbol_count = (
            len(
                selected_symbols
            )
        )

        print("=" * 76)

        print(
            "曜衡 AI 投研台：历史分钟线自动补漏"
        )

        print("=" * 76)

        print(
            "股票数量：",
            backfill_last_symbol_count
        )

        print(
            "开始时间：",
            backfill_last_start
        )

        print(
            "结束时间：",
            backfill_last_end
        )

        if (
            calculated_start_time
            >=
            calculated_end_time
        ):
            backfill_last_message = (
                "本地历史分钟线已经是最新状态，无需补漏"
            )

            backfill_last_error = "--"

            save_state()

            return {
                "ok":
                    True,

                "message":
                    backfill_last_message,

                "fetched_rows":
                    0,

                "saved_rows":
                    0
            }

        fetch_result = (
            fetch_missing_minute_bars(
                symbols=
                    selected_symbols,

                start_time=
                    calculated_start_time,

                end_time=
                    calculated_end_time
            )
        )

        backfill_last_fetched_rows = (
            len(
                fetch_result.get(
                    "rows",
                    []
                )
            )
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

            save_state()

            return {
                "ok":
                    False,

                "message":
                    backfill_last_message,

                "detail":
                    backfill_last_error
            }

        save_result = (
            save_raw_bars(
                fetch_result.get(
                    "rows",
                    []
                )
            )
        )

        backfill_last_saved_rows = (
            save_result.get(
                "saved_rows",
                0
            )
        )

        backfill_last_files_updated = (
            save_result.get(
                "files_updated",
                0
            )
        )

        backfill_last_success = (
            now_text()
        )

        backfill_last_error = "--"

        backfill_last_message = (
            f"历史分钟线补漏完成，"
            f"拉取 {backfill_last_fetched_rows} 条，"
            f"新增保存 {backfill_last_saved_rows} 条"
        )

        save_state({
            "latest_completed_end":
                backfill_last_end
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

            "start_time":
                backfill_last_start,

            "end_time":
                backfill_last_end,

            "symbol_count":
                backfill_last_symbol_count,

            "fetched_rows":
                backfill_last_fetched_rows,

            "saved_rows":
                backfill_last_saved_rows,

            "files_updated":
                backfill_last_files_updated,

            "data_directory":
                str(
                    RAW_BARS_DIR
                )
        }

    except Exception as exc:
        backfill_last_error = (
            repr(
                exc
            )
        )

        backfill_last_message = (
            "历史分钟线补漏异常"
        )

        save_state()

        return {
            "ok":
                False,

            "message":
                backfill_last_message,

            "detail":
                backfill_last_error
        }

    finally:
        backfill_running = (
            False
        )

        backfill_lock.release()


# ============================================================
# 对外状态接口
# ============================================================

def get_backfill_status():
    return {
        "running":
            backfill_running,

        "last_attempt":
            backfill_last_attempt,

        "last_success":
            backfill_last_success,

        "last_message":
            backfill_last_message,

        "last_error":
            backfill_last_error,

        "last_start":
            backfill_last_start,

        "last_end":
            backfill_last_end,

        "last_symbol_count":
            backfill_last_symbol_count,

        "last_fetched_rows":
            backfill_last_fetched_rows,

        "last_saved_rows":
            backfill_last_saved_rows,

        "last_files_updated":
            backfill_last_files_updated,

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
        "曜衡 AI 投研台：历史分钟线补漏测试"
    )

    print("=" * 76)

    result = (
        backfill_missing_history()
    )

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