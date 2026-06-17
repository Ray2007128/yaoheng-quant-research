import argparse
import atexit
import datetime
import json
import os
import threading
import time
import uuid

from pathlib import Path

import requests
import websocket

from dotenv import load_dotenv


# ============================================================
# 曜衡 AI 投研台
# Alpaca Market Data 模块
#
# 功能：
# 1. 读取核心观察池的历史日线
# 2. 连接 Alpaca IEX WebSocket
# 3. 接收核心观察池的实时分钟 K 线
# 4. 批量读取动态股票池 Snapshot
# 5. 将核心实时行情与动态 Snapshot 合并到统一缓存
# 6. 支持网页端主动刷新
# 7. 支持 Railway 与本地开发环境之间自动交接实时连接
#
# 当前仅用于行情研究，不涉及真实交易。
#
# ------------------------------------------------------------
# 本轮新增：实时行情连接主备切换
# ------------------------------------------------------------
#
# 默认状态：
# - Railway 云端持有 Alpaca WebSocket 实时连接。
#
# 本地开始测试时：
# - 本地向 Railway 申请临时租约。
# - Railway 暂停自己的 Alpaca WebSocket。
# - 本地接管 Alpaca WebSocket。
#
# 本地退出时：
# - 本地主动归还租约。
# - Railway 自动恢复 Alpaca WebSocket。
#
# 本地异常退出或断网时：
# - Railway 在若干秒未收到心跳后自动回收租约。
# - Railway 自动恢复 Alpaca WebSocket。
#
# 原有的历史日线、动态 Snapshot 和网页主动刷新逻辑均保留。
# ============================================================


# ============================================================
# 项目目录与 .env
#
# 程序会自动读取与 market_data.py 同一层的 .env 文件。
# 不需要每次在终端重复输入 API Key。
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

ENV_FILE = (
    BASE_DIR
    / ".env"
)

load_dotenv(
    dotenv_path=ENV_FILE
)


# ============================================================
# 通用环境变量工具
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
# Alpaca 凭证
#
# 请在本地 .env 文件中填写：
#
# ALPACA_API_KEY=你的_Key
# ALPACA_SECRET_KEY=你的_Secret
#
# 不要将真实 Key 写入代码。
# 不要上传 .env 到公开 GitHub。
# ============================================================

ALPACA_API_KEY = os.getenv(
    "ALPACA_API_KEY",
    "在这里填写你的 API Key ID"
).strip()

ALPACA_SECRET_KEY = os.getenv(
    "ALPACA_SECRET_KEY",
    "在这里填写你的 Secret Key"
).strip()


# ============================================================
# 实时连接控制参数
#
# REALTIME_RUNTIME_MODE：
# - cloud：Railway 云端模式
# - local：Mac 本地开发模式
#
# Railway 环境中会自动判断为 cloud。
# Mac 本地默认判断为 local。
#
# REALTIME_CONTROL_BASE_URL：
# - Railway 对外域名
# - 例如：
#   https://你的域名.up.railway.app
#
# REALTIME_CONTROL_TOKEN：
# - 本地与 Railway 之间的控制密钥
# - 不要上传 GitHub
#
# REALTIME_LEASE_TIMEOUT_SECONDS：
# - Railway 多久未收到本地心跳后回收租约
#
# REALTIME_HEARTBEAT_INTERVAL_SECONDS：
# - 本地多久向 Railway 发送一次心跳
# ============================================================

DEFAULT_RUNTIME_MODE = (
    "cloud"

    if os.getenv(
        "RAILWAY_ENVIRONMENT"
    )

    else "local"
)

REALTIME_RUNTIME_MODE = os.getenv(
    "REALTIME_RUNTIME_MODE",
    DEFAULT_RUNTIME_MODE
).strip().lower()

REALTIME_CONTROL_BASE_URL = os.getenv(
    "REALTIME_CONTROL_BASE_URL",
    ""
).strip().rstrip(
    "/"
)

REALTIME_CONTROL_TOKEN = os.getenv(
    "REALTIME_CONTROL_TOKEN",
    ""
).strip()

REALTIME_LEASE_TIMEOUT_SECONDS = env_float(
    "REALTIME_LEASE_TIMEOUT_SECONDS",
    5.0
)

REALTIME_HEARTBEAT_INTERVAL_SECONDS = env_float(
    "REALTIME_HEARTBEAT_INTERVAL_SECONDS",
    1.0
)

REALTIME_CONTROL_HTTP_TIMEOUT_SECONDS = env_float(
    "REALTIME_CONTROL_HTTP_TIMEOUT_SECONDS",
    5.0
)

REALTIME_CONTROL_MONITOR_INTERVAL_SECONDS = env_float(
    "REALTIME_CONTROL_MONITOR_INTERVAL_SECONDS",
    1.0
)

LOCAL_REALTIME_CLIENT_ID = os.getenv(
    "LOCAL_REALTIME_CLIENT_ID",
    ""
).strip()

if not LOCAL_REALTIME_CLIENT_ID:
    LOCAL_REALTIME_CLIENT_ID = (
        "local-"
        +
        uuid.uuid4().hex[:12]
    )


# ============================================================
# Alpaca 地址
# ============================================================

MARKET_DATA_BASE_URL = (
    "https://data.alpaca.markets"
)

REALTIME_STREAM_URL = (
    "wss://stream.data.alpaca.markets/v2/iex"
)

TEST_STREAM_URL = (
    "wss://stream.data.alpaca.markets/v2/test"
)

STOCK_SNAPSHOTS_URL = (
    f"{MARKET_DATA_BASE_URL}"
    f"/v2/stocks/snapshots"
)


# ============================================================
# 核心实时观察池
#
# 这里只保留 25 个实时订阅标的。
# 动态扫描池由 universe_manager.py 管理。
# ============================================================

WATCHLIST = [
    # 核心指数 ETF
    "SPY",
    "QQQ",
    "IWM",

    # 大型科技
    "NVDA",
    "AMD",
    "META",
    "MSFT",
    "AAPL",
    "AMZN",
    "GOOGL",
    "TSLA",

    # 半导体与成长股
    "AVGO",
    "SMCI",
    "PLTR",
    "NFLX",

    # 高波动观察
    "COIN",
    "MSTR",

    # 板块 ETF
    "XLK",
    "XLF",
    "XLE",
    "XLV",
    "XLI",
    "SOXX",
    "ARKK",
    "GLD"
]


# ============================================================
# 动态 Snapshot 参数
# ============================================================

# Snapshot 接口单次请求最多提交多少个 symbol
SNAPSHOT_BATCH_SIZE = 100

# 动态 Snapshot 自动刷新频率
DYNAMIC_SNAPSHOT_REFRESH_SECONDS = 60


# ============================================================
# 锁与停止信号
# ============================================================

cache_lock = threading.Lock()

history_refresh_lock = threading.Lock()

dynamic_snapshot_lock = threading.Lock()

dynamic_engine_start_lock = threading.Lock()

stop_event = threading.Event()

dynamic_stop_event = threading.Event()


# ============================================================
# WebSocket 状态
# ============================================================

stream_connected = False

stream_authenticated = False

stream_last_message = "--"

stream_last_error = "--"

stream_last_update = "--"


# ============================================================
# 实时连接控制状态
# ============================================================

realtime_control_lock = threading.Lock()

active_websocket_lock = threading.Lock()

active_websocket = None

realtime_control_monitor_started = False

realtime_control_monitor_lock = threading.Lock()

cloud_lease_holder = ""

cloud_lease_last_heartbeat_monotonic = 0.0

cloud_lease_last_heartbeat_text = "--"

cloud_lease_expires_at_text = "--"

cloud_lease_last_message = (
    "尚未发生本地实时连接接管"
)

cloud_lease_last_error = "--"

local_lease_active = False

local_lease_last_message = (
    "本地尚未申请 Railway 实时连接租约"
)

local_lease_last_error = "--"

local_lease_last_heartbeat = "--"

local_lease_heartbeat_thread_started = False

local_lease_heartbeat_lock = threading.Lock()

local_lease_stop_event = threading.Event()


# ============================================================
# 历史行情状态
# ============================================================

history_refreshing = False

history_last_refresh = "--"

history_last_attempt = "--"

history_last_message = "--"

history_last_error = "--"

history_last_request_id = "--"

history_ready_count = 0


# ============================================================
# 动态 Snapshot 状态
# ============================================================

dynamic_engine_started = False

dynamic_snapshot_refreshing = False

dynamic_snapshot_last_attempt = "--"

dynamic_snapshot_last_refresh = "--"

dynamic_snapshot_last_message = (
    "尚未刷新动态 Snapshot"
)

dynamic_snapshot_last_error = "--"

dynamic_snapshot_ready_count = 0

dynamic_snapshot_symbol_count = 0


# ============================================================
# 市场缓存
#
# 核心 WebSocket 行情与动态 Snapshot 均写入这里。
# market_signal.py 只需要读取这一份统一缓存。
# ============================================================

market_cache = {}


# ============================================================
# 时间工具
# ============================================================

def now_text():
    return datetime.datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def short_time():
    return datetime.datetime.now().strftime(
        "%H:%M:%S"
    )


def monotonic_now():
    return time.monotonic()


def future_text(
    seconds
):
    return (
        datetime.datetime.now()
        +
        datetime.timedelta(
            seconds=
                max(
                    0,
                    float(
                        seconds
                    )
                )
        )
    ).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def latest_market_update():
    candidates = [
        stream_last_update,
        dynamic_snapshot_last_refresh,
        history_last_refresh
    ]

    for value in candidates:
        if value not in [
            None,
            "",
            "--"
        ]:
            return value

    return "--"


# ============================================================
# 运行环境判断
# ============================================================

def is_cloud_runtime():
    return (
        REALTIME_RUNTIME_MODE
        ==
        "cloud"
    )


def is_local_runtime():
    return (
        REALTIME_RUNTIME_MODE
        ==
        "local"
    )


def realtime_control_configured():
    return (
        bool(
            REALTIME_CONTROL_BASE_URL
        )

        and

        bool(
            REALTIME_CONTROL_TOKEN
        )
    )


# ============================================================
# 通用工具
# ============================================================

def credentials_ready():
    invalid_values = {
        "",
        "在这里填写你的 API Key ID",
        "在这里填写你的 Secret Key"
    }

    return (
        ALPACA_API_KEY not in invalid_values
        and ALPACA_SECRET_KEY not in invalid_values
    )


def build_headers():
    return {
        "APCA-API-KEY-ID":
            ALPACA_API_KEY,

        "APCA-API-SECRET-KEY":
            ALPACA_SECRET_KEY
    }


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


def calculate_pct_change(
    current_price,
    previous_close
):
    current_price = safe_float(
        current_price
    )

    previous_close = safe_float(
        previous_close
    )

    if previous_close == 0:
        return 0.0

    return round(
        (
            current_price
            - previous_close
        )
        / previous_close
        * 100,
        2
    )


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
    chunk_size=SNAPSHOT_BATCH_SIZE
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


# ============================================================
# 当前 WebSocket 引用管理
#
# Railway 收到本地接管请求后，需要主动关闭当前连接。
# ============================================================

def set_active_websocket(
    ws
):
    global active_websocket

    with active_websocket_lock:
        active_websocket = ws


def clear_active_websocket(
    ws=None
):
    global active_websocket

    with active_websocket_lock:
        if (
            ws is None

            or

            active_websocket
            is
            ws
        ):
            active_websocket = None


def close_active_websocket(
    reason="主动关闭实时 WebSocket"
):
    global stream_last_message

    with active_websocket_lock:
        ws = active_websocket

    if ws is None:
        return {
            "ok":
                True,

            "message":
                "当前没有需要关闭的实时 WebSocket"
        }

    try:
        stream_last_message = (
            reason
        )

        ws.close()

        return {
            "ok":
                True,

            "message":
                reason
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "关闭实时 WebSocket 时发生异常",

            "detail":
                repr(
                    exc
                )
        }


# ============================================================
# Railway 云端租约状态
# ============================================================

def cloud_lease_active_locked():
    global cloud_lease_holder
    global cloud_lease_last_heartbeat_monotonic
    global cloud_lease_expires_at_text
    global cloud_lease_last_message

    if not cloud_lease_holder:
        return False

    elapsed = (
        monotonic_now()
        -
        cloud_lease_last_heartbeat_monotonic
    )

    if (
        elapsed
        <=
        REALTIME_LEASE_TIMEOUT_SECONDS
    ):
        return True

    previous_holder = (
        cloud_lease_holder
    )

    cloud_lease_holder = ""

    cloud_lease_last_heartbeat_monotonic = (
        0.0
    )

    cloud_lease_expires_at_text = "--"

    cloud_lease_last_message = (
        f"本地租约已超时，"
        f"Railway 将恢复实时连接："
        f"{previous_holder}"
    )

    print(
        ">>> ",
        cloud_lease_last_message
    )

    return False


def cloud_lease_active():
    with realtime_control_lock:
        return cloud_lease_active_locked()


def acquire_cloud_realtime_lease(
    client_id
):
    global cloud_lease_holder
    global cloud_lease_last_heartbeat_monotonic
    global cloud_lease_last_heartbeat_text
    global cloud_lease_expires_at_text
    global cloud_lease_last_message
    global cloud_lease_last_error

    clean_client_id = str(
        client_id
        or
        ""
    ).strip()

    if not clean_client_id:
        return {
            "ok":
                False,

            "message":
                "缺少本地客户端标识"
        }

    if not is_cloud_runtime():
        return {
            "ok":
                False,

            "message":
                "当前实例不是 Railway cloud 模式"
        }

    with realtime_control_lock:
        existing_active = (
            cloud_lease_active_locked()
        )

        if (
            existing_active

            and

            cloud_lease_holder
            !=
            clean_client_id
        ):
            return {
                "ok":
                    False,

                "message":
                    "实时连接目前已被其他本地客户端接管",

                "holder":
                    cloud_lease_holder,

                "expires_at":
                    cloud_lease_expires_at_text
            }

        cloud_lease_holder = (
            clean_client_id
        )

        cloud_lease_last_heartbeat_monotonic = (
            monotonic_now()
        )

        cloud_lease_last_heartbeat_text = (
            now_text()
        )

        cloud_lease_expires_at_text = (
            future_text(
                REALTIME_LEASE_TIMEOUT_SECONDS
            )
        )

        cloud_lease_last_message = (
            f"Railway 已将实时连接租约交给本地客户端："
            f"{clean_client_id}"
        )

        cloud_lease_last_error = "--"

    close_active_websocket(
        reason=(
            "Railway 已收到本地接管请求，"
            "正在释放 Alpaca WebSocket"
        )
    )

    print(
        ">>> ",
        cloud_lease_last_message
    )

    return {
        "ok":
            True,

        "message":
            cloud_lease_last_message,

        "holder":
            clean_client_id,

        "expires_at":
            cloud_lease_expires_at_text,

        "timeout_seconds":
            REALTIME_LEASE_TIMEOUT_SECONDS
    }


def heartbeat_cloud_realtime_lease(
    client_id
):
    global cloud_lease_last_heartbeat_monotonic
    global cloud_lease_last_heartbeat_text
    global cloud_lease_expires_at_text
    global cloud_lease_last_message
    global cloud_lease_last_error

    clean_client_id = str(
        client_id
        or
        ""
    ).strip()

    if not clean_client_id:
        return {
            "ok":
                False,

            "message":
                "缺少本地客户端标识"
        }

    if not is_cloud_runtime():
        return {
            "ok":
                False,

            "message":
                "当前实例不是 Railway cloud 模式"
        }

    with realtime_control_lock:
        active = (
            cloud_lease_active_locked()
        )

        if not active:
            return {
                "ok":
                    False,

                "message":
                    "本地实时连接租约不存在或已过期"
            }

        if (
            cloud_lease_holder
            !=
            clean_client_id
        ):
            return {
                "ok":
                    False,

                "message":
                    "本地客户端标识与当前租约不一致",

                "holder":
                    cloud_lease_holder
            }

        cloud_lease_last_heartbeat_monotonic = (
            monotonic_now()
        )

        cloud_lease_last_heartbeat_text = (
            now_text()
        )

        cloud_lease_expires_at_text = (
            future_text(
                REALTIME_LEASE_TIMEOUT_SECONDS
            )
        )

        cloud_lease_last_message = (
            f"已收到本地实时连接心跳："
            f"{clean_client_id}"
        )

        cloud_lease_last_error = "--"

    return {
        "ok":
            True,

        "message":
            "本地实时连接租约心跳已更新",

        "holder":
            clean_client_id,

        "expires_at":
            cloud_lease_expires_at_text
    }


def release_cloud_realtime_lease(
    client_id
):
    global cloud_lease_holder
    global cloud_lease_last_heartbeat_monotonic
    global cloud_lease_last_heartbeat_text
    global cloud_lease_expires_at_text
    global cloud_lease_last_message
    global cloud_lease_last_error

    clean_client_id = str(
        client_id
        or
        ""
    ).strip()

    if not clean_client_id:
        return {
            "ok":
                False,

            "message":
                "缺少本地客户端标识"
        }

    if not is_cloud_runtime():
        return {
            "ok":
                False,

            "message":
                "当前实例不是 Railway cloud 模式"
        }

    with realtime_control_lock:
        active = (
            cloud_lease_active_locked()
        )

        if not active:
            cloud_lease_last_message = (
                "当前没有本地实时连接租约，"
                "Railway 保持正常运行"
            )

            return {
                "ok":
                    True,

                "message":
                    cloud_lease_last_message
            }

        if (
            cloud_lease_holder
            !=
            clean_client_id
        ):
            return {
                "ok":
                    False,

                "message":
                    "无法归还其他本地客户端持有的租约",

                "holder":
                    cloud_lease_holder
            }

        previous_holder = (
            cloud_lease_holder
        )

        cloud_lease_holder = ""

        cloud_lease_last_heartbeat_monotonic = (
            0.0
        )

        cloud_lease_last_heartbeat_text = "--"

        cloud_lease_expires_at_text = "--"

        cloud_lease_last_message = (
            f"本地客户端已归还实时连接租约，"
            f"Railway 将恢复 Alpaca WebSocket："
            f"{previous_holder}"
        )

        cloud_lease_last_error = "--"

    print(
        ">>> ",
        cloud_lease_last_message
    )

    return {
        "ok":
            True,

        "message":
            cloud_lease_last_message
    }


def realtime_control_monitor_worker():
    global cloud_lease_last_message

    while True:
        if is_cloud_runtime():
            with realtime_control_lock:
                cloud_lease_active_locked()

        time.sleep(
            REALTIME_CONTROL_MONITOR_INTERVAL_SECONDS
        )


def start_realtime_control_monitor():
    global realtime_control_monitor_started

    if not is_cloud_runtime():
        return {
            "ok":
                True,

            "message":
                "当前不是 cloud 模式，无需启动 Railway 租约监控"
        }

    with realtime_control_monitor_lock:
        if realtime_control_monitor_started:
            return {
                "ok":
                    True,

                "message":
                    "Railway 实时连接租约监控已经在运行"
            }

        realtime_control_monitor_started = (
            True
        )

        thread = threading.Thread(
            target=
                realtime_control_monitor_worker,

            daemon=
                True
        )

        thread.start()

    return {
        "ok":
            True,

        "message":
            "Railway 实时连接租约监控已启动"
    }


# ============================================================
# 本地租约客户端
#
# 由本地 Mac 主动调用 Railway 内部 API。
# 对应 API 会在 main.py 中加入。
# ============================================================

def build_realtime_control_url(
    action
):
    return (
        f"{REALTIME_CONTROL_BASE_URL}"
        f"/api/realtime-control/"
        f"{action}"
    )


def post_realtime_control_action(
    action
):
    if not realtime_control_configured():
        return {
            "ok":
                False,

            "message": (
                "本地实时连接接管尚未配置，"
                "缺少 REALTIME_CONTROL_BASE_URL "
                "或 REALTIME_CONTROL_TOKEN"
            )
        }

    payload = {
        "client_id":
            LOCAL_REALTIME_CLIENT_ID,

        "token":
            REALTIME_CONTROL_TOKEN
    }

    try:
        response = requests.post(
            build_realtime_control_url(
                action
            ),

            json=
                payload,

            timeout=
                REALTIME_CONTROL_HTTP_TIMEOUT_SECONDS
        )

        try:
            data = (
                response.json()
            )

        except Exception:
            data = {
                "ok":
                    False,

                "message": (
                    f"Railway 控制接口返回非 JSON 数据，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:1000]
            }

        if (
            response.status_code
            >=
            400
        ):
            data[
                "ok"
            ] = False

        return data

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "连接 Railway 实时控制接口异常",

            "detail":
                repr(
                    exc
                )
        }


def acquire_local_realtime_lease():
    global local_lease_active
    global local_lease_last_message
    global local_lease_last_error

    if not is_local_runtime():
        return {
            "ok":
                True,

            "message":
                "当前不是本地模式，无需申请本地租约"
        }

    if not realtime_control_configured():
        local_lease_active = (
            False
        )

        local_lease_last_message = (
            "未配置 Railway 接管接口，"
            "将使用旧版直连模式"
        )

        local_lease_last_error = (
            "REALTIME_CONTROL_BASE_URL "
            "或 REALTIME_CONTROL_TOKEN 未配置"
        )

        print(
            ">>> ",
            local_lease_last_message
        )

        return {
            "ok":
                True,

            "fallback_direct_mode":
                True,

            "message":
                local_lease_last_message
        }

    result = post_realtime_control_action(
        "acquire"
    )

    if result.get(
        "ok"
    ):
        local_lease_active = (
            True
        )

        local_lease_last_message = (
            "本地已成功接管 Railway 实时连接租约"
        )

        local_lease_last_error = "--"

        print(
            ">>> ",
            local_lease_last_message
        )

        return result

    local_lease_active = (
        False
    )

    local_lease_last_message = (
        result.get(
            "message",
            "本地申请 Railway 实时连接租约失败"
        )
    )

    local_lease_last_error = (
        result.get(
            "detail",
            "--"
        )
    )

    print(
        ">>> ",
        local_lease_last_message
    )

    if (
        local_lease_last_error
        not in [
            "",
            "--"
        ]
    ):
        print(
            ">>> ",
            local_lease_last_error
        )

    return result


def send_local_realtime_heartbeat():
    global local_lease_active
    global local_lease_last_message
    global local_lease_last_error
    global local_lease_last_heartbeat

    if not realtime_control_configured():
        return {
            "ok":
                False,

            "message":
                "未配置 Railway 实时控制接口"
        }

    result = post_realtime_control_action(
        "heartbeat"
    )

    if result.get(
        "ok"
    ):
        local_lease_active = (
            True
        )

        local_lease_last_heartbeat = (
            now_text()
        )

        local_lease_last_message = (
            "本地实时连接租约心跳正常"
        )

        local_lease_last_error = "--"

        return result

    local_lease_active = (
        False
    )

    local_lease_last_message = (
        result.get(
            "message",
            "本地实时连接租约心跳失败"
        )
    )

    local_lease_last_error = (
        result.get(
            "detail",
            "--"
        )
    )

    return result


def release_local_realtime_lease():
    global local_lease_active
    global local_lease_last_message
    global local_lease_last_error

    local_lease_stop_event.set()

    if not is_local_runtime():
        return {
            "ok":
                True,

            "message":
                "当前不是本地模式，无需归还租约"
        }

    if not realtime_control_configured():
        local_lease_active = (
            False
        )

        return {
            "ok":
                True,

            "message":
                "未配置 Railway 接管接口，无需归还租约"
        }

    result = post_realtime_control_action(
        "release"
    )

    local_lease_active = (
        False
    )

    if result.get(
        "ok"
    ):
        local_lease_last_message = (
            "本地已归还 Railway 实时连接租约"
        )

        local_lease_last_error = "--"

        print(
            ">>> ",
            local_lease_last_message
        )

        return result

    local_lease_last_message = (
        result.get(
            "message",
            "归还 Railway 实时连接租约失败"
        )
    )

    local_lease_last_error = (
        result.get(
            "detail",
            "--"
        )
    )

    return result


def local_realtime_heartbeat_worker():
    while not local_lease_stop_event.is_set():
        local_lease_stop_event.wait(
            REALTIME_HEARTBEAT_INTERVAL_SECONDS
        )

        if local_lease_stop_event.is_set():
            break

        result = (
            send_local_realtime_heartbeat()
        )

        if result.get(
            "ok"
        ):
            continue

        print(
            ">>> 本地实时连接租约心跳异常：",
            result.get(
                "message",
                "--"
            )
        )

        reacquire_result = (
            acquire_local_realtime_lease()
        )

        if not reacquire_result.get(
            "ok"
        ):
            print(
                ">>> 本地重新申请实时连接租约失败：",
                reacquire_result.get(
                    "message",
                    "--"
                )
            )


def start_local_realtime_heartbeat():
    global local_lease_heartbeat_thread_started

    if not is_local_runtime():
        return {
            "ok":
                True,

            "message":
                "当前不是本地模式，无需启动心跳线程"
        }

    if not realtime_control_configured():
        return {
            "ok":
                True,

            "message":
                "未配置 Railway 接管接口，使用旧版直连模式"
        }

    with local_lease_heartbeat_lock:
        if local_lease_heartbeat_thread_started:
            return {
                "ok":
                    True,

                "message":
                    "本地实时连接租约心跳线程已经在运行"
            }

        local_lease_heartbeat_thread_started = (
            True
        )

        local_lease_stop_event.clear()

        thread = threading.Thread(
            target=
                local_realtime_heartbeat_worker,

            daemon=
                True
        )

        thread.start()

    return {
        "ok":
            True,

        "message":
            "本地实时连接租约心跳线程已启动"
    }


def cleanup_local_realtime_control():
    try:
        close_active_websocket(
            reason=
                "本地程序退出，正在关闭 Alpaca WebSocket"
        )

    except Exception:
        pass

    try:
        release_local_realtime_lease()

    except Exception:
        pass


atexit.register(
    cleanup_local_realtime_control
)


# ============================================================
# 判断当前实例是否可以打开 Alpaca WebSocket
# ============================================================

def realtime_stream_allowed(
    test_mode=False
):
    if test_mode:
        return True

    if is_cloud_runtime():
        return (
            not
            cloud_lease_active()
        )

    return True


# ============================================================
# 实时控制状态
# ============================================================

def get_realtime_control_status():
    with realtime_control_lock:
        lease_active = (
            cloud_lease_active_locked()

            if is_cloud_runtime()

            else False
        )

        holder = (
            cloud_lease_holder
        )

        expires_at = (
            cloud_lease_expires_at_text
        )

        heartbeat = (
            cloud_lease_last_heartbeat_text
        )

        message = (
            cloud_lease_last_message
        )

        error = (
            cloud_lease_last_error
        )

    return {
        "runtime_mode":
            REALTIME_RUNTIME_MODE,

        "is_cloud_runtime":
            is_cloud_runtime(),

        "is_local_runtime":
            is_local_runtime(),

        "control_configured":
            realtime_control_configured(),

        "cloud_lease_active":
            lease_active,

        "cloud_lease_holder":
            holder,

        "cloud_lease_last_heartbeat":
            heartbeat,

        "cloud_lease_expires_at":
            expires_at,

        "cloud_lease_last_message":
            message,

        "cloud_lease_last_error":
            error,

        "local_client_id":
            LOCAL_REALTIME_CLIENT_ID,

        "local_lease_active":
            local_lease_active,

        "local_lease_last_heartbeat":
            local_lease_last_heartbeat,

        "local_lease_last_message":
            local_lease_last_message,

        "local_lease_last_error":
            local_lease_last_error,

        "stream_allowed":
            realtime_stream_allowed(
                test_mode=
                    False
            ),

        "lease_timeout_seconds":
            REALTIME_LEASE_TIMEOUT_SECONDS,

        "heartbeat_interval_seconds":
            REALTIME_HEARTBEAT_INTERVAL_SECONDS
    }


# ============================================================
# 初始化单只股票缓存
# ============================================================

def ensure_symbol_cache(
    symbol
):
    clean_symbol = str(
        symbol
    ).strip().upper()

    if not clean_symbol:
        return

    with cache_lock:
        if clean_symbol not in market_cache:
            market_cache[
                clean_symbol
            ] = {
                "symbol":
                    clean_symbol,

                "price":
                    0.0,

                "previous_close":
                    0.0,

                "change_pct":
                    0.0,

                "open":
                    0.0,

                "high":
                    0.0,

                "low":
                    0.0,

                "close":
                    0.0,

                "volume":
                    0,

                "timestamp":
                    "--",

                "updated_at":
                    "--",

                "source":
                    "尚未更新"
            }


# ============================================================
# 读取历史日线
# ============================================================

def fetch_daily_bars(
    symbols=None,
    lookback_days=40
):
    if not credentials_ready():
        return {
            "ok":
                False,

            "message":
                "尚未填写 Alpaca API Key",

            "detail": (
                "请打开本地 .env 文件，填写 "
                "ALPACA_API_KEY 和 ALPACA_SECRET_KEY。"
            ),

            "request_id":
                "--",

            "bars":
                {}
        }

    selected_symbols = unique_symbols(
        symbols or WATCHLIST
    )

    end_time = datetime.datetime.now(
        datetime.timezone.utc
    )

    start_time = (
        end_time
        - datetime.timedelta(
            days=lookback_days
        )
    )

    url = (
        f"{MARKET_DATA_BASE_URL}"
        f"/v2/stocks/bars"
    )

    params = {
        "symbols":
            ",".join(
                selected_symbols
            ),

        "timeframe":
            "1Day",

        "start":
            start_time.isoformat(),

        "end":
            end_time.isoformat(),

        "feed":
            "iex",

        "adjustment":
            "raw",

        "limit":
            10000
    }

    try:
        response = requests.get(
            url,
            headers=build_headers(),
            params=params,
            timeout=30
        )

        request_id = response.headers.get(
            "X-Request-ID",
            "--"
        )

        if response.status_code != 200:
            return {
                "ok":
                    False,

                "message": (
                    "读取 Alpaca 历史行情失败，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:1000],

                "request_id":
                    request_id,

                "bars":
                    {}
            }

        data = response.json()

        return {
            "ok":
                True,

            "message":
                "Alpaca 历史行情读取成功",

            "detail":
                "--",

            "request_id":
                request_id,

            "bars":
                data.get(
                    "bars",
                    {}
                )
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "读取 Alpaca 历史行情异常",

            "detail":
                repr(
                    exc
                ),

            "request_id":
                "--",

            "bars":
                {}
        }


# ============================================================
# 核心观察池历史初始化
# ============================================================

def initialize_cache_from_history():
    global history_refreshing
    global history_last_refresh
    global history_last_attempt
    global history_last_message
    global history_last_error
    global history_last_request_id
    global history_ready_count

    acquired = history_refresh_lock.acquire(
        blocking=False
    )

    if not acquired:
        history_last_message = (
            "历史行情正在刷新，请稍后再试"
        )

        return {
            "ok":
                False,

            "message":
                history_last_message,

            "detail":
                "历史刷新任务尚未结束"
        }

    history_refreshing = True

    history_last_attempt = (
        now_text()
    )

    try:
        print("=" * 76)

        print(
            "曜衡 AI 投研台：刷新核心观察池历史行情"
        )

        print("=" * 76)

        result = fetch_daily_bars(
            symbols=WATCHLIST
        )

        history_last_message = (
            result.get(
                "message",
                "--"
            )
        )

        history_last_request_id = (
            result.get(
                "request_id",
                "--"
            )
        )

        print(
            "状态：",
            history_last_message
        )

        if not result.get(
            "ok"
        ):
            history_last_error = (
                result.get(
                    "detail",
                    "--"
                )
            )

            print(
                "详细信息：",
                history_last_error
            )

            return result

        history_last_error = "--"

        bars = result.get(
            "bars",
            {}
        )

        refreshed_at = now_text()

        initialized_count = 0

        for symbol in WATCHLIST:
            ensure_symbol_cache(
                symbol
            )

            symbol_bars = (
                bars.get(
                    symbol,
                    []
                )
            )

            if not symbol_bars:
                print(
                    f"{symbol:<6} 没有读取到历史数据"
                )

                continue

            latest_bar = (
                symbol_bars[-1]
            )

            previous_bar = (
                symbol_bars[-2]

                if len(
                    symbol_bars
                ) >= 2

                else latest_bar
            )

            close_price = safe_float(
                latest_bar.get(
                    "c"
                )
            )

            previous_close = safe_float(
                previous_bar.get(
                    "c"
                )
            )

            with cache_lock:
                market_cache[
                    symbol
                ] = {
                    "symbol":
                        symbol,

                    "price":
                        close_price,

                    "previous_close":
                        previous_close,

                    "change_pct":
                        calculate_pct_change(
                            close_price,
                            previous_close
                        ),

                    "open":
                        safe_float(
                            latest_bar.get(
                                "o"
                            )
                        ),

                    "high":
                        safe_float(
                            latest_bar.get(
                                "h"
                            )
                        ),

                    "low":
                        safe_float(
                            latest_bar.get(
                                "l"
                            )
                        ),

                    "close":
                        close_price,

                    "volume":
                        safe_int(
                            latest_bar.get(
                                "v"
                            )
                        ),

                    "timestamp":
                        latest_bar.get(
                            "t",
                            "--"
                        ),

                    "updated_at":
                        refreshed_at,

                    "source":
                        "核心池历史日线"
                }

            initialized_count += 1

            print(
                f"{symbol:<6}"
                f" 收盘={close_price:<10}"
                f" 前收={previous_close:<10}"
                f" 涨跌幅="
                f"{calculate_pct_change(close_price, previous_close):>7}%"
            )

        history_ready_count = (
            initialized_count
        )

        history_last_refresh = (
            refreshed_at
        )

        history_last_message = (
            f"核心池历史行情刷新成功，"
            f"已更新 {initialized_count} / "
            f"{len(WATCHLIST)} 个标的"
        )

        print()

        print(
            history_last_message
        )

        print("=" * 76)

        return {
            "ok":
                True,

            "message":
                history_last_message,

            "detail":
                "--",

            "history_last_refresh":
                history_last_refresh,

            "history_ready_count":
                history_ready_count
        }

    except Exception as exc:
        history_last_error = (
            repr(
                exc
            )
        )

        history_last_message = (
            "历史行情刷新异常"
        )

        return {
            "ok":
                False,

            "message":
                history_last_message,

            "detail":
                history_last_error
        }

    finally:
        history_refreshing = False

        history_refresh_lock.release()


# ============================================================
# 批量读取 Alpaca Snapshot
# ============================================================

def fetch_stock_snapshots(
    symbols
):
    if not credentials_ready():
        return {
            "ok":
                False,

            "message":
                "尚未填写 Alpaca API Key",

            "detail": (
                "请打开本地 .env 文件，填写 "
                "ALPACA_API_KEY 和 ALPACA_SECRET_KEY。"
            ),

            "snapshots":
                {}
        }

    selected_symbols = unique_symbols(
        symbols
    )

    if not selected_symbols:
        return {
            "ok":
                True,

            "message":
                "没有需要读取的 Snapshot 标的",

            "detail":
                "--",

            "snapshots":
                {}
        }

    all_snapshots = {}

    for batch in chunk_symbols(
        selected_symbols
    ):
        try:
            response = requests.get(
                STOCK_SNAPSHOTS_URL,

                headers=
                    build_headers(),

                params={
                    "symbols":
                        ",".join(
                            batch
                        ),

                    "feed":
                        "iex"
                },

                timeout=
                    30
            )

            if response.status_code != 200:
                return {
                    "ok":
                        False,

                    "message": (
                        "读取 Alpaca Snapshot 失败，"
                        f"状态码 {response.status_code}"
                    ),

                    "detail":
                        response.text[:1000],

                    "snapshots":
                        all_snapshots
                }

            data = response.json()

            snapshots = (
                data.get(
                    "snapshots"
                )

                if isinstance(
                    data,
                    dict
                )

                and isinstance(
                    data.get(
                        "snapshots"
                    ),
                    dict
                )

                else data
            )

            if isinstance(
                snapshots,
                dict
            ):
                all_snapshots.update(
                    snapshots
                )

        except Exception as exc:
            return {
                "ok":
                    False,

                "message":
                    "读取 Alpaca Snapshot 异常",

                "detail":
                    repr(
                        exc
                    ),

                "snapshots":
                    all_snapshots
            }

    return {
        "ok":
            True,

        "message": (
            f"已读取 {len(all_snapshots)} "
            f"只股票的 Snapshot"
        ),

        "detail":
            "--",

        "snapshots":
            all_snapshots
    }


# ============================================================
# 将 Snapshot 写入统一缓存
# ============================================================

def update_cache_from_snapshot(
    symbol,
    snapshot
):
    clean_symbol = str(
        symbol
    ).strip().upper()

    if not clean_symbol:
        return False

    if not isinstance(
        snapshot,
        dict
    ):
        return False

    ensure_symbol_cache(
        clean_symbol
    )

    minute_bar = (
        snapshot.get(
            "minuteBar"
        )

        or

        snapshot.get(
            "minute_bar"
        )

        or

        {}
    )

    daily_bar = (
        snapshot.get(
            "dailyBar"
        )

        or

        snapshot.get(
            "daily_bar"
        )

        or

        {}
    )

    previous_daily_bar = (
        snapshot.get(
            "prevDailyBar"
        )

        or

        snapshot.get(
            "prev_daily_bar"
        )

        or

        {}
    )

    latest_trade = (
        snapshot.get(
            "latestTrade"
        )

        or

        snapshot.get(
            "latest_trade"
        )

        or

        {}
    )

    price = (
        safe_float(
            minute_bar.get(
                "c"
            )
        )

        or

        safe_float(
            latest_trade.get(
                "p"
            )
        )

        or

        safe_float(
            daily_bar.get(
                "c"
            )
        )
    )

    previous_close = safe_float(
        previous_daily_bar.get(
            "c"
        )
    )

    open_price = safe_float(
        daily_bar.get(
            "o"
        )
    )

    high_price = safe_float(
        daily_bar.get(
            "h"
        )
    )

    low_price = safe_float(
        daily_bar.get(
            "l"
        )
    )

    close_price = (
        safe_float(
            daily_bar.get(
                "c"
            )
        )

        or

        price
    )

    volume = safe_int(
        daily_bar.get(
            "v"
        )
    )

    timestamp = (
        minute_bar.get(
            "t"
        )

        or

        latest_trade.get(
            "t"
        )

        or

        daily_bar.get(
            "t"
        )

        or

        "--"
    )

    updated_at = (
        now_text()
    )

    if price <= 0:
        return False

    with cache_lock:
        current_item = (
            market_cache.get(
                clean_symbol,
                {}
            )
        )

        current_source = (
            current_item.get(
                "source",
                ""
            )
        )

        # 核心标的刚收到 WebSocket 实时分钟线时，
        # 不使用 Snapshot 覆盖更及时的数据。
        if (
            clean_symbol in WATCHLIST

            and

            current_source
            ==
            "IEX 实时分钟线"
        ):
            return True

        market_cache[
            clean_symbol
        ] = {
            "symbol":
                clean_symbol,

            "price":
                price,

            "previous_close":
                previous_close,

            "change_pct":
                calculate_pct_change(
                    price,
                    previous_close
                ),

            "open":
                open_price,

            "high":
                high_price,

            "low":
                low_price,

            "close":
                close_price,

            "volume":
                volume,

            "timestamp":
                timestamp,

            "updated_at":
                updated_at,

            "source":
                "Alpaca 动态 Snapshot"
        }

    return True


# ============================================================
# 获取动态扫描池
#
# 使用函数内部 import，避免循环导入。
# ============================================================

def get_dynamic_scan_symbols():
    try:
        import universe_manager

        return unique_symbols(
            universe_manager.get_scan_universe()
        )

    except Exception:
        return list(
            WATCHLIST
        )


# ============================================================
# 刷新动态扫描池 Snapshot
# ============================================================

def refresh_dynamic_snapshots(
    symbols=None
):
    global dynamic_snapshot_refreshing
    global dynamic_snapshot_last_attempt
    global dynamic_snapshot_last_refresh
    global dynamic_snapshot_last_message
    global dynamic_snapshot_last_error
    global dynamic_snapshot_ready_count
    global dynamic_snapshot_symbol_count

    acquired = dynamic_snapshot_lock.acquire(
        blocking=False
    )

    if not acquired:
        return {
            "ok":
                False,

            "message":
                "动态 Snapshot 正在刷新，请稍后再试"
        }

    dynamic_snapshot_refreshing = True

    dynamic_snapshot_last_attempt = (
        now_text()
    )

    try:
        selected_symbols = unique_symbols(
            symbols

            if symbols is not None

            else get_dynamic_scan_symbols()
        )

        dynamic_snapshot_symbol_count = (
            len(
                selected_symbols
            )
        )

        result = fetch_stock_snapshots(
            selected_symbols
        )

        if not result.get(
            "ok"
        ):
            dynamic_snapshot_last_error = (
                result.get(
                    "detail",
                    "--"
                )
            )

            dynamic_snapshot_last_message = (
                result.get(
                    "message",
                    "动态 Snapshot 刷新失败"
                )
            )

            return result

        snapshots = result.get(
            "snapshots",
            {}
        )

        updated_count = 0

        for symbol, snapshot in snapshots.items():
            success = update_cache_from_snapshot(
                symbol,
                snapshot
            )

            if success:
                updated_count += 1

        dynamic_snapshot_ready_count = (
            updated_count
        )

        dynamic_snapshot_last_refresh = (
            now_text()
        )

        dynamic_snapshot_last_error = "--"

        dynamic_snapshot_last_message = (
            f"动态 Snapshot 刷新成功，"
            f"已更新 {updated_count} / "
            f"{len(selected_symbols)} 个标的"
        )

        print("=" * 76)

        print(
            "曜衡 AI 投研台：动态 Snapshot 刷新"
        )

        print("=" * 76)

        print(
            dynamic_snapshot_last_message
        )

        print("=" * 76)

        return {
            "ok":
                True,

            "message":
                dynamic_snapshot_last_message,

            "dynamic_snapshot_last_refresh":
                dynamic_snapshot_last_refresh,

            "dynamic_snapshot_ready_count":
                dynamic_snapshot_ready_count,

            "dynamic_snapshot_symbol_count":
                dynamic_snapshot_symbol_count
        }

    except Exception as exc:
        dynamic_snapshot_last_error = (
            repr(
                exc
            )
        )

        dynamic_snapshot_last_message = (
            "动态 Snapshot 刷新异常"
        )

        return {
            "ok":
                False,

            "message":
                dynamic_snapshot_last_message,

            "detail":
                dynamic_snapshot_last_error
        }

    finally:
        dynamic_snapshot_refreshing = False

        dynamic_snapshot_lock.release()


# ============================================================
# 动态 Snapshot 后台线程
# ============================================================

def dynamic_snapshot_worker():
    refresh_dynamic_snapshots()

    while not dynamic_stop_event.is_set():
        dynamic_stop_event.wait(
            DYNAMIC_SNAPSHOT_REFRESH_SECONDS
        )

        if dynamic_stop_event.is_set():
            break

        refresh_dynamic_snapshots()


def start_dynamic_snapshot_engine():
    global dynamic_engine_started
    global dynamic_snapshot_last_message

    with dynamic_engine_start_lock:
        if dynamic_engine_started:
            return {
                "ok":
                    True,

                "message":
                    "动态 Snapshot 引擎已经在运行"
            }

        dynamic_engine_started = (
            True
        )

        dynamic_stop_event.clear()

        thread = threading.Thread(
            target=
                dynamic_snapshot_worker,

            daemon=
                True
        )

        thread.start()

        dynamic_snapshot_last_message = (
            "动态 Snapshot 引擎已启动"
        )

        return {
            "ok":
                True,

            "message":
                dynamic_snapshot_last_message
        }


def stop_dynamic_snapshot_engine():
    global dynamic_engine_started
    global dynamic_snapshot_last_message

    dynamic_stop_event.set()

    dynamic_engine_started = (
        False
    )

    dynamic_snapshot_last_message = (
        "动态 Snapshot 引擎已暂停"
    )

    return {
        "ok":
            True,

        "message":
            dynamic_snapshot_last_message
    }


# ============================================================
# 网页端主动刷新函数
# ============================================================

def refresh_market_data():
    history_result = (
        initialize_cache_from_history()
    )

    dynamic_result = (
        refresh_dynamic_snapshots()
    )

    return {
        "ok":
            (
                history_result.get(
                    "ok",
                    False
                )

                or

                dynamic_result.get(
                    "ok",
                    False
                )
            ),

        "message": (
            f"{history_result.get('message', '--')}；"
            f"{dynamic_result.get('message', '--')}"
        ),

        "history":
            history_result,

        "dynamic_snapshot":
            dynamic_result,

        "snapshot":
            get_market_snapshot()
    }


# ============================================================
# 更新核心池实时分钟线缓存
# ============================================================

def update_cache_from_minute_bar(
    message
):
    global stream_last_update

    symbol = (
        message.get(
            "S",
            "--"
        )
    )

    if symbol == "--":
        return

    ensure_symbol_cache(
        symbol
    )

    close_price = safe_float(
        message.get(
            "c"
        )
    )

    updated_at = (
        now_text()
    )

    with cache_lock:
        current_item = (
            market_cache.get(
                symbol,
                {}
            )
        )

        previous_close = safe_float(
            current_item.get(
                "previous_close"
            )
        )

        market_cache[
            symbol
        ] = {
            "symbol":
                symbol,

            "price":
                close_price,

            "previous_close":
                previous_close,

            "change_pct":
                calculate_pct_change(
                    close_price,
                    previous_close
                ),

            "open":
                safe_float(
                    message.get(
                        "o"
                    )
                ),

            "high":
                safe_float(
                    message.get(
                        "h"
                    )
                ),

            "low":
                safe_float(
                    message.get(
                        "l"
                    )
                ),

            "close":
                close_price,

            "volume":
                safe_int(
                    message.get(
                        "v"
                    )
                ),

            "timestamp":
                message.get(
                    "t",
                    "--"
                ),

            "updated_at":
                updated_at,

            "source":
                "IEX 实时分钟线"
        }

    stream_last_update = (
        updated_at
    )

    print(
        f"[{short_time()}] "
        f"实时分钟线 | "
        f"{symbol:<6} | "
        f"收盘={close_price:<10} | "
        f"成交量={message.get('v', 0):<10} | "
        f"涨跌幅="
        f"{calculate_pct_change(close_price, previous_close):>7}%"
    )


# ============================================================
# 全天测试流消息
# ============================================================

def print_test_trade(
    message
):
    print(
        f"[{short_time()}] "
        f"测试流收到消息 | "
        f"symbol={message.get('S', '--')} | "
        f"price={message.get('p', '--')} | "
        f"size={message.get('s', '--')} | "
        f"time={message.get('t', '--')}"
    )


# ============================================================
# WebSocket 订阅
# ============================================================

def subscribe_realtime_bars(
    ws
):
    subscription = {
        "action":
            "subscribe",

        "bars":
            WATCHLIST
    }

    ws.send(
        json.dumps(
            subscription
        )
    )

    print(
        ">>> 已发送核心池实时分钟线订阅请求"
    )

    print(
        ">>> 核心实时观察池：",
        ", ".join(
            WATCHLIST
        )
    )


def subscribe_test_stream(
    ws
):
    subscription = {
        "action":
            "subscribe",

        "trades": [
            "FAKEPACA"
        ]
    }

    ws.send(
        json.dumps(
            subscription
        )
    )

    print(
        ">>> 已订阅全天测试流：FAKEPACA"
    )


# ============================================================
# WebSocket 回调
# ============================================================

def on_open(
    ws
):
    global stream_connected
    global stream_authenticated
    global stream_last_message
    global stream_last_error

    stream_connected = (
        True
    )

    stream_authenticated = (
        False
    )

    stream_last_message = (
        "WebSocket 已连接，正在认证"
    )

    stream_last_error = "--"

    print("=" * 76)

    print(
        ">>> WebSocket 已连接"
    )

    print(
        ">>> 正在进行 Alpaca 身份认证"
    )

    auth_message = {
        "action":
            "auth",

        "key":
            ALPACA_API_KEY,

        "secret":
            ALPACA_SECRET_KEY
    }

    ws.send(
        json.dumps(
            auth_message
        )
    )


def on_message(
    ws,
    raw_message
):
    global stream_authenticated
    global stream_last_message
    global stream_last_error

    try:
        messages = json.loads(
            raw_message
        )

    except Exception as exc:
        stream_last_error = (
            repr(
                exc
            )
        )

        print(
            ">>> 无法解析 WebSocket 消息：",
            stream_last_error
        )

        return

    if not isinstance(
        messages,
        list
    ):
        messages = [
            messages
        ]

    for message in messages:
        message_type = (
            message.get(
                "T"
            )
        )

        message_text = (
            message.get(
                "msg"
            )
        )

        if (
            message_type == "success"
            and message_text == "connected"
        ):
            stream_last_message = (
                "WebSocket 连接成功"
            )

            print(
                ">>> Alpaca WebSocket 连接成功"
            )

            continue

        if (
            message_type == "success"
            and message_text == "authenticated"
        ):
            stream_authenticated = (
                True
            )

            stream_last_message = (
                "WebSocket 认证成功"
            )

            stream_last_error = "--"

            print(
                ">>> Alpaca WebSocket 认证成功"
            )

            if ws.url.endswith(
                "/test"
            ):
                subscribe_test_stream(
                    ws
                )

            else:
                subscribe_realtime_bars(
                    ws
                )

            continue

        if message_type == "subscription":
            stream_last_message = (
                "实时行情订阅成功"
            )

            print(
                ">>> Alpaca 实时行情订阅成功"
            )

            print(
                ">>> 订阅确认：",
                message
            )

            print("=" * 76)

            continue

        if message_type == "error":
            stream_last_error = (
                str(
                    message
                )
            )

            stream_last_message = (
                "WebSocket 返回错误"
            )

            print(
                ">>> Alpaca WebSocket 返回错误：",
                message
            )

            continue

        if message_type in [
            "b",
            "u"
        ]:
            update_cache_from_minute_bar(
                message
            )

            continue

        if message_type == "t":
            print_test_trade(
                message
            )

            continue


def on_error(
    ws,
    error
):
    global stream_last_error
    global stream_last_message

    stream_last_error = (
        repr(
            error
        )
    )

    stream_last_message = (
        "WebSocket 异常"
    )

    print(
        ">>> WebSocket 异常：",
        stream_last_error
    )


def on_close(
    ws,
    close_status_code,
    close_message
):
    global stream_connected
    global stream_authenticated
    global stream_last_message

    stream_connected = (
        False
    )

    stream_authenticated = (
        False
    )

    if (
        is_cloud_runtime()

        and

        cloud_lease_active()
    ):
        stream_last_message = (
            "Railway 实时 WebSocket 已暂停，"
            "当前由本地开发环境临时接管"
        )

    else:
        stream_last_message = (
            "WebSocket 已断开"
        )

    print(
        ">>> WebSocket 已断开 | "
        f"code={close_status_code} | "
        f"message={close_message}"
    )


# ============================================================
# WebSocket 主循环
# ============================================================

def run_stream(
    test_mode=False
):
    global stream_last_message

    if not credentials_ready():
        print(
            "尚未填写 Alpaca API Key。"
        )

        print(
            "请先打开本地 .env 文件，填写："
        )

        print(
            "ALPACA_API_KEY"
        )

        print(
            "ALPACA_SECRET_KEY"
        )

        return

    if is_cloud_runtime():
        start_realtime_control_monitor()

    if (
        is_local_runtime()

        and

        not test_mode
    ):
        acquire_result = (
            acquire_local_realtime_lease()
        )

        if not acquire_result.get(
            "ok"
        ):
            print(
                ">>> 本地未能接管 Railway 实时连接。"
            )

            print(
                ">>> 为避免 Alpaca WebSocket 重复连接，"
                "本地实时行情线程不会启动。"
            )

            return

        start_local_realtime_heartbeat()

        if realtime_control_configured():
            print(
                ">>> Railway 已释放实时连接，"
                "本地将在 1 秒后连接 Alpaca。"
            )

            time.sleep(
                1
            )

    stream_url = (
        TEST_STREAM_URL

        if test_mode

        else REALTIME_STREAM_URL
    )

    if test_mode:
        print(
            ">>> 当前模式：全天测试流"
        )

    else:
        print(
            ">>> 当前模式：核心池真实 IEX 实时分钟线"
        )

        print(
            ">>> 动态股票池使用 HTTP Snapshot 补充"
        )

        print(
            ">>> 运行环境：",
            REALTIME_RUNTIME_MODE
        )

    try:
        while not stop_event.is_set():
            if not realtime_stream_allowed(
                test_mode=
                    test_mode
            ):
                stream_last_message = (
                    "Railway 实时 WebSocket 已暂停，"
                    "当前由本地开发环境临时接管"
                )

                time.sleep(
                    1
                )

                continue

            ws = None

            try:
                ws = websocket.WebSocketApp(
                    stream_url,

                    on_open=
                        on_open,

                    on_message=
                        on_message,

                    on_error=
                        on_error,

                    on_close=
                        on_close
                )

                set_active_websocket(
                    ws
                )

                ws.run_forever(
                    ping_interval=
                        20,

                    ping_timeout=
                        10
                )

            except KeyboardInterrupt:
                stop_event.set()

                break

            except Exception as exc:
                print(
                    ">>> WebSocket 主循环异常：",
                    repr(
                        exc
                    )
                )

            finally:
                clear_active_websocket(
                    ws
                )

            if stop_event.is_set():
                break

            if (
                is_cloud_runtime()

                and

                cloud_lease_active()
            ):
                print(
                    ">>> Railway 实时连接已暂停，"
                    "等待本地租约归还或超时。"
                )

                time.sleep(
                    1
                )

                continue

            print(
                ">>> 连接已断开，5 秒后自动重连"
            )

            time.sleep(
                5
            )

    finally:
        if (
            is_local_runtime()

            and

            not test_mode
        ):
            release_local_realtime_lease()


def stop_realtime_stream():
    stop_event.set()

    close_active_websocket(
        reason=
            "已收到停止实时 WebSocket 请求"
    )

    return {
        "ok":
            True,

        "message":
            "实时 WebSocket 停止请求已发送"
    }


# ============================================================
# 提供给其他模块读取
# ============================================================

def get_market_snapshot():
    with cache_lock:
        return {
            symbol:
                dict(
                    data
                )

            for symbol, data
            in market_cache.items()
        }


def get_stream_status():
    return {
        "connected":
            stream_connected,

        "authenticated":
            stream_authenticated,

        "last_message":
            stream_last_message,

        "last_update":
            latest_market_update(),

        "last_error":
            stream_last_error,

        "realtime_last_update":
            stream_last_update,

        "history_refreshing":
            history_refreshing,

        "history_last_attempt":
            history_last_attempt,

        "history_last_refresh":
            history_last_refresh,

        "history_last_message":
            history_last_message,

        "history_last_error":
            history_last_error,

        "history_last_request_id":
            history_last_request_id,

        "history_ready_count":
            history_ready_count,

        "watchlist_count":
            len(
                WATCHLIST
            ),

        "dynamic_engine_started":
            dynamic_engine_started,

        "dynamic_snapshot_refreshing":
            dynamic_snapshot_refreshing,

        "dynamic_snapshot_last_attempt":
            dynamic_snapshot_last_attempt,

        "dynamic_snapshot_last_refresh":
            dynamic_snapshot_last_refresh,

        "dynamic_snapshot_last_message":
            dynamic_snapshot_last_message,

        "dynamic_snapshot_last_error":
            dynamic_snapshot_last_error,

        "dynamic_snapshot_ready_count":
            dynamic_snapshot_ready_count,

        "dynamic_snapshot_symbol_count":
            dynamic_snapshot_symbol_count,

        "cache_symbol_count":
            len(
                market_cache
            ),

        "realtime_control":
            get_realtime_control_status()
    }


# ============================================================
# 独立测试模式
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description=(
            "曜衡 AI 投研台 Alpaca Market Data 模块"
        )
    )

    parser.add_argument(
        "--test",

        action=
            "store_true",

        help=(
            "连接 Alpaca 全天测试流"
        )
    )

    args = parser.parse_args()

    print("=" * 76)

    print(
        "曜衡 AI 投研台：Alpaca Market Data 模块"
    )

    print("=" * 76)

    print(
        "运行环境：",
        REALTIME_RUNTIME_MODE
    )

    print(
        "本地客户端标识：",
        LOCAL_REALTIME_CLIENT_ID
    )

    if not credentials_ready():
        print(
            "尚未填写 Alpaca API Key。"
        )

        print(
            "请打开本地 .env 文件填写凭证。"
        )

        return

    if not args.test:
        initialize_cache_from_history()

        start_dynamic_snapshot_engine()

    print()

    print(
        "按 Control + C 可以停止程序。"
    )

    print()

    try:
        run_stream(
            test_mode=
                args.test
        )

    except KeyboardInterrupt:
        stop_event.set()

        dynamic_stop_event.set()

        close_active_websocket(
            reason=
                "用户按下 Control + C，正在关闭实时连接"
        )

        release_local_realtime_lease()

        print()

        print(
            ">>> 已停止 Alpaca Market Data 模块"
        )


if __name__ == "__main__":
    main()
