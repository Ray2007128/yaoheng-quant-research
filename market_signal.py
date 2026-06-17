import copy
import datetime
import threading
import time

from collections import deque

import market_data
import universe_manager


# ============================================================
# 曜衡 AI 投研台
# 市场信号引擎
#
# 功能：
# 1. 读取 universe_manager.py 生成的动态股票池
# 2. 读取 market_data.py 中的统一行情缓存
# 3. 分析核心实时行情与动态 Snapshot 行情
# 4. 为每只股票计算短线观察指标
# 5. 生成市场信号、风险标签和综合分数
# 6. 保留本地短周期快照，用于识别盘中变化
#
# 当前仅用于研究与模拟分析，不涉及真实交易。
# ============================================================


# ============================================================
# 参数设置
# ============================================================

# 市场信号自动刷新间隔
SIGNAL_REFRESH_SECONDS = 15

# 每只股票最多保留多少条本地快照
MAX_HISTORY_POINTS = 120

# 至少积累多少条快照后开始计算短周期动量
MIN_HISTORY_POINTS = 3

# 最多展示多少只股票
MAX_SIGNAL_ROWS = 100


# ============================================================
# 全局状态
# ============================================================

signal_lock = threading.Lock()

history_lock = threading.Lock()

refresh_lock = threading.Lock()

engine_start_lock = threading.Lock()

signal_stop_event = threading.Event()

signal_engine_started = False

signal_refreshing = False

signal_last_refresh = "--"

signal_last_attempt = "--"

signal_last_error = "--"

signal_last_message = (
    "尚未启动市场信号引擎"
)

signal_scan_symbol_count = 0

signal_valid_symbol_count = 0


# ============================================================
# 本地历史缓存
# ============================================================

symbol_history = {}

signal_cache = {}

signal_summary = {}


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


def clamp(
    value,
    minimum,
    maximum
):
    return max(
        minimum,
        min(
            maximum,
            value
        )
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


def calculate_pct_change(
    current_price,
    previous_price
):
    current_price = safe_float(
        current_price
    )

    previous_price = safe_float(
        previous_price
    )

    if previous_price == 0:
        return 0.0

    return round(
        (
            current_price
            - previous_price
        )
        / previous_price
        * 100,
        2
    )


def calculate_intraday_range_pct(
    high_price,
    low_price,
    reference_price
):
    high_price = safe_float(
        high_price
    )

    low_price = safe_float(
        low_price
    )

    reference_price = safe_float(
        reference_price
    )

    if reference_price == 0:
        return 0.0

    return round(
        (
            high_price
            - low_price
        )
        / reference_price
        * 100,
        2
    )


def calculate_position_in_range(
    current_price,
    high_price,
    low_price
):
    current_price = safe_float(
        current_price
    )

    high_price = safe_float(
        high_price
    )

    low_price = safe_float(
        low_price
    )

    price_range = (
        high_price
        - low_price
    )

    if price_range <= 0:
        return 0.5

    position = (
        current_price
        - low_price
    ) / price_range

    return round(
        clamp(
            position,
            0.0,
            1.0
        ),
        2
    )


def average(
    values
):
    clean_values = [
        safe_float(
            value
        )

        for value in values

        if safe_float(
            value
        ) > 0
    ]

    if not clean_values:
        return 0.0

    return sum(
        clean_values
    ) / len(
        clean_values
    )


# ============================================================
# 动态股票池
# ============================================================

def get_signal_universe():
    """
    优先读取 universe_manager.py 的动态扫描池。

    如果动态池尚未准备完成，
    自动退回 market_data.py 的核心观察池。
    """

    try:
        dynamic_symbols = (
            universe_manager.get_scan_universe()
        )

        dynamic_symbols = unique_symbols(
            dynamic_symbols
        )

        if dynamic_symbols:
            return dynamic_symbols[
                :MAX_SIGNAL_ROWS
            ]

    except Exception as exc:
        print(
            ">>> 读取动态股票池异常，"
            "暂时退回核心观察池：",
            repr(
                exc
            )
        )

    return unique_symbols(
        market_data.WATCHLIST
    )[
        :MAX_SIGNAL_ROWS
    ]


# ============================================================
# 初始化历史缓存
# ============================================================

def ensure_symbol_history(
    symbol
):
    with history_lock:
        if symbol not in symbol_history:
            symbol_history[
                symbol
            ] = deque(
                maxlen=MAX_HISTORY_POINTS
            )


# ============================================================
# 记录行情快照
# ============================================================

def append_market_snapshot(
    symbol,
    market_item
):
    ensure_symbol_history(
        symbol
    )

    point = {
        "recorded_at":
            now_text(),

        "timestamp":
            market_item.get(
                "timestamp",
                "--"
            ),

        "updated_at":
            market_item.get(
                "updated_at",
                "--"
            ),

        "price":
            safe_float(
                market_item.get(
                    "price"
                )
            ),

        "volume":
            safe_int(
                market_item.get(
                    "volume"
                )
            ),

        "source":
            market_item.get(
                "source",
                "尚未更新"
            )
    }

    with history_lock:
        history = symbol_history[
            symbol
        ]

        if not history:
            history.append(
                point
            )

            return

        latest = history[
            -1
        ]

        same_timestamp = (
            latest.get(
                "timestamp"
            )
            ==
            point.get(
                "timestamp"
            )
        )

        same_updated_at = (
            latest.get(
                "updated_at"
            )
            ==
            point.get(
                "updated_at"
            )
        )

        same_price = (
            safe_float(
                latest.get(
                    "price"
                )
            )
            ==
            safe_float(
                point.get(
                    "price"
                )
            )
        )

        same_volume = (
            safe_int(
                latest.get(
                    "volume"
                )
            )
            ==
            safe_int(
                point.get(
                    "volume"
                )
            )
        )

        if (
            same_timestamp
            and
            same_updated_at
            and
            same_price
            and
            same_volume
        ):
            return

        history.append(
            point
        )


# ============================================================
# 短周期动量
# ============================================================

def calculate_short_momentum_pct(
    symbol
):
    ensure_symbol_history(
        symbol
    )

    with history_lock:
        history = list(
            symbol_history[
                symbol
            ]
        )

    if len(
        history
    ) < MIN_HISTORY_POINTS:
        return 0.0

    current_price = safe_float(
        history[
            -1
        ].get(
            "price"
        )
    )

    earlier_index = max(
        0,
        len(
            history
        )
        - 4
    )

    earlier_price = safe_float(
        history[
            earlier_index
        ].get(
            "price"
        )
    )

    return calculate_pct_change(
        current_price,
        earlier_price
    )


# ============================================================
# 相对成交量
# ============================================================

def calculate_volume_ratio(
    symbol
):
    ensure_symbol_history(
        symbol
    )

    with history_lock:
        history = list(
            symbol_history[
                symbol
            ]
        )

    if len(
        history
    ) < MIN_HISTORY_POINTS:
        return 1.0

    latest_volume = safe_float(
        history[
            -1
        ].get(
            "volume"
        )
    )

    previous_volumes = [
        safe_float(
            item.get(
                "volume"
            )
        )

        for item in history[
            :-1
        ]
    ]

    average_volume = average(
        previous_volumes
    )

    if average_volume <= 0:
        return 1.0

    return round(
        latest_volume
        / average_volume,
        2
    )


# ============================================================
# 趋势方向判断
# ============================================================

def classify_direction(
    change_pct,
    short_momentum_pct,
    position_in_range
):
    if (
        change_pct >= 1.0
        and
        position_in_range >= 0.7
    ):
        return "偏强"

    if (
        short_momentum_pct >= 0.4
        and
        position_in_range >= 0.6
    ):
        return "短线转强"

    if (
        change_pct <= -1.0
        and
        position_in_range <= 0.3
    ):
        return "偏弱"

    if (
        short_momentum_pct <= -0.4
        and
        position_in_range <= 0.4
    ):
        return "短线转弱"

    return "中性"


# ============================================================
# 风险判断
# ============================================================

def classify_risk(
    intraday_range_pct,
    change_pct,
    volume_ratio
):
    if (
        intraday_range_pct >= 5.0
        or
        abs(
            change_pct
        ) >= 4.0
    ):
        return "高波动"

    if (
        intraday_range_pct >= 3.0
        or
        abs(
            change_pct
        ) >= 2.0
        or
        volume_ratio >= 2.0
    ):
        return "波动偏高"

    return "正常"


# ============================================================
# 信号标签判断
# ============================================================

def classify_signal(
    change_pct,
    short_momentum_pct,
    intraday_range_pct,
    position_in_range,
    volume_ratio
):
    if (
        change_pct >= 1.5
        and
        position_in_range >= 0.85
    ):
        return "强势接近日内高点"

    if (
        change_pct <= -1.5
        and
        position_in_range <= 0.15
    ):
        return "弱势接近日内低点"

    if (
        short_momentum_pct >= 0.5
        and
        volume_ratio >= 1.5
    ):
        return "短线放量走强"

    if (
        short_momentum_pct <= -0.5
        and
        volume_ratio >= 1.5
    ):
        return "短线放量走弱"

    if (
        intraday_range_pct >= 3.0
        and
        volume_ratio >= 1.5
    ):
        return "波动明显放大"

    if position_in_range >= 0.8:
        return "接近日内高点"

    if position_in_range <= 0.2:
        return "接近日内低点"

    if change_pct >= 1.0:
        return "当日表现偏强"

    if change_pct <= -1.0:
        return "当日表现偏弱"

    return "暂无显著信号"


# ============================================================
# 综合观察分数
#
# 分数仅用于排序观察优先级。
# 不代表投资建议。
# ============================================================

def calculate_observation_score(
    change_pct,
    short_momentum_pct,
    intraday_range_pct,
    position_in_range,
    volume_ratio
):
    score = 50.0

    score += clamp(
        change_pct * 5.0,
        -20.0,
        20.0
    )

    score += clamp(
        short_momentum_pct * 7.0,
        -15.0,
        15.0
    )

    if volume_ratio >= 2.0:
        score += 10.0

    elif volume_ratio >= 1.5:
        score += 6.0

    elif volume_ratio >= 1.2:
        score += 3.0

    if position_in_range >= 0.9:
        score += 8.0

    elif position_in_range >= 0.75:
        score += 4.0

    if position_in_range <= 0.1:
        score -= 8.0

    elif position_in_range <= 0.25:
        score -= 4.0

    if intraday_range_pct >= 6.0:
        score -= 6.0

    elif intraday_range_pct >= 4.0:
        score -= 3.0

    return round(
        clamp(
            score,
            0.0,
            100.0
        ),
        1
    )


# ============================================================
# 生成单只股票信号
# ============================================================

def build_symbol_signal(
    symbol,
    market_item
):
    price = safe_float(
        market_item.get(
            "price"
        )
    )

    previous_close = safe_float(
        market_item.get(
            "previous_close"
        )
    )

    open_price = safe_float(
        market_item.get(
            "open"
        )
    )

    high_price = safe_float(
        market_item.get(
            "high"
        )
    )

    low_price = safe_float(
        market_item.get(
            "low"
        )
    )

    volume = safe_int(
        market_item.get(
            "volume"
        )
    )

    change_pct = calculate_pct_change(
        price,
        previous_close
    )

    intraday_range_pct = (
        calculate_intraday_range_pct(
            high_price,
            low_price,
            previous_close
            or
            open_price
            or
            price
        )
    )

    position_in_range = (
        calculate_position_in_range(
            price,
            high_price,
            low_price
        )
    )

    short_momentum_pct = (
        calculate_short_momentum_pct(
            symbol
        )
    )

    volume_ratio = (
        calculate_volume_ratio(
            symbol
        )
    )

    direction = classify_direction(
        change_pct,
        short_momentum_pct,
        position_in_range
    )

    risk = classify_risk(
        intraday_range_pct,
        change_pct,
        volume_ratio
    )

    signal = classify_signal(
        change_pct,
        short_momentum_pct,
        intraday_range_pct,
        position_in_range,
        volume_ratio
    )

    score = calculate_observation_score(
        change_pct,
        short_momentum_pct,
        intraday_range_pct,
        position_in_range,
        volume_ratio
    )

    with history_lock:
        history_points = len(
            symbol_history.get(
                symbol,
                []
            )
        )

    return {
        "symbol":
            symbol,

        "price":
            round(
                price,
                4
            ),

        "previous_close":
            round(
                previous_close,
                4
            ),

        "open":
            round(
                open_price,
                4
            ),

        "high":
            round(
                high_price,
                4
            ),

        "low":
            round(
                low_price,
                4
            ),

        "volume":
            volume,

        "change_pct":
            round(
                change_pct,
                2
            ),

        "intraday_range_pct":
            round(
                intraday_range_pct,
                2
            ),

        "position_in_range":
            round(
                position_in_range,
                2
            ),

        "short_momentum_pct":
            round(
                short_momentum_pct,
                2
            ),

        "volume_ratio":
            round(
                volume_ratio,
                2
            ),

        "direction":
            direction,

        "risk":
            risk,

        "signal":
            signal,

        "score":
            score,

        "history_points":
            history_points,

        "timestamp":
            market_item.get(
                "timestamp",
                "--"
            ),

        "updated_at":
            market_item.get(
                "updated_at",
                "--"
            ),

        "source":
            market_item.get(
                "source",
                "尚未更新"
            )
    }


# ============================================================
# 汇总信号
# ============================================================

def build_summary(
    rows,
    scan_symbol_count=0
):
    strong_rows = [
        item

        for item in rows

        if item.get(
            "direction"
        )
        in [
            "偏强",
            "短线转强"
        ]
    ]

    weak_rows = [
        item

        for item in rows

        if item.get(
            "direction"
        )
        in [
            "偏弱",
            "短线转弱"
        ]
    ]

    volatile_rows = [
        item

        for item in rows

        if item.get(
            "risk"
        )
        in [
            "波动偏高",
            "高波动"
        ]
    ]

    near_high_rows = [
        item

        for item in rows

        if safe_float(
            item.get(
                "position_in_range"
            )
        ) >= 0.8
    ]

    near_low_rows = [
        item

        for item in rows

        if safe_float(
            item.get(
                "position_in_range"
            )
        ) <= 0.2
    ]

    return {
        "scan_symbol_count":
            scan_symbol_count,

        "total_symbols":
            len(
                rows
            ),

        "strong_count":
            len(
                strong_rows
            ),

        "weak_count":
            len(
                weak_rows
            ),

        "volatile_count":
            len(
                volatile_rows
            ),

        "near_high_count":
            len(
                near_high_rows
            ),

        "near_low_count":
            len(
                near_low_rows
            ),

        "top_strong":
            [
                item.get(
                    "symbol"
                )

                for item in strong_rows[
                    :5
                ]
            ],

        "top_weak":
            [
                item.get(
                    "symbol"
                )

                for item in sorted(
                    weak_rows,

                    key=lambda item:
                        safe_float(
                            item.get(
                                "score"
                            )
                        )
                )[
                    :5
                ]
            ],

        "top_volatile":
            [
                item.get(
                    "symbol"
                )

                for item in sorted(
                    volatile_rows,

                    key=lambda item:
                        safe_float(
                            item.get(
                                "intraday_range_pct"
                            )
                        ),

                    reverse=True
                )[
                    :5
                ]
            ],

        "last_refresh":
            now_text()
    }


# ============================================================
# 刷新全部信号
# ============================================================

def refresh_signals():
    global signal_cache
    global signal_summary
    global signal_refreshing
    global signal_last_refresh
    global signal_last_attempt
    global signal_last_error
    global signal_last_message
    global signal_scan_symbol_count
    global signal_valid_symbol_count

    acquired = refresh_lock.acquire(
        blocking=False
    )

    if not acquired:
        return {
            "ok":
                False,

            "message":
                "市场信号正在刷新，请稍后再试",

            "rows":
                get_signal_snapshot(),

            "summary":
                get_signal_summary()
        }

    signal_refreshing = (
        True
    )

    signal_last_attempt = (
        now_text()
    )

    try:
        snapshot = (
            market_data.get_market_snapshot()
        )

        symbols = (
            get_signal_universe()
        )

        rows = []

        signal_scan_symbol_count = len(
            symbols
        )

        for symbol in symbols:
            market_item = snapshot.get(
                symbol,
                {}
            )

            price = safe_float(
                market_item.get(
                    "price"
                )
            )

            # 动态池刚刷新后，部分股票 Snapshot
            # 可能尚未写入缓存。
            # 此时直接跳过，不生成 0 元假数据。
            if price <= 0:
                continue

            append_market_snapshot(
                symbol,
                market_item
            )

            row = build_symbol_signal(
                symbol,
                market_item
            )

            rows.append(
                row
            )

        rows.sort(
            key=lambda item:
                safe_float(
                    item.get(
                        "score"
                    )
                ),

            reverse=True
        )

        rows = rows[
            :MAX_SIGNAL_ROWS
        ]

        signal_valid_symbol_count = len(
            rows
        )

        summary = build_summary(
            rows,
            scan_symbol_count=
                signal_scan_symbol_count
        )

        with signal_lock:
            signal_cache = {
                item.get(
                    "symbol"
                ):
                    item

                for item in rows
            }

            signal_summary = (
                summary
            )

            signal_last_refresh = (
                now_text()
            )

            signal_last_error = "--"

            signal_last_message = (
                f"市场信号刷新成功，"
                f"扫描池 {signal_scan_symbol_count} 只，"
                f"已分析 {signal_valid_symbol_count} 只"
            )

        return {
            "ok":
                True,

            "message":
                signal_last_message,

            "last_refresh":
                signal_last_refresh,

            "rows":
                rows,

            "summary":
                summary
        }

    except Exception as exc:
        with signal_lock:
            signal_last_error = (
                repr(
                    exc
                )
            )

            signal_last_message = (
                "市场信号刷新异常"
            )

        return {
            "ok":
                False,

            "message":
                signal_last_message,

            "detail":
                signal_last_error,

            "rows":
                [],

            "summary":
                {}
        }

    finally:
        signal_refreshing = (
            False
        )

        refresh_lock.release()


# ============================================================
# 首次准备动态股票池和 Snapshot
# ============================================================

def prepare_dynamic_market_data():
    """
    第一次启动时执行：

    1. 刷新动态股票池
    2. 读取动态股票池 Snapshot
    3. 刷新市场信号
    """

    try:
        universe_manager.refresh_universe()

    except Exception as exc:
        print(
            ">>> 动态股票池首次刷新异常：",
            repr(
                exc
            )
        )

    try:
        symbols = (
            universe_manager.get_scan_universe()
        )

        market_data.refresh_dynamic_snapshots(
            symbols=
                symbols
        )

    except Exception as exc:
        print(
            ">>> 动态 Snapshot 首次刷新异常：",
            repr(
                exc
            )
        )

    refresh_signals()


# ============================================================
# 后台运行循环
# ============================================================

def signal_worker():
    prepare_dynamic_market_data()

    while not signal_stop_event.is_set():
        signal_stop_event.wait(
            SIGNAL_REFRESH_SECONDS
        )

        if signal_stop_event.is_set():
            break

        refresh_signals()


def start_signal_engine():
    global signal_engine_started
    global signal_last_message

    with engine_start_lock:
        if signal_engine_started:
            return {
                "ok":
                    True,

                "message":
                    "市场信号引擎已经在运行"
            }

        signal_engine_started = (
            True
        )

        signal_stop_event.clear()

        # 动态股票池默认每 30 分钟刷新一次。
        universe_manager.start_universe_engine()

        # 动态 Snapshot 默认每 60 秒刷新一次。
        market_data.start_dynamic_snapshot_engine()

        thread = threading.Thread(
            target=
                signal_worker,

            daemon=
                True
        )

        thread.start()

        signal_last_message = (
            "市场信号引擎已启动"
        )

        return {
            "ok":
                True,

            "message":
                signal_last_message
        }


def stop_signal_engine():
    global signal_engine_started
    global signal_last_message

    signal_stop_event.set()

    signal_engine_started = (
        False
    )

    try:
        universe_manager.stop_universe_engine()

    except Exception as exc:
        print(
            ">>> 暂停动态股票池引擎异常：",
            repr(
                exc
            )
        )

    try:
        market_data.stop_dynamic_snapshot_engine()

    except Exception as exc:
        print(
            ">>> 暂停动态 Snapshot 引擎异常：",
            repr(
                exc
            )
        )

    signal_last_message = (
        "市场信号引擎已暂停"
    )

    return {
        "ok":
            True,

        "message":
            signal_last_message
    }


# ============================================================
# 提供给 main.py 的读取函数
# ============================================================

def get_signal_snapshot():
    with signal_lock:
        rows = list(
            signal_cache.values()
        )

        return copy.deepcopy(
            rows
        )


def get_signal_summary():
    with signal_lock:
        return copy.deepcopy(
            signal_summary
        )


def get_signal_engine_status():
    with signal_lock:
        return {
            "started":
                signal_engine_started,

            "refreshing":
                signal_refreshing,

            "refresh_interval_seconds":
                SIGNAL_REFRESH_SECONDS,

            "last_attempt":
                signal_last_attempt,

            "last_refresh":
                signal_last_refresh,

            "last_message":
                signal_last_message,

            "last_error":
                signal_last_error,

            "scan_symbol_count":
                signal_scan_symbol_count,

            "tracked_symbols":
                len(
                    signal_cache
                ),

            "valid_symbol_count":
                signal_valid_symbol_count
        }


# ============================================================
# 独立测试模式
#
# 直接运行：
#
# python3 market_signal.py
# ============================================================

def print_signal_table():
    rows = get_signal_snapshot()

    print()

    print("=" * 145)

    print(
        f"曜衡市场信号快照 | "
        f"{now_text()}"
    )

    print("=" * 145)

    print(
        f"{'Symbol':<8}"
        f"{'Price':<12}"
        f"{'Change%':<12}"
        f"{'Range%':<12}"
        f"{'Momentum%':<14}"
        f"{'VolumeRatio':<14}"
        f"{'Score':<10}"
        f"{'Direction':<12}"
        f"{'Risk':<12}"
        f"{'Source':<24}"
        f"{'Signal'}"
    )

    print("-" * 145)

    for item in rows:
        print(
            f"{item.get('symbol', '--'):<8}"
            f"{item.get('price', 0):<12}"
            f"{item.get('change_pct', 0):<12}"
            f"{item.get('intraday_range_pct', 0):<12}"
            f"{item.get('short_momentum_pct', 0):<14}"
            f"{item.get('volume_ratio', 0):<14}"
            f"{item.get('score', 0):<10}"
            f"{item.get('direction', '--'):<12}"
            f"{item.get('risk', '--'):<12}"
            f"{item.get('source', '--'):<24}"
            f"{item.get('signal', '--')}"
        )

    print("=" * 145)

    print(
        "汇总：",
        get_signal_summary()
    )


def start_market_data_for_standalone_test():
    def worker():
        try:
            market_data.initialize_cache_from_history()

        except Exception as exc:
            print(
                ">>> 核心行情初始化异常：",
                repr(
                    exc
                )
            )

        try:
            market_data.run_stream(
                test_mode=False
            )

        except Exception as exc:
            print(
                ">>> 实时行情线程异常：",
                repr(
                    exc
                )
            )

    thread = threading.Thread(
        target=
            worker,

        daemon=
            True
    )

    thread.start()


def main():
    print("=" * 76)

    print(
        "曜衡 AI 投研台：市场信号引擎"
    )

    print("=" * 76)

    print(
        "正在启动核心行情后台线程……"
    )

    start_market_data_for_standalone_test()

    time.sleep(
        3
    )

    print(
        "正在启动动态股票池与市场信号引擎……"
    )

    start_signal_engine()

    print(
        "按 Control + C 可以停止程序。"
    )

    try:
        while True:
            time.sleep(
                SIGNAL_REFRESH_SECONDS
            )

            print_signal_table()

    except KeyboardInterrupt:
        stop_signal_engine()

        print()

        print(
            ">>> 已停止市场信号引擎"
        )


if __name__ == "__main__":
    main()
