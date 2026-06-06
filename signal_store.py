import copy
import datetime
import json
import threading
import time

from pathlib import Path


# ============================================================
# 曜衡 AI 投研台
# 市场信号本地存储模块
#
# 功能：
# 1. 定期保存市场信号快照
# 2. 按日期生成 JSONL 历史文件
# 3. 保存一份最新信号快照
# 4. 支持读取最近历史记录
# 5. 支持查询指定股票的历史变化
#
# 当前仅用于研究与模拟分析，不涉及真实交易。
#
# 注意：
# 本模块不会主动 import market_signal.py。
# 由 main.py 在启动时将市场信号读取函数传入。
# 这样可以避免模块之间循环导入。
# ============================================================


# ============================================================
# 参数设置
# ============================================================

# 每隔多少秒保存一次信号快照
STORE_INTERVAL_SECONDS = 60

# 每次最多保存多少只股票
MAX_ROWS_PER_SNAPSHOT = 100

# 查询历史时，默认最多读取多少条记录
DEFAULT_HISTORY_LIMIT = 300

# 单个 JSONL 文件最多读取多少行，避免文件过大时占用过多内存
MAX_READ_LINES = 20000


# ============================================================
# 项目目录
#
# 自动在 signal_store.py 所在文件夹中建立：
#
# data/
# └── signal_history/
#     ├── latest_snapshot.json
#     ├── store_status.json
#     └── 2026-06-04.jsonl
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

DATA_DIR = (
    BASE_DIR
    / "data"
)

SIGNAL_HISTORY_DIR = (
    DATA_DIR
    / "signal_history"
)

LATEST_SNAPSHOT_FILE = (
    SIGNAL_HISTORY_DIR
    / "latest_snapshot.json"
)

STORE_STATUS_FILE = (
    SIGNAL_HISTORY_DIR
    / "store_status.json"
)


# ============================================================
# 全局状态
# ============================================================

store_lock = threading.Lock()

engine_start_lock = threading.Lock()

store_stop_event = threading.Event()

store_engine_started = False

store_last_attempt = "--"

store_last_saved_at = "--"

store_last_message = (
    "尚未启动市场信号存储模块"
)

store_last_error = "--"

store_total_snapshots = 0

store_total_rows = 0

store_skipped_empty_snapshots = 0

store_latest_row_count = 0

store_latest_file = "--"


# ============================================================
# 数据读取函数
#
# main.py 启动时会传入：
#
# market_signal.get_signal_snapshot
# market_signal.get_signal_summary
# market_signal.get_signal_engine_status
# ============================================================

snapshot_provider = None

summary_provider = None

status_provider = None


# ============================================================
# 时间工具
# ============================================================

def now_text():
    return datetime.datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def today_text():
    return datetime.datetime.now().strftime(
        "%Y-%m-%d"
    )


def safe_filename_date(
    value=None
):
    if value is None:
        return today_text()

    text = str(
        value
    ).strip()

    try:
        parsed = datetime.datetime.strptime(
            text,
            "%Y-%m-%d"
        )

        return parsed.strftime(
            "%Y-%m-%d"
        )

    except Exception:
        return today_text()


# ============================================================
# 通用工具
# ============================================================

def ensure_directories():
    SIGNAL_HISTORY_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


def safe_float(
    value,
    default=0.0
):
    try:
        if value in [
            None,
            "",
            "--"
        ]:
            return default

        return float(
            value
        )

    except Exception:
        return default


def safe_int(
    value,
    default=0
):
    try:
        if value in [
            None,
            "",
            "--"
        ]:
            return default

        return int(
            value
        )

    except Exception:
        return default


def safe_json_write(
    file_path,
    data
):
    ensure_directories()

    temporary_file = (
        file_path
        .with_suffix(
            file_path.suffix
            + ".tmp"
        )
    )

    with temporary_file.open(
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2
        )

    temporary_file.replace(
        file_path
    )


def safe_json_read(
    file_path,
    default=None
):
    if default is None:
        default = {}

    if not file_path.exists():
        return copy.deepcopy(
            default
        )

    try:
        with file_path.open(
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


def trim_rows(
    rows
):
    if not isinstance(
        rows,
        list
    ):
        return []

    clean_rows = []

    for item in rows:
        if not isinstance(
            item,
            dict
        ):
            continue

        symbol = str(
            item.get(
                "symbol",
                ""
            )
        ).strip().upper()

        price = safe_float(
            item.get(
                "price"
            )
        )

        if not symbol:
            continue

        if price <= 0:
            continue

        clean_item = dict(
            item
        )

        clean_item[
            "symbol"
        ] = symbol

        clean_rows.append(
            clean_item
        )

        if len(
            clean_rows
        ) >= MAX_ROWS_PER_SNAPSHOT:
            break

    return clean_rows


# ============================================================
# Provider 设置
# ============================================================

def configure_providers(
    get_snapshot,
    get_summary=None,
    get_status=None
):
    global snapshot_provider
    global summary_provider
    global status_provider
    global store_last_message

    snapshot_provider = (
        get_snapshot
    )

    summary_provider = (
        get_summary
    )

    status_provider = (
        get_status
    )

    store_last_message = (
        "市场信号读取函数已绑定"
    )

    return {
        "ok":
            True,

        "message":
            store_last_message
    }


def providers_ready():
    return callable(
        snapshot_provider
    )


# ============================================================
# 文件路径
# ============================================================

def history_file_for_date(
    date_text=None
):
    clean_date = safe_filename_date(
        date_text
    )

    return (
        SIGNAL_HISTORY_DIR
        / f"{clean_date}.jsonl"
    )


# ============================================================
# 当前状态
# ============================================================

def get_store_status():
    with store_lock:
        return {
            "started":
                store_engine_started,

            "providers_ready":
                providers_ready(),

            "interval_seconds":
                STORE_INTERVAL_SECONDS,

            "last_attempt":
                store_last_attempt,

            "last_saved_at":
                store_last_saved_at,

            "last_message":
                store_last_message,

            "last_error":
                store_last_error,

            "total_snapshots":
                store_total_snapshots,

            "total_rows":
                store_total_rows,

            "skipped_empty_snapshots":
                store_skipped_empty_snapshots,

            "latest_row_count":
                store_latest_row_count,

            "latest_file":
                store_latest_file,

            "data_directory":
                str(
                    SIGNAL_HISTORY_DIR
                )
        }


def write_store_status():
    try:
        safe_json_write(
            STORE_STATUS_FILE,
            get_store_status()
        )

    except Exception:
        pass


# ============================================================
# 保存单次快照
# ============================================================

def save_signal_snapshot():
    global store_last_attempt
    global store_last_saved_at
    global store_last_message
    global store_last_error
    global store_total_snapshots
    global store_total_rows
    global store_skipped_empty_snapshots
    global store_latest_row_count
    global store_latest_file

    store_last_attempt = (
        now_text()
    )

    if not providers_ready():
        store_last_error = (
            "尚未绑定市场信号读取函数"
        )

        store_last_message = (
            "市场信号保存失败"
        )

        write_store_status()

        return {
            "ok":
                False,

            "message":
                store_last_message,

            "detail":
                store_last_error
        }

    try:
        rows = trim_rows(
            snapshot_provider()
        )

        summary = {}

        signal_status = {}

        if callable(
            summary_provider
        ):
            summary = (
                summary_provider()
                or
                {}
            )

        if callable(
            status_provider
        ):
            signal_status = (
                status_provider()
                or
                {}
            )

        if not rows:
            with store_lock:
                store_skipped_empty_snapshots += 1

                store_last_error = "--"

                store_last_message = (
                    "本轮信号为空，已跳过保存"
                )

            write_store_status()

            return {
                "ok":
                    False,

                "skipped":
                    True,

                "message":
                    store_last_message,

                "row_count":
                    0
            }

        saved_at = (
            now_text()
        )

        history_file = (
            history_file_for_date()
        )

        snapshot_record = {
            "saved_at":
                saved_at,

            "row_count":
                len(
                    rows
                ),

            "summary":
                summary,

            "signal_status":
                signal_status,

            "rows":
                rows
        }

        ensure_directories()

        with history_file.open(
            "a",
            encoding="utf-8"
        ) as file:
            file.write(
                json.dumps(
                    snapshot_record,
                    ensure_ascii=False
                )
            )

            file.write(
                "\n"
            )

        safe_json_write(
            LATEST_SNAPSHOT_FILE,
            snapshot_record
        )

        with store_lock:
            store_last_saved_at = (
                saved_at
            )

            store_last_error = "--"

            store_last_message = (
                f"市场信号快照保存成功，"
                f"已保存 {len(rows)} 只股票"
            )

            store_total_snapshots += 1

            store_total_rows += len(
                rows
            )

            store_latest_row_count = len(
                rows
            )

            store_latest_file = str(
                history_file
            )

        write_store_status()

        print("=" * 76)

        print(
            "曜衡 AI 投研台：市场信号快照保存"
        )

        print("=" * 76)

        print(
            store_last_message
        )

        print(
            "保存时间：",
            saved_at
        )

        print(
            "历史文件：",
            history_file
        )

        print("=" * 76)

        return {
            "ok":
                True,

            "message":
                store_last_message,

            "saved_at":
                saved_at,

            "row_count":
                len(
                    rows
                ),

            "file":
                str(
                    history_file
                )
        }

    except Exception as exc:
        with store_lock:
            store_last_error = (
                repr(
                    exc
                )
            )

            store_last_message = (
                "市场信号快照保存异常"
            )

        write_store_status()

        return {
            "ok":
                False,

            "message":
                store_last_message,

            "detail":
                store_last_error
        }


# ============================================================
# 后台自动保存
# ============================================================

def store_worker():
    save_signal_snapshot()

    while not store_stop_event.is_set():
        store_stop_event.wait(
            STORE_INTERVAL_SECONDS
        )

        if store_stop_event.is_set():
            break

        save_signal_snapshot()


def start_signal_store(
    get_snapshot=None,
    get_summary=None,
    get_status=None
):
    global store_engine_started
    global store_last_message

    if get_snapshot is not None:
        configure_providers(
            get_snapshot=
                get_snapshot,

            get_summary=
                get_summary,

            get_status=
                get_status
        )

    if not providers_ready():
        return {
            "ok":
                False,

            "message":
                "无法启动市场信号存储模块",

            "detail":
                "尚未绑定市场信号读取函数"
        }

    with engine_start_lock:
        if store_engine_started:
            return {
                "ok":
                    True,

                "message":
                    "市场信号存储模块已经在运行"
            }

        store_engine_started = (
            True
        )

        store_stop_event.clear()

        thread = threading.Thread(
            target=
                store_worker,

            daemon=
                True
        )

        thread.start()

        store_last_message = (
            "市场信号存储模块已启动"
        )

        write_store_status()

        return {
            "ok":
                True,

            "message":
                store_last_message
        }


def stop_signal_store():
    global store_engine_started
    global store_last_message

    store_stop_event.set()

    store_engine_started = (
        False
    )

    store_last_message = (
        "市场信号存储模块已暂停"
    )

    write_store_status()

    return {
        "ok":
            True,

        "message":
            store_last_message
    }


# ============================================================
# 读取最新快照
# ============================================================

def get_latest_snapshot():
    return safe_json_read(
        LATEST_SNAPSHOT_FILE,
        default={
            "saved_at":
                "--",

            "row_count":
                0,

            "summary":
                {},

            "signal_status":
                {},

            "rows":
                []
        }
    )


# ============================================================
# 读取指定日期历史快照
# ============================================================

def load_history(
    date_text=None,
    limit=DEFAULT_HISTORY_LIMIT
):
    history_file = history_file_for_date(
        date_text
    )

    if not history_file.exists():
        return []

    try:
        with history_file.open(
            "r",
            encoding="utf-8"
        ) as file:
            lines = file.readlines()

        lines = lines[
            -MAX_READ_LINES:
        ]

        records = []

        for line in lines:
            clean_line = line.strip()

            if not clean_line:
                continue

            try:
                records.append(
                    json.loads(
                        clean_line
                    )
                )

            except Exception:
                continue

        safe_limit = max(
            1,
            safe_int(
                limit,
                DEFAULT_HISTORY_LIMIT
            )
        )

        return records[
            -safe_limit:
        ]

    except Exception:
        return []


# ============================================================
# 查询单只股票历史
# ============================================================

def get_symbol_history(
    symbol,
    date_text=None,
    limit=DEFAULT_HISTORY_LIMIT
):
    clean_symbol = str(
        symbol
    ).strip().upper()

    if not clean_symbol:
        return []

    snapshots = load_history(
        date_text=
            date_text,

        limit=
            limit
    )

    results = []

    for snapshot in snapshots:
        saved_at = snapshot.get(
            "saved_at",
            "--"
        )

        for item in snapshot.get(
            "rows",
            []
        ):
            if str(
                item.get(
                    "symbol",
                    ""
                )
            ).strip().upper() != clean_symbol:
                continue

            row = dict(
                item
            )

            row[
                "saved_at"
            ] = saved_at

            results.append(
                row
            )

    return results


# ============================================================
# 查询每日历史文件
# ============================================================

def list_history_files():
    ensure_directories()

    files = sorted(
        SIGNAL_HISTORY_DIR.glob(
            "*.jsonl"
        ),
        reverse=True
    )

    return [
        {
            "date":
                file_path.stem,

            "file":
                str(
                    file_path
                ),

            "size_bytes":
                file_path.stat().st_size
        }

        for file_path in files
    ]


# ============================================================
# 独立测试模式
#
# 直接运行：
#
# python3 signal_store.py
#
# 这里只检查文件夹和模块状态。
# 真正开始保存，需要由 main.py 绑定 market_signal 读取函数。
# ============================================================

def main():
    ensure_directories()

    print("=" * 76)

    print(
        "曜衡 AI 投研台：市场信号本地存储模块"
    )

    print("=" * 76)

    print(
        "数据目录：",
        SIGNAL_HISTORY_DIR
    )

    print()

    print(
        "当前状态："
    )

    print(
        json.dumps(
            get_store_status(),
            ensure_ascii=False,
            indent=2
        )
    )

    print()

    print(
        "说明：该文件已可用。"
    )

    print(
        "下一步需要在 main.py 中接入启动命令和 API。"
    )

    print("=" * 76)


if __name__ == "__main__":
    main()