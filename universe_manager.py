import copy
import datetime
import threading
import time

import requests

import market_data


# ============================================================
# 曜衡 AI 投研台
# 动态股票池管理器
#
# 功能：
# 1. 保留核心观察标的
# 2. 从 Alpaca 读取活跃股
# 3. 从 Alpaca 读取涨幅榜和跌幅榜
# 4. 自动生成用于市场扫描的动态股票池
# 5. 定期刷新，并向其他模块提供统一读取接口
#
# 注意：
# - 这里维护的是“扫描池”
# - 不会将全部股票直接订阅到 WebSocket
# - WebSocket 实时订阅池仍由 market_data.py 管理
#
# 当前仅用于研究与模拟分析，不涉及真实交易。
# ============================================================


# ============================================================
# 参数设置
# ============================================================

# 动态扫描池最多保留多少只股票
MAX_SCAN_SYMBOLS = 100

# Alpaca 活跃股接口最多读取多少只
MOST_ACTIVE_TOP = 60

# Alpaca 涨幅榜和跌幅榜分别读取多少只
MOVERS_TOP = 30

# 后台自动刷新间隔：
# 当前设置为每 30 分钟刷新一次动态股票池
UNIVERSE_REFRESH_SECONDS = 30 * 60

# HTTP 请求超时
REQUEST_TIMEOUT_SECONDS = 30


# ============================================================
# 核心观察池
#
# 这些标的始终保留在扫描池中。
# 当前直接继承 market_data.py 中的 WATCHLIST。
# ============================================================

CORE_SYMBOLS = list(
    market_data.WATCHLIST
)


# ============================================================
# Alpaca 接口
# ============================================================

MOST_ACTIVES_URL = (
    "https://data.alpaca.markets"
    "/v1beta1/screener/stocks/most-actives"
)

MOVERS_URL = (
    "https://data.alpaca.markets"
    "/v1beta1/screener/stocks/movers"
)


# ============================================================
# 全局状态
# ============================================================

universe_lock = threading.Lock()

engine_start_lock = threading.Lock()

stop_event = threading.Event()

universe_engine_started = False

universe_last_refresh = "--"

universe_last_message = (
    "尚未刷新动态股票池"
)

universe_last_error = "--"


# ============================================================
# 股票池缓存
# ============================================================

scan_universe = list(
    CORE_SYMBOLS
)

universe_groups = {
    "core_symbols":
        list(
            CORE_SYMBOLS
        ),

    "most_active_symbols":
        [],

    "top_gainers":
        [],

    "top_losers":
        []
}


# ============================================================
# 时间工具
# ============================================================

def now_text():
    return datetime.datetime.now().strftime(
        "%Y-%m-%d %H:%M:%S"
    )


# ============================================================
# 通用工具
# ============================================================

def unique_symbols(
    symbols
):
    """
    去重、清理并保持原有顺序。
    """
    result = []

    seen = set()

    for symbol in symbols:
        if symbol is None:
            continue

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


def extract_symbols(
    items
):
    """
    从 Alpaca 返回的数据中读取 symbol。
    """
    symbols = []

    if not isinstance(
        items,
        list
    ):
        return symbols

    for item in items:
        if isinstance(
            item,
            str
        ):
            symbols.append(
                item
            )

            continue

        if not isinstance(
            item,
            dict
        ):
            continue

        symbol = (
            item.get(
                "symbol"
            )

            or

            item.get(
                "S"
            )
        )

        if symbol:
            symbols.append(
                symbol
            )

    return unique_symbols(
        symbols
    )


# ============================================================
# 获取 Alpaca 活跃股
# ============================================================

def fetch_most_active_symbols():
    try:
        response = requests.get(
            MOST_ACTIVES_URL,

            headers=
                market_data.build_headers(),

            params={
                "by":
                    "volume",

                "top":
                    MOST_ACTIVE_TOP
            },

            timeout=
                REQUEST_TIMEOUT_SECONDS
        )

        if response.status_code != 200:
            return {
                "ok":
                    False,

                "message": (
                    "读取 Alpaca 活跃股失败，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:1000],

                "symbols":
                    []
            }

        data = response.json()

        raw_items = (
            data.get(
                "most_actives"
            )

            or

            data.get(
                "mostActives"
            )

            or

            data.get(
                "data"
            )

            or

            []
        )

        symbols = extract_symbols(
            raw_items
        )

        return {
            "ok":
                True,

            "message": (
                f"已读取 {len(symbols)} 只活跃股"
            ),

            "symbols":
                symbols
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "读取 Alpaca 活跃股异常",

            "detail":
                repr(
                    exc
                ),

            "symbols":
                []
        }


# ============================================================
# 获取 Alpaca 涨跌异动股
# ============================================================

def fetch_mover_symbols():
    try:
        response = requests.get(
            MOVERS_URL,

            headers=
                market_data.build_headers(),

            params={
                "top":
                    MOVERS_TOP
            },

            timeout=
                REQUEST_TIMEOUT_SECONDS
        )

        if response.status_code != 200:
            return {
                "ok":
                    False,

                "message": (
                    "读取 Alpaca 涨跌异动股失败，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:1000],

                "gainers":
                    [],

                "losers":
                    []
            }

        data = response.json()

        gainers = extract_symbols(
            data.get(
                "gainers",
                []
            )
        )

        losers = extract_symbols(
            data.get(
                "losers",
                []
            )
        )

        return {
            "ok":
                True,

            "message": (
                f"已读取 {len(gainers)} 只上涨异动股，"
                f"{len(losers)} 只下跌异动股"
            ),

            "gainers":
                gainers,

            "losers":
                losers
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "读取 Alpaca 涨跌异动股异常",

            "detail":
                repr(
                    exc
                ),

            "gainers":
                [],

            "losers":
                []
        }


# ============================================================
# 刷新动态扫描池
# ============================================================

def refresh_universe():
    global scan_universe
    global universe_groups
    global universe_last_refresh
    global universe_last_message
    global universe_last_error

    active_result = (
        fetch_most_active_symbols()
    )

    mover_result = (
        fetch_mover_symbols()
    )

    active_symbols = (
        active_result.get(
            "symbols",
            []
        )
    )

    gainers = (
        mover_result.get(
            "gainers",
            []
        )
    )

    losers = (
        mover_result.get(
            "losers",
            []
        )
    )

    merged_symbols = unique_symbols(
        CORE_SYMBOLS
        + active_symbols
        + gainers
        + losers
    )

    merged_symbols = merged_symbols[
        :MAX_SCAN_SYMBOLS
    ]

    errors = []

    if not active_result.get(
        "ok"
    ):
        errors.append(
            active_result.get(
                "message",
                "活跃股读取失败"
            )
        )

    if not mover_result.get(
        "ok"
    ):
        errors.append(
            mover_result.get(
                "message",
                "异动股读取失败"
            )
        )

    with universe_lock:
        scan_universe = (
            merged_symbols
        )

        universe_groups = {
            "core_symbols":
                list(
                    CORE_SYMBOLS
                ),

            "most_active_symbols":
                list(
                    active_symbols
                ),

            "top_gainers":
                list(
                    gainers
                ),

            "top_losers":
                list(
                    losers
                )
        }

        universe_last_refresh = (
            now_text()
        )

        if errors:
            universe_last_error = (
                " | ".join(
                    errors
                )
            )

            universe_last_message = (
                f"动态股票池已部分刷新，"
                f"当前保留 {len(scan_universe)} 只股票"
            )

        else:
            universe_last_error = "--"

            universe_last_message = (
                f"动态股票池刷新成功，"
                f"当前保留 {len(scan_universe)} 只股票"
            )

    print("=" * 76)

    print(
        "曜衡 AI 投研台：动态股票池刷新"
    )

    print("=" * 76)

    print(
        universe_last_message
    )

    print(
        "核心标的：",
        len(
            CORE_SYMBOLS
        )
    )

    print(
        "活跃股：",
        len(
            active_symbols
        )
    )

    print(
        "上涨异动股：",
        len(
            gainers
        )
    )

    print(
        "下跌异动股：",
        len(
            losers
        )
    )

    print(
        "扫描池总数：",
        len(
            merged_symbols
        )
    )

    if errors:
        print(
            "提示：",
            universe_last_error
        )

    print("=" * 76)

    return {
        "ok":
            len(
                merged_symbols
            ) > 0,

        "message":
            universe_last_message,

        "last_refresh":
            universe_last_refresh,

        "last_error":
            universe_last_error,

        "count":
            len(
                merged_symbols
            ),

        "symbols":
            list(
                merged_symbols
            ),

        "groups":
            copy.deepcopy(
                universe_groups
            )
    }


# ============================================================
# 后台自动刷新
# ============================================================

def universe_worker():
    refresh_universe()

    while not stop_event.is_set():
        stop_event.wait(
            UNIVERSE_REFRESH_SECONDS
        )

        if stop_event.is_set():
            break

        refresh_universe()


def start_universe_engine():
    global universe_engine_started
    global universe_last_message

    with engine_start_lock:
        if universe_engine_started:
            return {
                "ok":
                    True,

                "message":
                    "动态股票池引擎已经在运行"
            }

        universe_engine_started = (
            True
        )

        stop_event.clear()

        thread = threading.Thread(
            target=universe_worker,
            daemon=True
        )

        thread.start()

        universe_last_message = (
            "动态股票池引擎已启动"
        )

        return {
            "ok":
                True,

            "message":
                universe_last_message
        }


def stop_universe_engine():
    global universe_engine_started
    global universe_last_message

    stop_event.set()

    universe_engine_started = (
        False
    )

    universe_last_message = (
        "动态股票池引擎已暂停"
    )

    return {
        "ok":
            True,

        "message":
            universe_last_message
    }


# ============================================================
# 提供给其他模块读取
# ============================================================

def get_scan_universe():
    with universe_lock:
        return list(
            scan_universe
        )


def get_universe_groups():
    with universe_lock:
        return copy.deepcopy(
            universe_groups
        )


def get_universe_status():
    with universe_lock:
        return {
            "started":
                universe_engine_started,

            "refresh_interval_seconds":
                UNIVERSE_REFRESH_SECONDS,

            "last_refresh":
                universe_last_refresh,

            "last_message":
                universe_last_message,

            "last_error":
                universe_last_error,

            "scan_symbol_count":
                len(
                    scan_universe
                ),

            "core_symbol_count":
                len(
                    CORE_SYMBOLS
                )
        }


# ============================================================
# 独立测试模式
#
# 在终端直接运行：
#
# python3 universe_manager.py
# ============================================================

def main():
    print("=" * 76)

    print(
        "曜衡 AI 投研台：动态股票池管理器"
    )

    print("=" * 76)

    result = refresh_universe()

    print()

    print(
        "状态：",
        result.get(
            "message"
        )
    )

    print()

    print(
        "动态扫描池："
    )

    print(
        ", ".join(
            result.get(
                "symbols",
                []
            )
        )
    )


if __name__ == "__main__":
    main()
