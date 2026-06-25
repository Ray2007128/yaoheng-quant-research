import datetime
import json
import math
from pathlib import Path

import historical_research
import internal_alpha_library


# ============================================================
# 曜衡 AI 投研台：内部 Alpha 滚动回测引擎 v1.1.0
#
# 目标：
# 1. 只使用历史时点之前已经发生的数据，避免未来函数。
# 2. 逐日计算曜衡内部 Alpha 分数。
# 3. 按每个 asof_date 做横截面分组，而不是把不同日期样本混在一起排序。
# 4. 检查未来 1 / 5 / 20 个交易日收益。
# 5. 同时计算绝对收益、基准收益和超额收益。
# 6. 统计 Top / Middle / Bottom 分组、IC、胜率、有效日期数和可用性判断。
# 7. 保存可复查的 JSON 报告。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


MODULE_NAME = "internal_alpha_backtest"
MODULE_VERSION = "1.1.0"

BASE_DIR = Path(__file__).resolve().parent

BACKTEST_DIR = (
    BASE_DIR
    /
    "data"
    /
    "backtests"
)

LATEST_REPORT_FILE = (
    BACKTEST_DIR
    /
    "internal_alpha_backtest_latest.json"
)

LOOKBACK_CALENDAR_DAYS = 30

FORWARD_HORIZONS = (
    1,
    5,
    20
)

MIN_PAST_TRADING_DAYS = 15

MAX_ASOF_DATES = 140

TOP_BUCKET_PERCENTILE = 70.0
BOTTOM_BUCKET_PERCENTILE = 30.0

PRIMARY_BENCHMARK_SYMBOLS = (
    "SPY",
    "QQQ"
)

MIN_SAMPLE_COUNT_FOR_READY = 100
MIN_EFFECTIVE_DATE_COUNT_FOR_READY = 10
MIN_TOP_BOTTOM_SPREAD_FOR_READY = 0.0
MIN_IC_FOR_READY = 0.0


# ============================================================
# 通用工具
# ============================================================

def utc_now_text():
    return (
        datetime.datetime.now(
            datetime.timezone.utc
        )
        .isoformat()
    )


def safe_float(
    value,
    default=0.0
):
    try:
        if value in (
            None,
            "",
            "--"
        ):
            return default

        number = float(
            value
        )

        if math.isnan(
            number
        ):
            return default

        if math.isinf(
            number
        ):
            return default

        return number

    except Exception:
        return default


def average(
    values
):
    clean_values = [
        safe_float(
            value
        )

        for value in values

        if value is not None
    ]

    return (
        sum(
            clean_values
        )
        /
        len(
            clean_values
        )

        if clean_values

        else 0.0
    )


def median(
    values
):
    clean_values = sorted(
        safe_float(
            value
        )

        for value in values

        if value is not None
    )

    if not clean_values:
        return 0.0

    midpoint = (
        len(
            clean_values
        )
        //
        2
    )

    if len(
        clean_values
    ) % 2 == 1:
        return clean_values[
            midpoint
        ]

    return (
        clean_values[
            midpoint
            -
            1
        ]
        +
        clean_values[
            midpoint
        ]
    ) / 2


def standard_deviation(
    values
):
    clean_values = [
        safe_float(
            value
        )

        for value in values

        if value is not None
    ]

    if len(
        clean_values
    ) < 2:
        return 0.0

    mean_value = average(
        clean_values
    )

    variance = (
        sum(
            (
                value
                -
                mean_value
            )
            **
            2

            for value in clean_values
        )
        /
        (
            len(
                clean_values
            )
            -
            1
        )
    )

    return math.sqrt(
        variance
    )


def round_number(
    value,
    digits=4
):
    return round(
        safe_float(
            value
        ),
        digits
    )


def percentile_rank(
    value,
    values
):
    clean_values = sorted(
        safe_float(
            item
        )

        for item in values
    )

    if not clean_values:
        return 50.0

    clean_value = safe_float(
        value
    )

    below_count = sum(
        1

        for item in clean_values

        if item < clean_value
    )

    equal_count = sum(
        1

        for item in clean_values

        if item == clean_value
    )

    return (
        (
            below_count
            +
            0.5
            *
            equal_count
        )
        /
        len(
            clean_values
        )
        *
        100
    )


def rank_values(
    values
):
    indexed_values = [
        (
            index,
            safe_float(
                value
            )
        )

        for index, value in enumerate(
            values
        )
    ]

    sorted_values = sorted(
        indexed_values,
        key=lambda item: item[
            1
        ]
    )

    ranks = [
        0.0
    ] * len(
        values
    )

    position = 0

    while position < len(
        sorted_values
    ):
        next_position = position + 1

        while (
            next_position < len(
                sorted_values
            )
            and
            sorted_values[
                next_position
            ][
                1
            ]
            ==
            sorted_values[
                position
            ][
                1
            ]
        ):
            next_position += 1

        average_rank = (
            position
            +
            next_position
            +
            1
        ) / 2

        for rank_position in range(
            position,
            next_position
        ):
            original_index = sorted_values[
                rank_position
            ][
                0
            ]

            ranks[
                original_index
            ] = average_rank

        position = next_position

    return ranks


def pearson_correlation(
    x_values,
    y_values
):
    pairs = [
        (
            safe_float(
                x_value
            ),

            safe_float(
                y_value
            )
        )

        for x_value, y_value in zip(
            x_values,
            y_values
        )

        if (
            x_value is not None

            and

            y_value is not None
        )
    ]

    if len(
        pairs
    ) < 3:
        return 0.0

    x_clean = [
        item[
            0
        ]

        for item in pairs
    ]

    y_clean = [
        item[
            1
        ]

        for item in pairs
    ]

    x_mean = average(
        x_clean
    )

    y_mean = average(
        y_clean
    )

    numerator = sum(
        (
            x_value
            -
            x_mean
        )
        *
        (
            y_value
            -
            y_mean
        )

        for x_value, y_value in pairs
    )

    x_denominator = math.sqrt(
        sum(
            (
                x_value
                -
                x_mean
            )
            **
            2

            for x_value in x_clean
        )
    )

    y_denominator = math.sqrt(
        sum(
            (
                y_value
                -
                y_mean
            )
            **
            2

            for y_value in y_clean
        )
    )

    denominator = (
        x_denominator
        *
        y_denominator
    )

    return (
        numerator
        /
        denominator

        if denominator > 0

        else 0.0
    )


def spearman_correlation(
    x_values,
    y_values
):
    pairs = [
        (
            safe_float(
                x_value
            ),

            safe_float(
                y_value
            )
        )

        for x_value, y_value in zip(
            x_values,
            y_values
        )

        if (
            x_value is not None

            and

            y_value is not None
        )
    ]

    if len(
        pairs
    ) < 3:
        return 0.0

    x_ranks = rank_values([
        item[
            0
        ]

        for item in pairs
    ])

    y_ranks = rank_values([
        item[
            1
        ]

        for item in pairs
    ])

    return pearson_correlation(
        x_ranks,
        y_ranks
    )


# ============================================================
# 读取本地分钟线并聚合为日线
# ============================================================

def load_all_daily_data():
    daily_data = {}

    total_minute_rows = 0

    files = sorted(
        historical_research
        .RAW_BARS_DIR
        .glob(
            "*.jsonl"
        )
    )

    for path in files:
        try:
            with path.open(
                "r",
                encoding=
                    "utf-8"
            ) as file:
                for line in file:
                    try:
                        row = json.loads(
                            line
                        )

                    except Exception:
                        continue

                    historical_research.update_daily_bucket(
                        daily_data,
                        row
                    )

                    total_minute_rows += 1

        except Exception:
            continue

    return {
        "daily_data":
            daily_data,

        "file_count":
            len(
                files
            ),

        "total_minute_rows":
            total_minute_rows
    }


# ============================================================
# 历史切片与未来收益
# ============================================================

def build_symbol_date_index(
    daily_data
):
    return {
        symbol:
            sorted(
                day_map.keys()
            )

        for symbol, day_map in daily_data.items()
    }


def get_past_day_map(
    day_map,
    asof_date
):
    asof = datetime.date.fromisoformat(
        asof_date
    )

    cutoff = (
        asof
        -
        datetime.timedelta(
            days=
                LOOKBACK_CALENDAR_DAYS
        )
    )

    return {
        date_text:
            day_map[
                date_text
            ]

        for date_text in sorted(
            day_map.keys()
        )

        if (
            cutoff.isoformat()
            <=
            date_text
            <=
            asof_date
        )
    }


def get_future_return_pct(
    symbol,
    asof_date,
    horizon,
    daily_data,
    symbol_date_index
):
    symbol_dates = (
        symbol_date_index
        .get(
            symbol,
            []
        )
    )

    if asof_date not in symbol_dates:
        return None

    current_index = (
        symbol_dates
        .index(
            asof_date
        )
    )

    future_index = (
        current_index
        +
        horizon
    )

    if future_index >= len(
        symbol_dates
    ):
        return None

    current_close = safe_float(
        daily_data[
            symbol
        ][
            asof_date
        ].get(
            "close"
        )
    )

    future_date = (
        symbol_dates[
            future_index
        ]
    )

    future_close = safe_float(
        daily_data[
            symbol
        ][
            future_date
        ].get(
            "close"
        )
    )

    if current_close <= 0:
        return None

    return (
        (
            future_close
            -
            current_close
        )
        /
        current_close
        *
        100
    )


def get_benchmark_return_pct(
    asof_date,
    horizon,
    daily_data,
    symbol_date_index
):
    benchmark_returns = []

    for symbol in PRIMARY_BENCHMARK_SYMBOLS:
        if symbol not in daily_data:
            continue

        value = get_future_return_pct(
            symbol,
            asof_date,
            horizon,
            daily_data,
            symbol_date_index
        )

        if value is not None:
            benchmark_returns.append(
                value
            )

    if benchmark_returns:
        return average(
            benchmark_returns
        )

    market_returns = []

    for symbol in daily_data:
        value = get_future_return_pct(
            symbol,
            asof_date,
            horizon,
            daily_data,
            symbol_date_index
        )

        if value is not None:
            market_returns.append(
                value
            )

    if market_returns:
        return average(
            market_returns
        )

    return None


# ============================================================
# 每个历史日期计算内部 Alpha
# ============================================================

def build_asof_metrics(
    asof_date,
    daily_data
):
    raw_rows = []

    for symbol, day_map in daily_data.items():
        past_day_map = get_past_day_map(
            day_map,
            asof_date
        )

        if len(
            past_day_map
        ) < MIN_PAST_TRADING_DAYS:
            continue

        metrics = (
            historical_research
            .build_symbol_metrics(
                symbol,
                past_day_map,
                LOOKBACK_CALENDAR_DAYS
            )
        )

        if metrics is not None:
            raw_rows.append(
                metrics
            )

    eligible_rows = [
        row

        for row in raw_rows

        if (
            row.get(
                "rankable"
            )

            and

            row.get(
                "quality_status"
            )
            ==
            "可用"
        )
    ]

    output_rows = []

    for row in eligible_rows:
        alpha_scores = (
            internal_alpha_library
            .build_alpha_scores(
                row,
                eligible_rows
            )
        )

        composite_score = (
            internal_alpha_library
            .calculate_composite_score(
                alpha_scores
            )
        )

        output_rows.append({
            "symbol":
                row.get(
                    "symbol"
                ),

            "asof_date":
                asof_date,

            "composite_score":
                composite_score,

            "alpha_scores":
                alpha_scores,

            "trend":
                row.get(
                    "trend"
                ),

            "period_return_pct":
                row.get(
                    "period_return_pct"
                ),

            "max_drawdown_pct":
                row.get(
                    "max_drawdown_pct"
                ),

            "annualized_volatility_pct":
                row.get(
                    "annualized_volatility_pct"
                )
        })

    return output_rows


# ============================================================
# 构建滚动样本
# ============================================================

def add_cross_section_percentiles(
    asof_rows
):
    score_values = [
        row.get(
            "composite_score"
        )

        for row in asof_rows
    ]

    output = []

    for row in asof_rows:
        score_percentile = percentile_rank(
            row.get(
                "composite_score"
            ),
            score_values
        )

        if score_percentile >= TOP_BUCKET_PERCENTILE:
            bucket = "top"
        elif score_percentile < BOTTOM_BUCKET_PERCENTILE:
            bucket = "bottom"
        else:
            bucket = "middle"

        output.append({
            **row,

            "score_percentile":
                round_number(
                    score_percentile,
                    4
                ),

            "cross_section_bucket":
                bucket
        })

    return output


def build_backtest_samples(
    daily_data
):
    symbol_date_index = (
        build_symbol_date_index(
            daily_data
        )
    )

    all_dates = sorted({
        date_text

        for symbol_dates in (
            symbol_date_index
            .values()
        )

        for date_text in symbol_dates
    })

    if len(
        all_dates
    ) > MAX_ASOF_DATES:
        all_dates = (
            all_dates[
                -MAX_ASOF_DATES:
            ]
        )

    samples = {
        str(
            horizon
        ):
            []

        for horizon in FORWARD_HORIZONS
    }

    date_summaries = {
        str(
            horizon
        ):
            []

        for horizon in FORWARD_HORIZONS
    }

    processed_dates = 0
    skipped_dates = 0

    for asof_date in all_dates:
        raw_asof_rows = build_asof_metrics(
            asof_date,
            daily_data
        )

        if not raw_asof_rows:
            skipped_dates += 1
            continue

        asof_rows = add_cross_section_percentiles(
            raw_asof_rows
        )

        processed_dates += 1

        for horizon in FORWARD_HORIZONS:
            benchmark_return_pct = get_benchmark_return_pct(
                asof_date,
                horizon,
                daily_data,
                symbol_date_index
            )

            if benchmark_return_pct is None:
                continue

            day_samples = []

            for row in asof_rows:
                future_return_pct = (
                    get_future_return_pct(
                        row.get(
                            "symbol"
                        ),
                        asof_date,
                        horizon,
                        daily_data,
                        symbol_date_index
                    )
                )

                if future_return_pct is None:
                    continue

                excess_return_pct = (
                    future_return_pct
                    -
                    benchmark_return_pct
                )

                sample = {
                    **row,

                    "horizon_days":
                        horizon,

                    "future_return_pct":
                        round_number(
                            future_return_pct,
                            6
                        ),

                    "benchmark_return_pct":
                        round_number(
                            benchmark_return_pct,
                            6
                        ),

                    "excess_return_pct":
                        round_number(
                            excess_return_pct,
                            6
                        )
                }

                samples[
                    str(
                        horizon
                    )
                ].append(
                    sample
                )

                day_samples.append(
                    sample
                )

            if day_samples:
                date_summaries[
                    str(
                        horizon
                    )
                ].append(
                    build_single_date_summary(
                        asof_date,
                        horizon,
                        benchmark_return_pct,
                        day_samples
                    )
                )

    return {
        "samples":
            samples,

        "date_summaries":
            date_summaries,

        "processed_dates":
            processed_dates,

        "skipped_dates":
            skipped_dates,

        "available_dates":
            len(
                all_dates
            )
    }


# ============================================================
# 分组统计
# ============================================================

def summarize_group(
    group
):
    absolute_returns = [
        safe_float(
            item.get(
                "future_return_pct"
            )
        )

        for item in group
    ]

    excess_returns = [
        safe_float(
            item.get(
                "excess_return_pct"
            )
        )

        for item in group
    ]

    positive_rate_pct = (
        (
            sum(
                1

                for value in absolute_returns

                if value > 0
            )
            /
            len(
                absolute_returns
            )
            *
            100
        )

        if absolute_returns

        else 0.0
    )

    excess_positive_rate_pct = (
        (
            sum(
                1

                for value in excess_returns

                if value > 0
            )
            /
            len(
                excess_returns
            )
            *
            100
        )

        if excess_returns

        else 0.0
    )

    return {
        "sample_count":
            len(
                group
            ),

        "average_future_return_pct":
            round_number(
                average(
                    absolute_returns
                ),
                4
            ),

        "median_future_return_pct":
            round_number(
                median(
                    absolute_returns
                ),
                4
            ),

        "average_excess_return_pct":
            round_number(
                average(
                    excess_returns
                ),
                4
            ),

        "median_excess_return_pct":
            round_number(
                median(
                    excess_returns
                ),
                4
            ),

        "positive_rate_pct":
            round_number(
                positive_rate_pct,
                2
            ),

        "excess_positive_rate_pct":
            round_number(
                excess_positive_rate_pct,
                2
            ),

        "return_std_pct":
            round_number(
                standard_deviation(
                    absolute_returns
                ),
                4
            ),

        "excess_return_std_pct":
            round_number(
                standard_deviation(
                    excess_returns
                ),
                4
            )
    }


def build_bucket_summary(
    samples
):
    if not samples:
        return {
            "sample_count":
                0,

            "effective_date_count":
                0,

            "top_score_group":
                {},

            "middle_score_group":
                {},

            "bottom_score_group":
                {},

            "top_minus_bottom_return_pct":
                0.0,

            "top_minus_bottom_excess_return_pct":
                0.0
        }

    top_group = [
        item

        for item in samples

        if item.get(
            "cross_section_bucket"
        ) == "top"
    ]

    middle_group = [
        item

        for item in samples

        if item.get(
            "cross_section_bucket"
        ) == "middle"
    ]

    bottom_group = [
        item

        for item in samples

        if item.get(
            "cross_section_bucket"
        ) == "bottom"
    ]

    top_summary = summarize_group(
        top_group
    )

    middle_summary = summarize_group(
        middle_group
    )

    bottom_summary = summarize_group(
        bottom_group
    )

    return {
        "sample_count":
            len(
                samples
            ),

        "effective_date_count":
            len(set(
                item.get(
                    "asof_date"
                )

                for item in samples
            )),

        "top_score_group":
            top_summary,

        "middle_score_group":
            middle_summary,

        "bottom_score_group":
            bottom_summary,

        "top_minus_bottom_return_pct":
            round_number(
                safe_float(
                    top_summary.get(
                        "average_future_return_pct"
                    )
                )
                -
                safe_float(
                    bottom_summary.get(
                        "average_future_return_pct"
                    )
                ),
                4
            ),

        "top_minus_bottom_excess_return_pct":
            round_number(
                safe_float(
                    top_summary.get(
                        "average_excess_return_pct"
                    )
                )
                -
                safe_float(
                    bottom_summary.get(
                        "average_excess_return_pct"
                    )
                ),
                4
            )
    }


def build_single_date_summary(
    asof_date,
    horizon,
    benchmark_return_pct,
    day_samples
):
    top_group = [
        item

        for item in day_samples

        if item.get(
            "cross_section_bucket"
        ) == "top"
    ]

    bottom_group = [
        item

        for item in day_samples

        if item.get(
            "cross_section_bucket"
        ) == "bottom"
    ]

    top_excess = average([
        item.get(
            "excess_return_pct"
        )

        for item in top_group
    ])

    bottom_excess = average([
        item.get(
            "excess_return_pct"
        )

        for item in bottom_group
    ])

    return {
        "asof_date":
            asof_date,

        "horizon_days":
            horizon,

        "sample_count":
            len(
                day_samples
            ),

        "top_count":
            len(
                top_group
            ),

        "bottom_count":
            len(
                bottom_group
            ),

        "benchmark_return_pct":
            round_number(
                benchmark_return_pct,
                4
            ),

        "top_average_excess_return_pct":
            round_number(
                top_excess,
                4
            ),

        "bottom_average_excess_return_pct":
            round_number(
                bottom_excess,
                4
            ),

        "top_minus_bottom_excess_return_pct":
            round_number(
                top_excess
                -
                bottom_excess,
                4
            )
    }


# ============================================================
# Alpha 与未来收益相关性
# ============================================================

def build_alpha_correlation_summary(
    samples
):
    result = {}

    for spec in (
        internal_alpha_library
        .ALPHA_REGISTRY
    ):
        alpha_values = [
            (
                item
                .get(
                    "alpha_scores",
                    {}
                )
                .get(
                    spec.alpha_id
                )
            )

            for item in samples
        ]

        absolute_returns = [
            item.get(
                "future_return_pct"
            )

            for item in samples
        ]

        excess_returns = [
            item.get(
                "excess_return_pct"
            )

            for item in samples
        ]

        result[
            spec.alpha_id
        ] = {
            "name":
                spec.name,

            "pearson_ic_absolute_return":
                round_number(
                    pearson_correlation(
                        alpha_values,
                        absolute_returns
                    ),
                    4
                ),

            "pearson_ic_excess_return":
                round_number(
                    pearson_correlation(
                        alpha_values,
                        excess_returns
                    ),
                    4
                ),

            "spearman_rank_ic_excess_return":
                round_number(
                    spearman_correlation(
                        alpha_values,
                        excess_returns
                    ),
                    4
                ),

            "sample_count":
                len(
                    samples
                )
        }

    composite_values = [
        item.get(
            "composite_score"
        )

        for item in samples
    ]

    absolute_returns = [
        item.get(
            "future_return_pct"
        )

        for item in samples
    ]

    excess_returns = [
        item.get(
            "excess_return_pct"
        )

        for item in samples
    ]

    result[
        "YAOHENG_COMPOSITE_SCORE"
    ] = {
        "name":
            "曜衡综合评分",

        "pearson_ic_absolute_return":
            round_number(
                pearson_correlation(
                    composite_values,
                    absolute_returns
                ),
                4
            ),

        "pearson_ic_excess_return":
            round_number(
                pearson_correlation(
                    composite_values,
                    excess_returns
                ),
                4
            ),

        "spearman_rank_ic_excess_return":
            round_number(
                spearman_correlation(
                    composite_values,
                    excess_returns
                ),
                4
            ),

        "sample_count":
            len(
                samples
            )
    }

    return result


def build_ic_by_date_summary(
    date_summaries,
    samples
):
    grouped = {}

    for item in samples:
        asof_date = item.get(
            "asof_date"
        )

        grouped.setdefault(
            asof_date,
            []
        ).append(
            item
        )

    daily_ics = []

    for asof_date, rows in grouped.items():
        if len(
            rows
        ) < 5:
            continue

        daily_ics.append({
            "asof_date":
                asof_date,

            "sample_count":
                len(
                    rows
                ),

            "pearson_ic_excess_return":
                round_number(
                    pearson_correlation(
                        [
                            item.get(
                                "composite_score"
                            )

                            for item in rows
                        ],
                        [
                            item.get(
                                "excess_return_pct"
                            )

                            for item in rows
                        ]
                    ),
                    4
                ),

            "spearman_rank_ic_excess_return":
                round_number(
                    spearman_correlation(
                        [
                            item.get(
                                "composite_score"
                            )

                            for item in rows
                        ],
                        [
                            item.get(
                                "excess_return_pct"
                            )

                            for item in rows
                        ]
                    ),
                    4
                )
        })

    pearson_values = [
        item.get(
            "pearson_ic_excess_return"
        )

        for item in daily_ics
    ]

    spearman_values = [
        item.get(
            "spearman_rank_ic_excess_return"
        )

        for item in daily_ics
    ]

    spread_values = [
        item.get(
            "top_minus_bottom_excess_return_pct"
        )

        for item in date_summaries
    ]

    return {
        "daily_ic_count":
            len(
                daily_ics
            ),

        "average_daily_pearson_ic_excess_return":
            round_number(
                average(
                    pearson_values
                ),
                4
            ),

        "average_daily_spearman_rank_ic_excess_return":
            round_number(
                average(
                    spearman_values
                ),
                4
            ),

        "average_daily_top_minus_bottom_excess_return_pct":
            round_number(
                average(
                    spread_values
                ),
                4
            ),

        "positive_spread_date_rate_pct":
            round_number(
                (
                    sum(
                        1

                        for value in spread_values

                        if safe_float(
                            value
                        ) > 0
                    )
                    /
                    len(
                        spread_values
                    )
                    *
                    100
                )

                if spread_values

                else 0.0,
                2
            ),

        "recent_daily_ics":
            daily_ics[
                -20:
            ]
    }


# ============================================================
# 可用性判断
# ============================================================

def judge_backtest_readiness(
    bucket_summary,
    correlation_summary,
    ic_by_date_summary
):
    sample_count = bucket_summary.get(
        "sample_count",
        0
    )

    effective_date_count = bucket_summary.get(
        "effective_date_count",
        0
    )

    spread = safe_float(
        bucket_summary.get(
            "top_minus_bottom_excess_return_pct"
        )
    )

    composite_ic = (
        correlation_summary
        .get(
            "YAOHENG_COMPOSITE_SCORE",
            {}
        )
        .get(
            "spearman_rank_ic_excess_return",
            0.0
        )
    )

    daily_ic = safe_float(
        ic_by_date_summary.get(
            "average_daily_spearman_rank_ic_excess_return"
        )
    )

    reasons = []

    if sample_count < MIN_SAMPLE_COUNT_FOR_READY:
        reasons.append(
            f"样本数不足：{sample_count} < {MIN_SAMPLE_COUNT_FOR_READY}"
        )

    if effective_date_count < MIN_EFFECTIVE_DATE_COUNT_FOR_READY:
        reasons.append(
            f"有效日期不足：{effective_date_count} < {MIN_EFFECTIVE_DATE_COUNT_FOR_READY}"
        )

    if spread <= MIN_TOP_BOTTOM_SPREAD_FOR_READY:
        reasons.append(
            f"Top-Bottom 超额收益差未转正：{round_number(spread, 4)}"
        )

    if safe_float(
        composite_ic
    ) <= MIN_IC_FOR_READY and daily_ic <= MIN_IC_FOR_READY:
        reasons.append(
            "综合评分 IC 未转正"
        )

    backtest_ready = (
        len(
            reasons
        )
        ==
        0
    )

    if backtest_ready:
        status = "backtest_ready"
        action = "可进入 forward test 或低权重辅助决策"
    elif sample_count >= MIN_SAMPLE_COUNT_FOR_READY:
        status = "needs_alpha_improvement"
        action = "样本已够，但 Alpha 效果不足，需要调整因子或权重"
    else:
        status = "needs_more_history"
        action = "继续积累历史数据，暂不进入决策权重"

    return {
        "backtest_ready":
            backtest_ready,

        "status":
            status,

        "suggested_action":
            action,

        "reasons":
            reasons
    }


def build_horizon_result(
    horizon,
    horizon_samples,
    horizon_date_summaries
):
    bucket_summary = build_bucket_summary(
        horizon_samples
    )

    correlation_summary = build_alpha_correlation_summary(
        horizon_samples
    )

    ic_by_date_summary = build_ic_by_date_summary(
        horizon_date_summaries,
        horizon_samples
    )

    readiness = judge_backtest_readiness(
        bucket_summary,
        correlation_summary,
        ic_by_date_summary
    )

    return {
        "horizon_days":
            horizon,

        "bucket_summary":
            bucket_summary,

        "alpha_correlations":
            correlation_summary,

        "ic_by_date_summary":
            ic_by_date_summary,

        "readiness":
            readiness,

        "recent_date_summaries":
            horizon_date_summaries[
                -30:
            ]
    }


def build_overall_summary(
    horizon_results
):
    ready_horizons = [
        horizon

        for horizon, result in horizon_results.items()

        if (
            result
            .get(
                "readiness",
                {}
            )
            .get(
                "backtest_ready"
            )
            is True
        )
    ]

    best_horizon = None
    best_score = None

    for horizon, result in horizon_results.items():
        bucket_summary = result.get(
            "bucket_summary",
            {}
        )

        ic_summary = result.get(
            "ic_by_date_summary",
            {}
        )

        spread = safe_float(
            bucket_summary.get(
                "top_minus_bottom_excess_return_pct"
            )
        )

        daily_ic = safe_float(
            ic_summary.get(
                "average_daily_spearman_rank_ic_excess_return"
            )
        )

        score = (
            spread
            +
            daily_ic
            *
            10
        )

        if best_score is None or score > best_score:
            best_score = score
            best_horizon = horizon

    return {
        "ready_horizon_count":
            len(
                ready_horizons
            ),

        "ready_horizons":
            ready_horizons,

        "best_horizon":
            best_horizon,

        "best_horizon_score":
            round_number(
                best_score,
                4
            ),

        "overall_status":
            (
                "backtest_ready"
                if ready_horizons
                else
                "not_ready"
            ),

        "research_note":
            (
                "至少一个周期通过初步回测，可进入 forward test 观察。"
                if ready_horizons
                else
                "当前尚未形成稳定超额收益证据，建议继续积累数据并优化 Alpha 定义。"
            )
    }


# ============================================================
# 执行回测与保存报告
# ============================================================

def run_internal_alpha_backtest():
    loaded = load_all_daily_data()

    daily_data = loaded.get(
        "daily_data",
        {}
    )

    if not daily_data:
        return {
            "ok":
                False,

            "module":
                MODULE_NAME,

            "module_version":
                MODULE_VERSION,

            "message":
                "没有找到可用于内部 Alpha 回测的本地历史数据",

            "data_directory":
                str(
                    historical_research
                    .RAW_BARS_DIR
                )
        }

    sample_result = (
        build_backtest_samples(
            daily_data
        )
    )

    samples = (
        sample_result
        .get(
            "samples",
            {}
        )
    )

    date_summaries = (
        sample_result
        .get(
            "date_summaries",
            {}
        )
    )

    horizon_results = {}

    for horizon in FORWARD_HORIZONS:
        horizon_samples = (
            samples
            .get(
                str(
                    horizon
                ),
                []
            )
        )

        horizon_date_summaries = (
            date_summaries
            .get(
                str(
                    horizon
                ),
                []
            )
        )

        horizon_results[
            str(
                horizon
            )
        ] = build_horizon_result(
            horizon,
            horizon_samples,
            horizon_date_summaries
        )

    report = {
        "ok":
            True,

        "module":
            MODULE_NAME,

        "module_version":
            MODULE_VERSION,

        "message":
            "曜衡内部 Alpha 滚动回测完成",

        "generated_at":
            utc_now_text(),

        "summary":
            build_overall_summary(
                horizon_results
            ),

        "config": {
            "lookback_calendar_days":
                LOOKBACK_CALENDAR_DAYS,

            "forward_horizons":
                list(
                    FORWARD_HORIZONS
                ),

            "min_past_trading_days":
                MIN_PAST_TRADING_DAYS,

            "max_asof_dates":
                MAX_ASOF_DATES,

            "top_bucket_percentile":
                TOP_BUCKET_PERCENTILE,

            "bottom_bucket_percentile":
                BOTTOM_BUCKET_PERCENTILE,

            "primary_benchmark_symbols":
                list(
                    PRIMARY_BENCHMARK_SYMBOLS
                ),

            "min_sample_count_for_ready":
                MIN_SAMPLE_COUNT_FOR_READY,

            "min_effective_date_count_for_ready":
                MIN_EFFECTIVE_DATE_COUNT_FOR_READY
        },

        "data_summary": {
            "data_directory":
                str(
                    historical_research
                    .RAW_BARS_DIR
                ),

            "file_count":
                loaded.get(
                    "file_count",
                    0
                ),

            "minute_row_count":
                loaded.get(
                    "total_minute_rows",
                    0
                ),

            "symbol_count":
                len(
                    daily_data
                ),

            "available_dates":
                sample_result.get(
                    "available_dates",
                    0
                ),

            "processed_dates":
                sample_result.get(
                    "processed_dates",
                    0
                ),

            "skipped_dates":
                sample_result.get(
                    "skipped_dates",
                    0
                )
        },

        "horizons":
            horizon_results
    }

    BACKTEST_DIR.mkdir(
        parents=
            True,

        exist_ok=
            True
    )

    LATEST_REPORT_FILE.write_text(
        json.dumps(
            report,
            ensure_ascii=
                False,
            indent=
                2
        ),
        encoding=
            "utf-8"
    )

    return report


def load_latest_report():
    if not LATEST_REPORT_FILE.exists():
        return {
            "ok":
                False,

            "module":
                MODULE_NAME,

            "module_version":
                MODULE_VERSION,

            "message":
                "尚未生成内部 Alpha 回测报告",

            "latest_report_file":
                str(
                    LATEST_REPORT_FILE
                )
        }

    try:
        return json.loads(
            LATEST_REPORT_FILE.read_text(
                encoding=
                    "utf-8"
            )
        )

    except Exception as error:
        return {
            "ok":
                False,

            "module":
                MODULE_NAME,

            "module_version":
                MODULE_VERSION,

            "message":
                "读取内部 Alpha 回测报告失败",

            "detail":
                str(
                    error
                ),

            "latest_report_file":
                str(
                    LATEST_REPORT_FILE
                )
        }


# ============================================================
# 终端输出
# ============================================================

def print_report(
    report
):
    print(
        report.get(
            "message",
            "--"
        )
    )

    if not report.get(
        "ok"
    ):
        print(
            report.get(
                "data_directory",
                "--"
            )
        )

        return

    print()

    summary = report.get(
        "summary",
        {}
    )

    print(
        "总体判断："
    )

    print(
        f"  状态：{summary.get('overall_status', '--')}"
    )

    print(
        f"  可用周期：{summary.get('ready_horizons', [])}"
    )

    print(
        f"  最优周期：{summary.get('best_horizon', '--')}"
    )

    print(
        f"  说明：{summary.get('research_note', '--')}"
    )

    print()

    data_summary = report.get(
        "data_summary",
        {}
    )

    print(
        "数据概览："
    )

    print(
        f"  文件数量：{data_summary.get('file_count', 0)}"
    )

    print(
        f"  分钟线数量：{data_summary.get('minute_row_count', 0)}"
    )

    print(
        f"  股票数量：{data_summary.get('symbol_count', 0)}"
    )

    print(
        f"  可用历史日期：{data_summary.get('available_dates', 0)}"
    )

    print(
        f"  实际计算日期：{data_summary.get('processed_dates', 0)}"
    )

    print()

    for horizon in FORWARD_HORIZONS:
        result = (
            report
            .get(
                "horizons",
                {}
            )
            .get(
                str(
                    horizon
                ),
                {}
            )
        )

        bucket_summary = result.get(
            "bucket_summary",
            {}
        )

        top_group = bucket_summary.get(
            "top_score_group",
            {}
        )

        bottom_group = bucket_summary.get(
            "bottom_score_group",
            {}
        )

        correlation_summary = (
            result
            .get(
                "alpha_correlations",
                {}
            )
            .get(
                "YAOHENG_COMPOSITE_SCORE",
                {}
            )
        )

        ic_by_date = result.get(
            "ic_by_date_summary",
            {}
        )

        readiness = result.get(
            "readiness",
            {}
        )

        print(
            f"未来 {horizon} 个交易日："
        )

        print(
            f"  样本数量：{bucket_summary.get('sample_count', 0)}"
        )

        print(
            f"  有效日期：{bucket_summary.get('effective_date_count', 0)}"
        )

        print(
            "  Top 组："
            f"平均收益 {top_group.get('average_future_return_pct', 0)}%，"
            f"平均超额 {top_group.get('average_excess_return_pct', 0)}%，"
            f"超额胜率 {top_group.get('excess_positive_rate_pct', 0)}%"
        )

        print(
            "  Bottom 组："
            f"平均收益 {bottom_group.get('average_future_return_pct', 0)}%，"
            f"平均超额 {bottom_group.get('average_excess_return_pct', 0)}%，"
            f"超额胜率 {bottom_group.get('excess_positive_rate_pct', 0)}%"
        )

        print(
            "  Top - Bottom："
            f"绝对收益差 {bucket_summary.get('top_minus_bottom_return_pct', 0)}%，"
            f"超额收益差 {bucket_summary.get('top_minus_bottom_excess_return_pct', 0)}%"
        )

        print(
            "  综合评分 IC："
            f"Pearson Excess {correlation_summary.get('pearson_ic_excess_return', 0)}，"
            f"Rank IC Excess {correlation_summary.get('spearman_rank_ic_excess_return', 0)}，"
            f"Daily Rank IC {ic_by_date.get('average_daily_spearman_rank_ic_excess_return', 0)}"
        )

        print(
            f"  可用性：{readiness.get('status', '--')} ｜ {readiness.get('suggested_action', '--')}"
        )

        if readiness.get(
            "reasons"
        ):
            print(
                "  未通过原因："
            )

            for reason in readiness.get(
                "reasons",
                []
            ):
                print(
                    f"    - {reason}"
                )

        print()

    print(
        "报告已保存："
    )

    print(
        LATEST_REPORT_FILE
    )


if __name__ == "__main__":
    result = (
        run_internal_alpha_backtest()
    )

    print_report(
        result
    )
