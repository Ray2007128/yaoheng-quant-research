import datetime
import json
import math
from pathlib import Path

import historical_research
import internal_alpha_library


# ============================================================
# 曜衡 AI 投研台：内部 Alpha 滚动回测引擎 v1
#
# 目标：
# 1. 只使用历史时点之前已经发生的数据，避免未来函数。
# 2. 逐日计算曜衡内部 Alpha 分数。
# 3. 检查未来 1 / 5 / 20 个交易日收益。
# 4. 比较高分组和低分组表现。
# 5. 保存可复查的 JSON 报告。
#
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================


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

        return float(
            value
        )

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
                alpha_scores
        })

    return output_rows


# ============================================================
# 构建滚动样本
# ============================================================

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

    processed_dates = 0

    for asof_date in all_dates:
        asof_rows = build_asof_metrics(
            asof_date,
            daily_data
        )

        if not asof_rows:
            continue

        processed_dates += 1

        for row in asof_rows:
            for horizon in FORWARD_HORIZONS:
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

                samples[
                    str(
                        horizon
                    )
                ].append({
                    **row,

                    "future_return_pct":
                        round_number(
                            future_return_pct,
                            6
                        )
                })

    return {
        "samples":
            samples,

        "processed_dates":
            processed_dates,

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
    returns = [
        safe_float(
            item.get(
                "future_return_pct"
            )
        )

        for item in group
    ]

    positive_rate_pct = (
        (
            sum(
                1

                for value in returns

                if value > 0
            )
            /
            len(
                returns
            )
            *
            100
        )

        if returns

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
                    returns
                ),
                4
            ),

        "positive_rate_pct":
            round_number(
                positive_rate_pct,
                2
            )
    }


def build_bucket_summary(
    samples
):
    if not samples:
        return {
            "sample_count":
                0,

            "high_score_group":
                {},

            "middle_score_group":
                {},

            "low_score_group":
                {},

            "high_minus_low_return_pct":
                0.0
        }

    score_values = [
        safe_float(
            item.get(
                "composite_score"
            )
        )

        for item in samples
    ]

    ranked_samples = [
        {
            **item,

            "score_percentile":
                percentile_rank(
                    item.get(
                        "composite_score"
                    ),
                    score_values
                )
        }

        for item in samples
    ]

    high_group = [
        item

        for item in ranked_samples

        if item.get(
            "score_percentile",
            0.0
        ) >= 70
    ]

    middle_group = [
        item

        for item in ranked_samples

        if (
            30
            <=
            item.get(
                "score_percentile",
                0.0
            )
            <
            70
        )
    ]

    low_group = [
        item

        for item in ranked_samples

        if item.get(
            "score_percentile",
            0.0
        ) < 30
    ]

    high_summary = summarize_group(
        high_group
    )

    middle_summary = summarize_group(
        middle_group
    )

    low_summary = summarize_group(
        low_group
    )

    return {
        "sample_count":
            len(
                samples
            ),

        "high_score_group":
            high_summary,

        "middle_score_group":
            middle_summary,

        "low_score_group":
            low_summary,

        "high_minus_low_return_pct":
            round_number(
                safe_float(
                    high_summary.get(
                        "average_future_return_pct"
                    )
                )
                -
                safe_float(
                    low_summary.get(
                        "average_future_return_pct"
                    )
                ),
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

        future_returns = [
            item.get(
                "future_return_pct"
            )

            for item in samples
        ]

        result[
            spec.alpha_id
        ] = {
            "name":
                spec.name,

            "correlation":
                round_number(
                    pearson_correlation(
                        alpha_values,
                        future_returns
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

    future_returns = [
        item.get(
            "future_return_pct"
        )

        for item in samples
    ]

    result[
        "YAOHENG_COMPOSITE_SCORE"
    ] = {
        "name":
            "曜衡综合评分",

        "correlation":
            round_number(
                pearson_correlation(
                    composite_values,
                    future_returns
                ),
                4
            ),

        "sample_count":
            len(
                samples
            )
    }

    return result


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

        horizon_results[
            str(
                horizon
            )
        ] = {
            "bucket_summary":
                build_bucket_summary(
                    horizon_samples
                ),

            "alpha_correlations":
                build_alpha_correlation_summary(
                    horizon_samples
                )
        }

    report = {
        "ok":
            True,

        "message":
            "曜衡内部 Alpha 滚动回测完成",

        "generated_at":
            utc_now_text(),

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
                MAX_ASOF_DATES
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

        high_group = bucket_summary.get(
            "high_score_group",
            {}
        )

        low_group = bucket_summary.get(
            "low_score_group",
            {}
        )

        print(
            f"未来 {horizon} 个交易日："
        )

        print(
            f"  样本数量：{bucket_summary.get('sample_count', 0)}"
        )

        print(
            "  高分组："
            f"平均收益 {high_group.get('average_future_return_pct', 0)}%，"
            f"上涨概率 {high_group.get('positive_rate_pct', 0)}%"
        )

        print(
            "  低分组："
            f"平均收益 {low_group.get('average_future_return_pct', 0)}%，"
            f"上涨概率 {low_group.get('positive_rate_pct', 0)}%"
        )

        print(
            "  高分组 - 低分组："
            f"{bucket_summary.get('high_minus_low_return_pct', 0)}%"
        )

        print(
            "  Alpha 相关性："
        )

        for alpha_id, item in (
            result
            .get(
                "alpha_correlations",
                {}
            )
            .items()
        ):
            print(
                f"    {alpha_id:<32} "
                f"{item.get('correlation', 0):>8}"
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
