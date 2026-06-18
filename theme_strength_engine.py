"""
曜衡投研台：行业 / 主题强度评分引擎

用途：
1. 读取 theme_universe.py 中的大行业、细分行业、股票池。
2. 接收市场行情 rows、市场信号 rows、事件评分 rows。
3. 计算大行业和细分行业的综合分数。
4. 输出可供蓝白热力图 UI 使用的数据结构。
5. 支持“大方向今日分 / 7天分 / 变化 / 原因 / 细分板块 / 股票”结构。
6. 仅用于研究模拟，不构成真实交易建议。

设计原则：
- 不是简单看涨跌幅。
- 主题评分由行情确认、扩散度、龙头强度、成交量确认、事件分、风险惩罚共同组成。
- UI 第一层显示大方向方格：今日评分 + 7天评分。
- 点击大方向后显示细分板块：今日评分、7天评分、加减变化、今日原因、对应股票。
- 当前 7 天评分为估算版；后续接东方财富 / AI 事件评分 / 7 天资讯库后，会替换为真实 7 天事件评分。
"""

from __future__ import annotations

import json
import math

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import theme_universe


MODULE_VERSION = "1.4.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
THEME_OUTPUT_DIR = DATA_DIR / "theme_strength"
LATEST_THEME_STRENGTH_FILE = THEME_OUTPUT_DIR / "latest.json"


# ============================================================
# 基础工具
# ============================================================

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso() -> str:
    return utc_now().isoformat()


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in [None, "", "--"]:
            return default

        number = float(value)

        if not math.isfinite(number):
            return default

        return number

    except Exception:
        return default


def safe_int(value: Any, default: int = 0) -> int:
    try:
        if value in [None, "", "--"]:
            return default

        return int(value)

    except Exception:
        return default


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def ensure_output_dir() -> None:
    THEME_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def safe_json_write(path: Path, payload: Any) -> None:
    ensure_output_dir()

    temporary_path = path.with_suffix(path.suffix + ".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    temporary_path.replace(path)


def safe_json_read(path: Path, default: Any) -> Any:
    if not path.exists():
        return deepcopy(default)

    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)

    except Exception:
        return deepcopy(default)


def first_present(
    payload: Dict[str, Any],
    keys: Sequence[str],
    default: Any = None,
) -> Any:
    if not isinstance(payload, dict):
        return default

    for key in keys:
        value = payload.get(key)

        if value not in [None, "", "--"]:
            return value

    return default


def score_to_points(score: float) -> int:
    """
    把 0-100 分映射成 UI 上显示的 -5 到 +5 分。
    例如：
    90-100 → +4/+5
    70 左右 → +2
    50 左右 → 0
    30 左右 → -2
    """
    value = safe_float(score, 50.0)
    points = round((value - 50.0) / 10.0)
    return int(clamp(points, -5, 5))


def score_change_to_points(today_score: float, seven_day_score: float) -> int:
    change = safe_float(today_score) - safe_float(seven_day_score)
    return int(clamp(round(change / 10.0), -5, 5))


def signed_points_text(value: int) -> str:
    if value > 0:
        return f"+{value}"

    return str(value)


def score_change_label(change_points: int) -> str:
    if change_points >= 2:
        return "明显升温"

    if change_points == 1:
        return "小幅升温"

    if change_points == 0:
        return "基本持平"

    if change_points == -1:
        return "小幅降温"

    return "明显降温"


def heat_level_from_score(score: float) -> int:
    value = safe_float(score, 50.0)

    if value >= 85:
        return 5

    if value >= 70:
        return 4

    if value >= 55:
        return 3

    if value >= 40:
        return 2

    if value >= 20:
        return 1

    return 0


def unique_event_id(event: Dict[str, Any], fallback_index: int) -> str:
    value = (
        event.get("event_id")
        or event.get("id")
        or event.get("title")
        or event.get("event_title")
        or f"event_{fallback_index}"
    )

    return str(value)


# ============================================================
# 行情 / 信号标准化
# ============================================================

def normalize_market_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None

    symbol = normalize_symbol(
        row.get("symbol")
        or row.get("ticker")
        or row.get("code")
    )

    if not symbol:
        return None

    price = safe_float(
        first_present(
            row,
            [
                "price",
                "latest_price",
                "close",
                "last",
            ],
        )
    )

    change_pct = safe_float(
        first_present(
            row,
            [
                "change_pct",
                "pct_change",
                "return_pct",
                "day_change_pct",
            ],
        )
    )

    volume_ratio = safe_float(
        first_present(
            row,
            [
                "volume_ratio",
                "relative_volume",
                "relative_volume_ratio",
            ],
            1.0,
        ),
        1.0,
    )

    score = safe_float(
        first_present(
            row,
            [
                "score",
                "signal_score",
                "watch_score",
                "observation_score",
            ],
        )
    )

    risk_text = str(
        first_present(
            row,
            [
                "risk",
                "risk_label",
                "risk_level",
            ],
            "",
        )
    )

    direction = str(
        first_present(
            row,
            [
                "direction",
                "signal",
                "signal_label",
                "trend",
            ],
            "",
        )
    )

    return {
        "symbol": symbol,
        "price": price,
        "change_pct": change_pct,
        "volume_ratio": volume_ratio,
        "score": score,
        "risk": risk_text,
        "direction": direction,
        "source": first_present(row, ["source"], "--"),
        "updated_at": first_present(row, ["updated_at", "timestamp", "time"], "--"),
        "raw": row,
    }


def normalize_rows(
    rows: Optional[Iterable[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    output = []

    for row in rows or []:
        normalized = normalize_market_row(row)

        if normalized is not None:
            output.append(normalized)

    return output


def merge_market_and_signal_rows(
    market_rows: Optional[Iterable[Dict[str, Any]]] = None,
    signal_rows: Optional[Iterable[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}

    for row in normalize_rows(market_rows):
        merged[row["symbol"]] = row

    for row in normalize_rows(signal_rows):
        existing = merged.get(row["symbol"], {})

        combined = {
            **existing,
            **{
                key: value
                for key, value in row.items()
                if value not in [None, "", "--"]
            },
        }

        combined["symbol"] = row["symbol"]
        merged[row["symbol"]] = combined

    return list(merged.values())


# ============================================================
# 单标的评分
# ============================================================

def is_positive_direction(text: str) -> bool:
    lowered = str(text or "").lower()

    return (
        "强" in lowered
        or "bull" in lowered
        or "positive" in lowered
        or "up" in lowered
    )


def is_negative_direction(text: str) -> bool:
    lowered = str(text or "").lower()

    return (
        "弱" in lowered
        or "bear" in lowered
        or "negative" in lowered
        or "down" in lowered
    )


def is_high_risk(text: str) -> bool:
    lowered = str(text or "").lower()

    return (
        "高" in lowered
        or "危险" in lowered
        or "high" in lowered
        or "risk" in lowered
        or "volatile" in lowered
    )


def score_market_row(row: Dict[str, Any]) -> Dict[str, Any]:
    change_pct = safe_float(row.get("change_pct"))
    volume_ratio = safe_float(row.get("volume_ratio"), 1.0)
    raw_score = safe_float(row.get("score"))
    direction = str(row.get("direction") or "")
    risk = str(row.get("risk") or "")

    price_momentum_score = clamp(change_pct * 4.0, -30.0, 30.0)

    volume_score = 0.0
    if volume_ratio >= 2.0:
        volume_score = 14.0
    elif volume_ratio >= 1.5:
        volume_score = 10.0
    elif volume_ratio >= 1.2:
        volume_score = 6.0
    elif 0 < volume_ratio <= 0.6:
        volume_score = -6.0

    signal_score = 0.0
    if raw_score > 0:
        signal_score = clamp(raw_score / 4.0, 0.0, 20.0)
    elif raw_score < 0:
        signal_score = clamp(raw_score / 4.0, -20.0, 0.0)

    direction_score = 0.0
    if is_positive_direction(direction):
        direction_score = 8.0
    elif is_negative_direction(direction):
        direction_score = -8.0

    risk_penalty = -10.0 if is_high_risk(risk) and change_pct < 0 else 0.0

    composite = (
        50.0
        + price_momentum_score
        + volume_score
        + signal_score
        + direction_score
        + risk_penalty
    )

    composite = clamp(composite, 0.0, 100.0)

    return {
        "symbol": row.get("symbol"),
        "price": row.get("price"),
        "change_pct": round(change_pct, 4),
        "volume_ratio": round(volume_ratio, 4),
        "raw_signal_score": raw_score,
        "direction": direction,
        "risk": risk,
        "price_momentum_score": round(price_momentum_score, 4),
        "volume_score": round(volume_score, 4),
        "signal_score": round(signal_score, 4),
        "direction_score": round(direction_score, 4),
        "risk_penalty": round(risk_penalty, 4),
        "composite_score": round(composite, 4),
    }


# ============================================================
# 事件分标准化
# ============================================================

def normalize_top_event(row: Dict[str, Any], fallback_index: int = 0) -> Dict[str, Any]:
    current_score = safe_float(
        first_present(
            row,
            [
                "current_score",
                "event_score",
                "score",
                "estimated_event_score",
            ],
            0.0,
        )
    )

    return {
        "event_id": unique_event_id(row, fallback_index),
        "title": row.get("event_title") or row.get("title") or row.get("headline") or "--",
        "source": row.get("source") or "--",
        "published_at": row.get("published_at") or row.get("created_at") or "--",
        "direction_label": row.get("direction_label") or row.get("direction") or row.get("estimated_direction") or "--",
        "event_type_name": row.get("event_type_name") or row.get("event_type") or "--",
        "current_score": round(current_score, 4),
        "status": row.get("status") or "--",
        "reason": row.get("reason") or row.get("summary") or "--",
    }


def normalize_event_score_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None

    major_theme_id = str(row.get("major_theme_id") or "").strip()
    subtheme_id = str(row.get("subtheme_id") or "").strip()

    if not major_theme_id and not subtheme_id:
        return None

    event_score = safe_float(
        first_present(
            row,
            [
                "event_score",
                "event_score_total",
                "current_score",
                "score",
                "estimated_event_score",
            ],
            0.0,
        )
    )

    positive_event_score = safe_float(
        first_present(
            row,
            [
                "positive_event_score",
                "positive_score",
            ],
            max(event_score, 0.0),
        )
    )

    negative_event_score = safe_float(
        first_present(
            row,
            [
                "negative_event_score",
                "negative_score",
            ],
            min(event_score, 0.0),
        )
    )

    top_events_raw = row.get("top_events", [])

    if not isinstance(top_events_raw, list):
        top_events_raw = []

    top_events = [
        normalize_top_event(item, fallback_index=index)
        for index, item in enumerate(top_events_raw)
        if isinstance(item, dict)
    ]

    if not top_events:
        top_events = [
            normalize_top_event(row, fallback_index=0)
        ]

    event_count = safe_int(
        first_present(
            row,
            [
                "event_count",
                "source_event_count",
            ],
            len(top_events),
        ),
        len(top_events),
    )

    active_event_count = safe_int(
        row.get("active_event_count"),
        0,
    )

    decayed_event_count = safe_int(
        row.get("decayed_event_count"),
        0,
    )

    if active_event_count + decayed_event_count == 0:
        status = str(row.get("status") or "").lower()

        if status == "decayed":
            decayed_event_count = event_count
        else:
            active_event_count = event_count

    positive_event_count = safe_int(
        row.get("positive_event_count"),
        0,
    )

    negative_event_count = safe_int(
        row.get("negative_event_count"),
        0,
    )

    if positive_event_count + negative_event_count == 0:
        positive_event_count = sum(
            safe_float(item.get("current_score")) > 0
            for item in top_events
        )

        negative_event_count = sum(
            safe_float(item.get("current_score")) < 0
            for item in top_events
        )

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": row.get("major_theme_name") or row.get("major_display_name") or major_theme_id,
        "major_display_name": row.get("major_display_name") or row.get("major_theme_name") or major_theme_id,
        "subtheme_id": subtheme_id,
        "subtheme_name": row.get("subtheme_name") or subtheme_id,
        "event_score": event_score,
        "positive_event_score": positive_event_score,
        "negative_event_score": negative_event_score,
        "event_count": max(1, event_count),
        "active_event_count": active_event_count,
        "decayed_event_count": decayed_event_count,
        "positive_event_count": positive_event_count,
        "negative_event_count": negative_event_count,
        "top_events": top_events,
        "direction": row.get("direction") or row.get("estimated_direction") or "--",
        "title": row.get("event_title") or row.get("title") or row.get("headline") or "--",
        "source": row.get("source") or "--",
        "reason": row.get("reason") or row.get("summary") or "--",
        "raw": row,
    }


def aggregate_event_scores(
    event_scores: Optional[Iterable[Dict[str, Any]]] = None,
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)

    for row in event_scores or []:
        normalized = normalize_event_score_row(row)

        if not normalized:
            continue

        key = (
            normalized["major_theme_id"],
            normalized["subtheme_id"],
        )

        grouped[key].append(normalized)

    output = {}

    for key, rows in grouped.items():
        total = sum(safe_float(row["event_score"]) for row in rows)
        positive_score = sum(safe_float(row["positive_event_score"]) for row in rows)
        negative_score = sum(safe_float(row["negative_event_score"]) for row in rows)
        event_count = sum(safe_int(row.get("event_count"), 1) for row in rows)
        active_event_count = sum(safe_int(row.get("active_event_count")) for row in rows)
        decayed_event_count = sum(safe_int(row.get("decayed_event_count")) for row in rows)
        positive_event_count = sum(safe_int(row.get("positive_event_count")) for row in rows)
        negative_event_count = sum(safe_int(row.get("negative_event_count")) for row in rows)

        top_events = []

        for row in rows:
            top_events.extend(row.get("top_events", []))

        top_events = sorted(
            top_events,
            key=lambda item: abs(safe_float(item.get("current_score"))),
            reverse=True,
        )[:10]

        output[key] = {
            "event_score_total": round(total, 4),
            "event_score_avg": round(total / max(1, len(rows)), 4),
            "positive_event_score": round(positive_score, 4),
            "negative_event_score": round(negative_score, 4),
            "event_count": event_count,
            "active_event_count": active_event_count,
            "decayed_event_count": decayed_event_count,
            "positive_event_count": positive_event_count,
            "negative_event_count": negative_event_count,
            "top_events": top_events,
        }

    return output


# ============================================================
# 细分主题评分部件
# ============================================================

def calculate_breadth_score(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {
            "breadth_score": 0.0,
            "positive_ratio": 0.0,
            "positive_count": 0,
            "negative_count": 0,
        }

    positive_count = sum(safe_float(row.get("change_pct")) > 0 for row in rows)
    negative_count = sum(safe_float(row.get("change_pct")) < 0 for row in rows)
    positive_ratio = positive_count / max(1, len(rows))

    breadth_score = clamp((positive_ratio - 0.5) * 60.0, -30.0, 30.0)

    return {
        "breadth_score": round(breadth_score, 4),
        "positive_ratio": round(positive_ratio, 4),
        "positive_count": positive_count,
        "negative_count": negative_count,
    }


def calculate_leader_score(scored_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not scored_rows:
        return {
            "leader_score": 0.0,
            "leaders": [],
        }

    leaders = sorted(
        scored_rows,
        key=lambda item: safe_float(item.get("composite_score")),
        reverse=True,
    )[:5]

    leader_avg = (
        sum(safe_float(item.get("composite_score")) for item in leaders)
        / max(1, len(leaders))
    )

    leader_score = clamp((leader_avg - 50.0) * 0.7, -25.0, 25.0)

    return {
        "leader_score": round(leader_score, 4),
        "leaders": leaders,
    }


def calculate_volume_confirmation(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {
            "volume_confirmation_score": 0.0,
            "average_volume_ratio": 0.0,
        }

    average_volume_ratio = (
        sum(safe_float(row.get("volume_ratio"), 1.0) for row in rows)
        / max(1, len(rows))
    )

    if average_volume_ratio >= 2.0:
        score = 15.0
    elif average_volume_ratio >= 1.5:
        score = 10.0
    elif average_volume_ratio >= 1.2:
        score = 6.0
    elif average_volume_ratio >= 0.8:
        score = 0.0
    else:
        score = -6.0

    return {
        "volume_confirmation_score": round(score, 4),
        "average_volume_ratio": round(average_volume_ratio, 4),
    }


def calculate_risk_penalty(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {
            "risk_penalty": 0.0,
            "high_risk_count": 0,
            "high_risk_ratio": 0.0,
        }

    high_risk_count = sum(is_high_risk(row.get("risk", "")) for row in rows)
    high_risk_ratio = high_risk_count / max(1, len(rows))

    penalty = -20.0 * high_risk_ratio

    return {
        "risk_penalty": round(penalty, 4),
        "high_risk_count": high_risk_count,
        "high_risk_ratio": round(high_risk_ratio, 4),
    }


def estimate_seven_day_score(
    today_score: float,
    event_score_component: float,
    breadth_score: float,
    volume_score: float,
) -> float:
    """
    当前没有真实 7 天资讯库时，先生成一个稳定的 7 天估算分：
    - 今日分权重 55%
    - 事件分权重 20%
    - 扩散度权重 15%
    - 成交量确认权重 10%

    后续接入东方财富 / 事件库后，这里会替换为真实 7 天事件分与 7 天行情确认分。
    """
    event_base = 50.0 + clamp(event_score_component, -25.0, 25.0)
    breadth_base = 50.0 + clamp(breadth_score, -30.0, 30.0)
    volume_base = 50.0 + clamp(volume_score, -15.0, 15.0)

    score = (
        safe_float(today_score) * 0.55
        + event_base * 0.20
        + breadth_base * 0.15
        + volume_base * 0.10
    )

    return clamp(score, 0.0, 100.0)


def build_subtheme_reason(
    subtheme_name: str,
    today_score: float,
    seven_day_score: float,
    breadth: Dict[str, Any],
    leader: Dict[str, Any],
    volume: Dict[str, Any],
    risk: Dict[str, Any],
    event_info: Dict[str, Any],
) -> str:
    reasons = []

    score_change_points = score_change_to_points(today_score, seven_day_score)

    if score_change_points > 0:
        reasons.append("今日较7天均值升温")
    elif score_change_points < 0:
        reasons.append("今日较7天均值降温")
    else:
        reasons.append("今日与7天均值基本持平")

    positive_ratio = safe_float(breadth.get("positive_ratio"))

    if positive_ratio >= 0.65:
        reasons.append("板块内上涨扩散较好")
    elif positive_ratio <= 0.35:
        reasons.append("板块内上涨扩散不足")
    else:
        reasons.append("板块扩散中性")

    leaders = leader.get("leaders", [])

    if leaders:
        leader_symbols = [
            item.get("symbol")
            for item in leaders[:3]
            if item.get("symbol")
        ]

        if leader_symbols:
            reasons.append("龙头：" + " / ".join(leader_symbols))

    average_volume_ratio = safe_float(volume.get("average_volume_ratio"), 1.0)

    if average_volume_ratio >= 1.5:
        reasons.append("成交量有确认")
    elif average_volume_ratio < 0.8:
        reasons.append("成交量确认不足")

    if safe_int(event_info.get("event_count")) > 0:
        if safe_float(event_info.get("event_score_total")) > 0:
            reasons.append("事件分偏利好")
        elif safe_float(event_info.get("event_score_total")) < 0:
            reasons.append("事件分偏利空")

    if safe_float(risk.get("high_risk_ratio")) >= 0.4:
        reasons.append("高风险标的占比较高")

    if not reasons:
        return f"{subtheme_name} 当前缺少有效行情确认。"

    return "，".join(reasons) + "。"


def compact_symbol_list(symbols: List[str], max_count: int = 8) -> str:
    clean = [
        normalize_symbol(symbol)
        for symbol in symbols
        if normalize_symbol(symbol)
    ]

    if len(clean) <= max_count:
        return " / ".join(clean)

    return " / ".join(clean[:max_count]) + f" 等 {len(clean)} 只"



def subtheme_observed(
    subtheme_score: Dict[str, Any],
) -> bool:
    """
    判断细分板块是否拥有足够信息参与大方向总分。

    逻辑：
    1. 有行情覆盖：参与。
    2. 有有效事件分：参与。
    3. 两者都没有：保留展示，但不参与大方向加权，避免把主线分数稀释。
    """
    matched_symbol_count = safe_int(
        subtheme_score.get("matched_symbol_count")
    )

    event_count = safe_int(
        subtheme_score.get("event_count")
    )

    event_score_total = abs(
        safe_float(
            subtheme_score.get("event_score_total")
        )
    )

    return (
        matched_symbol_count > 0
        or
        event_count > 0
        or
        event_score_total > 0
    )


def subtheme_major_weight(
    subtheme_score: Dict[str, Any],
) -> float:
    """
    计算细分板块参与大方向总分的权重。

    权重来源：
    - 覆盖率：有行情覆盖才有基础权重。
    - 匹配股票数量：多个股票共同确认，比单一股票更可靠。
    - 事件分：有新闻事件确认的方向应提高权重。
    - 热度：强势细分板块在识别市场主线时更重要。
    """
    if not subtheme_observed(subtheme_score):
        return 0.0

    coverage_ratio = safe_float(
        subtheme_score.get("coverage_ratio")
    )

    matched_symbol_count = safe_int(
        subtheme_score.get("matched_symbol_count")
    )

    event_count = safe_int(
        subtheme_score.get("event_count")
    )

    event_score_total = abs(
        safe_float(
            subtheme_score.get("event_score_total")
        )
    )

    today_score = safe_float(
        subtheme_score.get("today_score"),
        50.0
    )

    coverage_weight = clamp(
        coverage_ratio,
        0.20,
        1.00
    )

    symbol_weight = 1.0 + min(
        1.20,
        math.log1p(
            max(
                0,
                matched_symbol_count
            )
        )
        / 2.5
    )

    event_weight = 1.0 + min(
        1.00,
        event_count * 0.18 + event_score_total / 15.0
    )

    heat_weight = 1.0 + clamp(
        (
            today_score
            -
            50.0
        )
        /
        100.0,
        -0.20,
        0.50
    )

    return round(
        max(
            0.0,
            coverage_weight
            *
            symbol_weight
            *
            event_weight
            *
            heat_weight
        ),
        6
    )


def weighted_average_score(
    rows: List[Dict[str, Any]],
    score_key: str,
    weight_key: str = "major_weight",
    default: float = 50.0,
) -> float:
    weighted_total = 0.0
    weight_sum = 0.0

    for row in rows:
        weight = safe_float(
            row.get(weight_key)
        )

        if weight <= 0:
            continue

        weighted_total += (
            safe_float(
                row.get(score_key),
                default
            )
            *
            weight
        )

        weight_sum += weight

    if weight_sum <= 0:
        return default

    return weighted_total / weight_sum


# ============================================================
# 细分主题评分
# ============================================================

def score_subtheme(
    major_theme_id: str,
    subtheme_id: str,
    subtheme: Dict[str, Any],
    row_index: Dict[str, Dict[str, Any]],
    event_aggregates: Dict[Tuple[str, str], Dict[str, Any]],
) -> Dict[str, Any]:
    symbols = [
        normalize_symbol(symbol)
        for symbol in subtheme.get("symbols", [])
    ]

    symbols = [
        symbol
        for symbol in symbols
        if symbol
    ]

    matched_rows = [
        row_index[symbol]
        for symbol in symbols
        if symbol in row_index
    ]

    scored_rows = [
        score_market_row(row)
        for row in matched_rows
    ]

    market_score = 50.0

    if scored_rows:
        market_score = (
            sum(safe_float(item.get("composite_score")) for item in scored_rows)
            / max(1, len(scored_rows))
        )

    breadth = calculate_breadth_score(matched_rows)
    leader = calculate_leader_score(scored_rows)
    volume = calculate_volume_confirmation(matched_rows)
    risk = calculate_risk_penalty(matched_rows)

    event_info = event_aggregates.get(
        (major_theme_id, subtheme_id),
        {
            "event_score_total": 0.0,
            "event_score_avg": 0.0,
            "event_count": 0,
            "positive_event_count": 0,
            "negative_event_count": 0,
            "top_events": [],
        },
    )

    event_score_total = safe_float(
        event_info.get("event_score_total")
    )

    event_count = safe_int(
        event_info.get("event_count")
    )

    active_event_count = safe_int(
        event_info.get("active_event_count")
    )

    decayed_event_count = safe_int(
        event_info.get("decayed_event_count")
    )

    positive_event_score = safe_float(
        event_info.get("positive_event_score")
    )

    negative_event_score = safe_float(
        event_info.get("negative_event_score")
    )

    event_score_component = clamp(
        event_score_total * 2.0,
        -25.0,
        25.0,
    )

    composite_score = (
        market_score * 0.45
        + (50.0 + breadth["breadth_score"]) * 0.15
        + (50.0 + leader["leader_score"]) * 0.15
        + (50.0 + volume["volume_confirmation_score"]) * 0.10
        + (50.0 + event_score_component) * 0.10
        + (50.0 + risk["risk_penalty"]) * 0.05
    )

    today_score = clamp(composite_score, 0.0, 100.0)

    seven_day_score = estimate_seven_day_score(
        today_score=today_score,
        event_score_component=event_score_component,
        breadth_score=safe_float(breadth.get("breadth_score")),
        volume_score=safe_float(volume.get("volume_confirmation_score")),
    )

    today_points = score_to_points(today_score)
    seven_day_points = score_to_points(seven_day_score)
    score_change = today_score - seven_day_score
    score_change_points = today_points - seven_day_points

    heatmap = theme_universe.heatmap_bucket(today_score)

    today_reason = build_subtheme_reason(
        subtheme_name=str(subtheme.get("name") or subtheme_id),
        today_score=today_score,
        seven_day_score=seven_day_score,
        breadth=breadth,
        leader=leader,
        volume=volume,
        risk=risk,
        event_info=event_info,
    )

    result = {
        "major_theme_id": major_theme_id,
        "subtheme_id": subtheme_id,
        "subtheme_name": subtheme.get("name"),
        "name": subtheme.get("name"),
        "description": subtheme.get("description"),
        "symbols": symbols,
        "symbols_text": compact_symbol_list(symbols),
        "etfs": list(subtheme.get("etfs", [])),
        "matched_symbol_count": len(matched_rows),
        "total_symbol_count": len(symbols),
        "coverage_ratio": round(len(matched_rows) / max(1, len(symbols)), 4),

        "composite_score": round(today_score, 4),
        "today_score": round(today_score, 4),
        "today_points": today_points,
        "today_points_text": signed_points_text(today_points),
        "seven_day_score": round(seven_day_score, 4),
        "seven_day_points": seven_day_points,
        "seven_day_points_text": signed_points_text(seven_day_points),
        "score_change": round(score_change, 4),
        "score_change_points": score_change_points,
        "score_change_points_text": signed_points_text(score_change_points),
        "score_change_label": score_change_label(score_change_points),

        "market_score": round(market_score, 4),
        "event_score_total": round(event_score_total, 4),
        "event_score_component": round(event_score_component, 4),
        "event_count": event_count,
        "active_event_count": active_event_count,
        "decayed_event_count": decayed_event_count,
        "positive_event_score": round(positive_event_score, 4),
        "negative_event_score": round(negative_event_score, 4),
        "positive_event_count": safe_int(event_info.get("positive_event_count")),
        "negative_event_count": safe_int(event_info.get("negative_event_count")),
        "top_events": event_info.get("top_events", []),
        "event_info": event_info,
        "breadth": breadth,
        "leader": leader,
        "volume": volume,
        "risk": risk,
        "heatmap": heatmap,
        "heat_level": heat_level_from_score(today_score),
        "today_reason": today_reason,
        "reason": today_reason,
        "top_symbols": leader["leaders"],
        "all_scored_symbols": scored_rows,
        "score_explanation": {
            "formula": "今日分 = 行情均分45% + 扩散度15% + 龙头强度15% + 成交量确认10% + 事件分10% + 风险调整5%",
            "seven_day_formula": "7天分当前为估算：今日行情55% + 事件分20% + 扩散度15% + 成交量10%；后续接入真实7天资讯事件分。",
            "major_weight_note": "有行情或事件的细分板块参与大方向总分；完全无数据的细分板块保留展示但不稀释大方向分数。",
            "storage_note": "这里保存的是主题评分摘要，不替代原始行情数据。",
        },
    }

    result["observed"] = subtheme_observed(result)
    result["major_weight"] = subtheme_major_weight(result)

    if not result["observed"]:
        result["data_quality"] = "unobserved"
        result["data_quality_message"] = "当前细分板块暂无行情覆盖和有效事件分，暂不参与大方向加权。"
    elif result["coverage_ratio"] < 0.20:
        result["data_quality"] = "low_coverage"
        result["data_quality_message"] = "当前细分板块覆盖率偏低，已参与评分但置信度较低。"
    else:
        result["data_quality"] = "normal"
        result["data_quality_message"] = "当前细分板块已有行情或事件确认。"

    return result



def clamp_int(
    value: int,
    lower: int,
    upper: int,
) -> int:
    return max(
        lower,
        min(
            upper,
            int(value),
        ),
    )


def calculate_major_mainline_points(
    subtheme_scores: List[Dict[str, Any]],
    point_key: str,
    event_score_total: float,
) -> Dict[str, Any]:
    """
    大方向 UI 点数计算。

    目的：
    - 避免大方向分被未覆盖、无行情、无事件的细分板块稀释。
    - 让大方向“今日 +几”更贴近真正活跃的细分主线。
    - 例如半导体下 3 个活跃细分分别为 +2、+2、+1，
      大方向可以显示 +5，而不是被平均成 +1。

    规则：
    1. 只看 observed=True 的细分板块。
    2. 取最强 3 个正贡献细分点数。
    3. 取最弱 2 个负贡献细分点数。
    4. 事件分最多贡献 ±2。
    5. 最终限制在 -5 到 +5。
    """
    observed_rows = [
        item
        for item in subtheme_scores
        if subtheme_observed(item)
    ]

    positive_points = sorted(
        [
            safe_int(item.get(point_key))
            for item in observed_rows
            if safe_int(item.get(point_key)) > 0
        ],
        reverse=True,
    )

    negative_points = sorted(
        [
            safe_int(item.get(point_key))
            for item in observed_rows
            if safe_int(item.get(point_key)) < 0
        ]
    )

    positive_contribution = sum(
        positive_points[:3]
    )

    negative_contribution = sum(
        negative_points[:2]
    )

    event_points = clamp_int(
        round(
            safe_float(event_score_total) / 3.0
        ),
        -2,
        2,
    )

    raw_points = (
        positive_contribution
        +
        negative_contribution
        +
        event_points
    )

    final_points = clamp_int(
        raw_points,
        -5,
        5,
    )

    return {
        "points": final_points,
        "positive_contribution": positive_contribution,
        "negative_contribution": negative_contribution,
        "event_points": event_points,
        "raw_points": raw_points,
        "observed_subtheme_count": len(observed_rows),
        "positive_point_count": len(positive_points),
        "negative_point_count": len(negative_points),
        "positive_points_used": positive_points[:3],
        "negative_points_used": negative_points[:2],
    }


def score_from_mainline_points(
    points: int,
    fallback_score: float,
) -> float:
    """
    把 -5 到 +5 的主线点数转换成热力图 0-100 分。

    注意：
    - 这是 UI 热度分，不是单纯平均收益分。
    - 目的是让热力图颜色和“今日 +几”一致。
    """
    point_score = 50.0 + safe_int(points) * 9.0

    fallback = safe_float(
        fallback_score,
        50.0,
    )

    if points > 0:
        return clamp(
            max(
                fallback,
                point_score,
            ),
            0.0,
            100.0,
        )

    if points < 0:
        return clamp(
            min(
                fallback,
                point_score,
            ),
            0.0,
            100.0,
        )

    return clamp(
        fallback,
        0.0,
        100.0,
    )


def major_theme_confidence_level(
    observed_subtheme_count: int,
    subtheme_count: int,
    coverage_ratio: float,
) -> str:
    if subtheme_count <= 0:
        return "unknown"

    observed_ratio = observed_subtheme_count / max(
        1,
        subtheme_count,
    )

    if observed_ratio >= 0.60 and coverage_ratio >= 0.35:
        return "high"

    if observed_ratio >= 0.35 or coverage_ratio >= 0.20:
        return "medium"

    return "low"


def major_theme_confidence_message(
    level: str,
    observed_subtheme_count: int,
    subtheme_count: int,
    coverage_ratio: float,
) -> str:
    percent = round(
        coverage_ratio * 100,
        1,
    )

    if level == "high":
        return (
            f"可信度较高：{observed_subtheme_count}/{subtheme_count} 个细分板块有行情或事件确认，"
            f"普通覆盖率 {percent}%。"
        )

    if level == "medium":
        return (
            f"可信度中等：{observed_subtheme_count}/{subtheme_count} 个细分板块有行情或事件确认，"
            f"普通覆盖率 {percent}%。"
        )

    if level == "low":
        return (
            f"可信度偏低：仅 {observed_subtheme_count}/{subtheme_count} 个细分板块有行情或事件确认，"
            f"普通覆盖率 {percent}%；热力图可看方向，但不宜过度解读。"
        )

    return "可信度未知：当前主题结构或覆盖数据不足。"



# ============================================================
# 大行业评分
# ============================================================

def build_major_event_summary(
    subtheme_scores: List[Dict[str, Any]],
) -> Dict[str, Any]:
    event_score_total = sum(
        safe_float(item.get("event_score_total"))
        for item in subtheme_scores
    )

    positive_event_score = sum(
        safe_float(item.get("positive_event_score"))
        for item in subtheme_scores
    )

    negative_event_score = sum(
        safe_float(item.get("negative_event_score"))
        for item in subtheme_scores
    )

    event_count = sum(
        safe_int(item.get("event_count"))
        for item in subtheme_scores
    )

    active_event_count = sum(
        safe_int(item.get("active_event_count"))
        for item in subtheme_scores
    )

    decayed_event_count = sum(
        safe_int(item.get("decayed_event_count"))
        for item in subtheme_scores
    )

    positive_event_count = sum(
        safe_int(item.get("positive_event_count"))
        for item in subtheme_scores
    )

    negative_event_count = sum(
        safe_int(item.get("negative_event_count"))
        for item in subtheme_scores
    )

    top_events = []

    for item in subtheme_scores:
        top_events.extend(item.get("top_events", []))

    top_events = sorted(
        top_events,
        key=lambda event: abs(safe_float(event.get("current_score"))),
        reverse=True,
    )[:10]

    event_score_component = clamp(
        event_score_total * 2.0,
        -25.0,
        25.0,
    )

    return {
        "event_score_total": round(event_score_total, 4),
        "event_score_component": round(event_score_component, 4),
        "positive_event_score": round(positive_event_score, 4),
        "negative_event_score": round(negative_event_score, 4),
        "event_count": event_count,
        "active_event_count": active_event_count,
        "decayed_event_count": decayed_event_count,
        "positive_event_count": positive_event_count,
        "negative_event_count": negative_event_count,
        "top_events": top_events,
    }


def build_major_reason(
    major_name: str,
    today_score: float,
    seven_day_score: float,
    subtheme_scores: List[Dict[str, Any]],
    event_summary: Optional[Dict[str, Any]] = None,
) -> str:
    if not subtheme_scores:
        return f"{major_name} 当前没有足够行情数据。"

    score_change_points = score_change_to_points(today_score, seven_day_score)

    hot = [
        item
        for item in subtheme_scores
        if safe_float(item.get("today_score")) >= 70
    ]

    weak = [
        item
        for item in subtheme_scores
        if safe_float(item.get("today_score")) < 40
    ]

    top = sorted(
        subtheme_scores,
        key=lambda item: safe_float(item.get("today_score")),
        reverse=True,
    )[:3]

    reasons = []

    if score_change_points > 0:
        reasons.append("大方向今日较7天均值升温")
    elif score_change_points < 0:
        reasons.append("大方向今日较7天均值降温")
    else:
        reasons.append("大方向今日与7天均值基本持平")

    event_summary = event_summary or {}
    event_count = safe_int(event_summary.get("event_count"))
    event_score_total = safe_float(event_summary.get("event_score_total"))

    if event_count > 0:
        if event_score_total > 0:
            reasons.append(f"事件面偏利好（{event_count}条）")
        elif event_score_total < 0:
            reasons.append(f"事件面偏利空（{event_count}条）")
        else:
            reasons.append(f"事件面中性（{event_count}条）")

    if hot:
        reasons.append(
            "强细分：" +
            " / ".join(
                str(item.get("subtheme_name"))
                for item in hot[:3]
            )
        )

    if weak and len(weak) >= 2:
        reasons.append(
            "拖累细分：" +
            " / ".join(
                str(item.get("subtheme_name"))
                for item in weak[:3]
            )
        )

    top_names = [
        str(item.get("subtheme_name"))
        for item in top
        if item.get("subtheme_name")
    ]

    if top_names:
        reasons.append("当前核心观察：" + " / ".join(top_names))

    return "，".join(reasons) + "。"


def score_major_theme(
    major_theme_id: str,
    major_theme: Dict[str, Any],
    subtheme_scores: List[Dict[str, Any]],
) -> Dict[str, Any]:
    for item in subtheme_scores:
        item["observed"] = subtheme_observed(item)
        item["major_weight"] = subtheme_major_weight(item)

    observed_subthemes = [
        item
        for item in subtheme_scores
        if item.get("observed") is True
    ]

    event_summary = build_major_event_summary(
        subtheme_scores
    )

    event_score_total = safe_float(
        event_summary.get("event_score_total")
    )

    if not subtheme_scores:
        broad_today_score = 0.0
        broad_seven_day_score = 0.0
        core_today_score = 0.0
        core_seven_day_score = 0.0
        today_score = 0.0
        seven_day_score = 0.0
        top_subthemes = []
        observed_top_subthemes = []
    elif not observed_subthemes:
        broad_today_score = 50.0
        broad_seven_day_score = 50.0
        core_today_score = 50.0
        core_seven_day_score = 50.0
        today_score = 50.0
        seven_day_score = 50.0

        top_subthemes = sorted(
            subtheme_scores,
            key=lambda item: safe_float(
                item.get("today_score")
            ),
            reverse=True,
        )[:8]

        observed_top_subthemes = []
    else:
        observed_ranked = sorted(
            observed_subthemes,
            key=lambda item: (
                safe_float(
                    item.get("today_score")
                ),
                safe_float(
                    item.get("major_weight")
                ),
            ),
            reverse=True,
        )

        observed_top_subthemes = observed_ranked[:3]

        broad_today_score = weighted_average_score(
            observed_subthemes,
            "today_score",
            default=50.0,
        )

        broad_seven_day_score = weighted_average_score(
            observed_subthemes,
            "seven_day_score",
            default=50.0,
        )

        core_today_score = weighted_average_score(
            observed_top_subthemes,
            "today_score",
            default=broad_today_score,
        )

        core_seven_day_score = weighted_average_score(
            observed_top_subthemes,
            "seven_day_score",
            default=broad_seven_day_score,
        )

        event_base_score = 50.0 + clamp(
            event_score_total * 1.5,
            -25.0,
            25.0,
        )

        raw_today_score = (
            core_today_score * 0.60
            +
            broad_today_score * 0.30
            +
            event_base_score * 0.10
        )

        raw_seven_day_score = (
            core_seven_day_score * 0.65
            +
            broad_seven_day_score * 0.30
            +
            event_base_score * 0.05
        )

        today_score = clamp(
            raw_today_score,
            0.0,
            100.0,
        )

        seven_day_score = clamp(
            raw_seven_day_score,
            0.0,
            100.0,
        )

        top_subthemes = sorted(
            subtheme_scores,
            key=lambda item: (
                1 if subtheme_observed(item) else 0,
                safe_float(
                    item.get("today_score")
                ),
                safe_float(
                    item.get("major_weight")
                ),
            ),
            reverse=True,
        )[:8]

    today_point_detail = calculate_major_mainline_points(
        subtheme_scores=subtheme_scores,
        point_key="today_points",
        event_score_total=event_score_total,
    )

    seven_day_point_detail = calculate_major_mainline_points(
        subtheme_scores=subtheme_scores,
        point_key="seven_day_points",
        event_score_total=event_score_total * 0.50,
    )

    today_points = safe_int(
        today_point_detail.get("points")
    )

    seven_day_points = safe_int(
        seven_day_point_detail.get("points")
    )

    today_score = score_from_mainline_points(
        points=today_points,
        fallback_score=today_score,
    )

    seven_day_score = score_from_mainline_points(
        points=seven_day_points,
        fallback_score=seven_day_score,
    )

    score_change = today_score - seven_day_score

    score_change_points = clamp_int(
        today_points
        -
        seven_day_points,
        -5,
        5,
    )

    matched_symbol_count = sum(
        safe_int(
            item.get("matched_symbol_count")
        )
        for item in subtheme_scores
    )

    total_symbol_count = sum(
        safe_int(
            item.get("total_symbol_count")
        )
        for item in subtheme_scores
    )

    observed_subtheme_count = len(
        observed_subthemes
    )

    unobserved_subtheme_count = max(
        0,
        len(subtheme_scores)
        -
        observed_subtheme_count
    )

    coverage_ratio = round(
        matched_symbol_count / max(
            1,
            total_symbol_count,
        ),
        4,
    )

    confidence_level = major_theme_confidence_level(
        observed_subtheme_count=observed_subtheme_count,
        subtheme_count=len(subtheme_scores),
        coverage_ratio=coverage_ratio,
    )

    confidence_message = major_theme_confidence_message(
        level=confidence_level,
        observed_subtheme_count=observed_subtheme_count,
        subtheme_count=len(subtheme_scores),
        coverage_ratio=coverage_ratio,
    )

    positive_subtheme_count = sum(
        safe_float(
            item.get("today_score")
        ) >= 60.0
        for item in observed_subthemes
    )

    hot_subtheme_count = sum(
        safe_float(
            item.get("today_score")
        ) >= 70.0
        for item in observed_subthemes
    )

    heatmap = theme_universe.heatmap_bucket(
        today_score
    )

    major_name = major_theme.get("name")

    main_reason = build_major_reason(
        major_name=str(
            major_name
            or
            major_theme_id
        ),
        today_score=today_score,
        seven_day_score=seven_day_score,
        subtheme_scores=observed_subthemes if observed_subthemes else subtheme_scores,
        event_summary=event_summary,
    )

    if unobserved_subtheme_count > 0:
        main_reason = (
            main_reason.rstrip("。")
            +
            f"，另有 {unobserved_subtheme_count} 个细分板块暂无行情或事件确认，已排除大方向加权，避免数据缺失稀释主线。"
        )

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": major_name,
        "major_display_name": major_theme.get(
            "display_name",
            major_name,
        ),
        "name": major_theme.get(
            "display_name",
            major_name,
        ),
        "description": major_theme.get(
            "description"
        ),

        "composite_score": round(
            today_score,
            4,
        ),
        "today_score": round(
            today_score,
            4,
        ),
        "today_points": today_points,
        "today_points_text": signed_points_text(
            today_points
        ),
        "seven_day_score": round(
            seven_day_score,
            4,
        ),
        "seven_day_points": seven_day_points,
        "seven_day_points_text": signed_points_text(
            seven_day_points
        ),
        "score_change": round(
            score_change,
            4,
        ),
        "score_change_points": score_change_points,
        "score_change_points_text": signed_points_text(
            score_change_points
        ),
        "score_change_label": score_change_label(
            score_change_points
        ),

        "raw_active_today_score": round(
            broad_today_score,
            4,
        ),
        "raw_core_today_score": round(
            core_today_score,
            4,
        ),
        "raw_active_seven_day_score": round(
            broad_seven_day_score,
            4,
        ),
        "raw_core_seven_day_score": round(
            core_seven_day_score,
            4,
        ),
        "mainline_point_detail": {
            "today": today_point_detail,
            "seven_day": seven_day_point_detail,
        },

        "event_score_total": event_summary.get(
            "event_score_total",
            0.0,
        ),
        "event_score_component": event_summary.get(
            "event_score_component",
            0.0,
        ),
        "positive_event_score": event_summary.get(
            "positive_event_score",
            0.0,
        ),
        "negative_event_score": event_summary.get(
            "negative_event_score",
            0.0,
        ),
        "event_count": event_summary.get(
            "event_count",
            0,
        ),
        "active_event_count": event_summary.get(
            "active_event_count",
            0,
        ),
        "decayed_event_count": event_summary.get(
            "decayed_event_count",
            0,
        ),
        "positive_event_count": event_summary.get(
            "positive_event_count",
            0,
        ),
        "negative_event_count": event_summary.get(
            "negative_event_count",
            0,
        ),
        "top_events": event_summary.get(
            "top_events",
            [],
        ),

        "matched_symbol_count": matched_symbol_count,
        "total_symbol_count": total_symbol_count,
        "coverage_ratio": coverage_ratio,
        "subtheme_count": len(
            subtheme_scores
        ),
        "observed_subtheme_count": observed_subtheme_count,
        "unobserved_subtheme_count": unobserved_subtheme_count,
        "positive_subtheme_count": positive_subtheme_count,
        "hot_subtheme_count": hot_subtheme_count,

        "confidence_level": confidence_level,
        "confidence_message": confidence_message,
        "data_quality": confidence_level,
        "data_quality_message": confidence_message,

        "heatmap": heatmap,
        "heat_level": heat_level_from_score(
            today_score
        ),
        "main_reason": main_reason,
        "reason": main_reason,

        "score_explanation": {
            "formula": "大方向今日点数 = 最强3个活跃细分点数 + 最弱2个活跃细分点数 + 事件点数，最终限制在 -5 到 +5。",
            "score_formula": "大方向热力图分 = 主线点数映射后的热度分，并保留活跃细分加权分作为 raw_active_today_score。",
            "weighting_note": "完全没有行情和事件确认的细分板块保留展示，但不参与大方向加权，避免数据缺失导致主线分数被稀释。",
            "observed_subtheme_count": observed_subtheme_count,
            "unobserved_subtheme_count": unobserved_subtheme_count,
            "confidence_level": confidence_level,
            "confidence_message": confidence_message,
        },

        "top_subthemes": [
            {
                "subtheme_id": item.get("subtheme_id"),
                "subtheme_name": item.get("subtheme_name"),
                "today_score": item.get("today_score"),
                "today_points": item.get("today_points"),
                "today_points_text": item.get("today_points_text"),
                "seven_day_score": item.get("seven_day_score"),
                "seven_day_points": item.get("seven_day_points"),
                "seven_day_points_text": item.get("seven_day_points_text"),
                "score_change_points": item.get("score_change_points"),
                "score_change_points_text": item.get("score_change_points_text"),
                "score_change_label": item.get("score_change_label"),
                "today_reason": item.get("today_reason"),
                "heatmap": item.get("heatmap"),
                "heat_level": item.get("heat_level"),
                "symbols": item.get("symbols", []),
                "symbols_text": item.get("symbols_text", ""),
                "matched_symbol_count": item.get("matched_symbol_count"),
                "observed": item.get("observed"),
                "major_weight": item.get("major_weight"),
                "event_score_total": item.get("event_score_total"),
                "event_count": item.get("event_count"),
                "top_events": item.get("top_events", []),
                "top_symbols": [
                    symbol_row.get("symbol")
                    for symbol_row in item.get("top_symbols", [])[:5]
                ],
            }
            for item in top_subthemes
        ],

        "subthemes": subtheme_scores,
    }


# ============================================================
# 主函数：构建主题强度快照
# ============================================================

def build_theme_strength_snapshot(
    market_rows: Optional[Iterable[Dict[str, Any]]] = None,
    signal_rows: Optional[Iterable[Dict[str, Any]]] = None,
    event_scores: Optional[Iterable[Dict[str, Any]]] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    market_rows_list = list(market_rows or [])
    signal_rows_list = list(signal_rows or [])
    event_scores_list = list(event_scores or [])

    merged_rows = merge_market_and_signal_rows(
        market_rows=market_rows_list,
        signal_rows=signal_rows_list,
    )

    row_index = {
        row["symbol"]: row
        for row in merged_rows
    }

    event_aggregates = aggregate_event_scores(event_scores_list)

    theme_tree = theme_universe.get_theme_tree()

    subtheme_scores = []
    major_theme_scores = []

    for major_theme_id, major_theme in theme_tree.items():
        current_subtheme_scores = []

        for subtheme_id, subtheme in major_theme.get("subthemes", {}).items():
            score = score_subtheme(
                major_theme_id=major_theme_id,
                subtheme_id=subtheme_id,
                subtheme=subtheme,
                row_index=row_index,
                event_aggregates=event_aggregates,
            )

            current_subtheme_scores.append(score)
            subtheme_scores.append(score)

        major_score = score_major_theme(
            major_theme_id=major_theme_id,
            major_theme=major_theme,
            subtheme_scores=current_subtheme_scores,
        )

        major_theme_scores.append(major_score)

    major_theme_scores.sort(
        key=lambda item: safe_float(item.get("today_score")),
        reverse=True,
    )

    subtheme_scores.sort(
        key=lambda item: safe_float(item.get("today_score")),
        reverse=True,
    )

    total_theme_event_score = sum(
        safe_float(item.get("event_score_total"))
        for item in major_theme_scores
    )

    total_event_count = sum(
        safe_int(item.get("event_count"))
        for item in major_theme_scores
    )

    event_linked_major_count = sum(
        safe_int(item.get("event_count")) > 0
        for item in major_theme_scores
    )

    event_linked_subtheme_count = sum(
        safe_int(item.get("event_count")) > 0
        for item in subtheme_scores
    )

    snapshot = {
        "ok": True,
        "module": "theme_strength_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_iso(),
        "score_schema": "major_today_7day_subtheme_reason_event_integrated_v2",
        "input": {
            "market_row_count": len(market_rows_list),
            "signal_row_count": len(signal_rows_list),
            "merged_symbol_count": len(merged_rows),
            "event_score_count": len(event_scores_list),
        },
        "summary": {
            "major_theme_count": len(major_theme_scores),
            "subtheme_count": len(subtheme_scores),
            "event_score_total": round(total_theme_event_score, 4),
            "event_count": total_event_count,
            "event_linked_major_count": event_linked_major_count,
            "event_linked_subtheme_count": event_linked_subtheme_count,
            "hot_major_themes": [
                item["major_display_name"]
                for item in major_theme_scores
                if safe_float(item.get("today_score")) >= 70
            ][:10],
            "hot_subthemes": [
                item["subtheme_name"]
                for item in subtheme_scores
                if safe_float(item.get("today_score")) >= 70
            ][:15],
            "event_driven_major_themes": [
                item["major_display_name"]
                for item in major_theme_scores
                if safe_int(item.get("event_count")) > 0
            ][:10],
            "top_major_theme": major_theme_scores[0] if major_theme_scores else None,
            "top_subtheme": subtheme_scores[0] if subtheme_scores else None,
        },
        "major_themes": major_theme_scores,
        "subthemes": subtheme_scores,
        "methodology": {
            "major_view": "上方大方向蓝白热力图，每个方格显示今日分和7天分。",
            "subtheme_view": "点击大方向后，下方展示细分板块：今日分、7天分、变化、原因、股票。",
            "today_score_formula": "细分板块今日分 = 行情均分45% + 扩散度15% + 龙头强度15% + 成交量确认10% + 事件分10% + 风险调整5%；大方向今日点数 = 最强3个活跃细分点数 + 最弱2个活跃细分点数 + 事件点数，最终限制在 -5 到 +5。",
            "event_score_integration": "事件分来自 event_scoring_engine.py，按 major_theme_id + subtheme_id 汇总；事件分组件限制在 -25 到 +25，防止新闻噪音压过行情确认。",
            "seven_day_score_note": "当前7天分为估算版；接入东方财富资讯和7天事件库后替换为真实7天事件分。",
            "ui_note": "分数越高蓝色越深；分数低用灰白；风险高可用淡红边框提示。无行情且无事件的细分板块不会稀释大方向总分，大方向今日点数更贴近当前活跃主线。",
        },
    }

    if persist:
        safe_json_write(LATEST_THEME_STRENGTH_FILE, snapshot)

    return snapshot


def get_latest_theme_strength_snapshot() -> Dict[str, Any]:
    return safe_json_read(
        LATEST_THEME_STRENGTH_FILE,
        default={
            "ok": False,
            "message": "theme strength snapshot not generated yet",
            "major_themes": [],
            "subthemes": [],
        },
    )


# ============================================================
# Demo 数据
# ============================================================

def demo_market_rows() -> List[Dict[str, Any]]:
    return [
        {"symbol": "FCX", "price": 52.1, "change_pct": 3.2, "volume_ratio": 1.8, "score": 72, "direction": "偏强"},
        {"symbol": "SCCO", "price": 112.0, "change_pct": 2.4, "volume_ratio": 1.5, "score": 66, "direction": "偏强"},
        {"symbol": "NEM", "price": 41.2, "change_pct": 1.1, "volume_ratio": 1.2, "score": 55, "direction": "温和"},
        {"symbol": "NVDA", "price": 135.0, "change_pct": 2.8, "volume_ratio": 1.6, "score": 78, "direction": "偏强"},
        {"symbol": "VRT", "price": 94.0, "change_pct": 4.5, "volume_ratio": 2.1, "score": 82, "direction": "偏强"},
        {"symbol": "LLY", "price": 890.0, "change_pct": -0.8, "volume_ratio": 0.9, "score": 48, "direction": "中性"},
        {"symbol": "RKLB", "price": 8.2, "change_pct": 5.1, "volume_ratio": 2.4, "score": 80, "direction": "偏强"},
        {"symbol": "AA", "price": 38.2, "change_pct": -1.1, "volume_ratio": 0.8, "score": 42, "direction": "偏弱"},
        {"symbol": "ALB", "price": 95.4, "change_pct": -2.3, "volume_ratio": 0.7, "score": 35, "direction": "偏弱"},
    ]


def demo_event_scores() -> List[Dict[str, Any]]:
    return [
        {
            "major_theme_id": "resources_metals",
            "subtheme_id": "copper",
            "event_title": "铜价上涨，供应扰动加剧",
            "direction": "利好",
            "event_score": 8,
            "positive_event_score": 8,
            "negative_event_score": 0,
            "event_count": 1,
            "reason": "铜价和供应扰动改善铜矿企业盈利预期",
            "top_events": [
                {
                    "event_id": "demo_copper_1",
                    "title": "铜价上涨，供应扰动加剧",
                    "source": "demo",
                    "published_at": utc_iso(),
                    "direction_label": "利好",
                    "event_type_name": "供应扰动",
                    "current_score": 8,
                    "status": "active",
                    "reason": "铜价和供应扰动改善铜矿企业盈利预期",
                }
            ],
        },
        {
            "major_theme_id": "ai_technology",
            "subtheme_id": "datacenter_power_cooling",
            "event_title": "云厂商提高数据中心资本开支",
            "direction": "利好",
            "event_score": 9,
            "positive_event_score": 9,
            "negative_event_score": 0,
            "event_count": 1,
            "reason": "AI 数据中心建设直接利好电力和液冷基础设施",
            "top_events": [
                {
                    "event_id": "demo_ai_1",
                    "title": "云厂商提高数据中心资本开支",
                    "source": "demo",
                    "published_at": utc_iso(),
                    "direction_label": "利好",
                    "event_type_name": "Capex",
                    "current_score": 9,
                    "status": "active",
                    "reason": "AI 数据中心建设直接利好电力和液冷基础设施",
                }
            ],
        },
    ]


def main() -> None:
    snapshot = build_theme_strength_snapshot(
        market_rows=demo_market_rows(),
        signal_rows=[],
        event_scores=demo_event_scores(),
        persist=False,
    )

    print(json.dumps(snapshot["summary"], ensure_ascii=False, indent=2))
    print()
    print("大方向 Top 5：")

    for item in snapshot["major_themes"][:5]:
        print(
            item["major_display_name"],
            "今日",
            item["today_points_text"],
            "7天",
            item["seven_day_points_text"],
            item["score_change_label"],
            "事件数",
            item.get("event_count"),
            "事件分",
            item.get("event_score_total"),
            item["main_reason"],
        )

    print()
    print("细分板块 Top 10：")

    for item in snapshot["subthemes"][:10]:
        print(
            item["subtheme_name"],
            "今日",
            item["today_points_text"],
            "7天",
            item["seven_day_points_text"],
            item["score_change_label"],
            "事件数",
            item.get("event_count"),
            "事件分",
            item.get("event_score_total"),
            item["symbols_text"],
            item["today_reason"],
        )


if __name__ == "__main__":
    main()
