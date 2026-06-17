"""
曜衡投研台：行业 / 主题强度评分引擎

用途：
1. 读取 theme_universe.py 中的大行业、细分行业、股票池。
2. 接收市场行情 rows、市场信号 rows、事件评分 rows。
3. 计算大行业和细分行业的综合分数。
4. 输出可供蓝白热力图 UI 使用的数据结构。
5. 仅用于研究模拟，不构成真实交易建议。

设计原则：
- 不是简单看涨跌幅。
- 主题评分由行情确认、扩散度、龙头强度、成交量确认、事件分、风险惩罚共同组成。
- 资讯事件分可以后续接入东方财富、AI 分类或规则评分。
- 当前版本先支持用现有行情/信号数据计算“市场确认分”。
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


MODULE_VERSION = "1.0.0"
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


def first_present(payload: Dict[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    if not isinstance(payload, dict):
        return default

    for key in keys:
        value = payload.get(key)

        if value not in [None, "", "--"]:
            return value

    return default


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


def normalize_rows(rows: Optional[Iterable[Dict[str, Any]]]) -> List[Dict[str, Any]]:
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
    """
    market_rows 和 signal_rows 可能都包含同一股票。
    合并逻辑：
    - market_rows 提供 price/change/volume 基础行情。
    - signal_rows 可覆盖 score/risk/direction 等信号字段。
    """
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

def normalize_event_score_row(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None

    major_theme_id = str(row.get("major_theme_id") or "").strip()
    subtheme_id = str(row.get("subtheme_id") or "").strip()

    score = safe_float(
        first_present(
            row,
            [
                "event_score",
                "score",
                "estimated_event_score",
            ],
            0.0,
        )
    )

    if not major_theme_id and not subtheme_id:
        return None

    return {
        "major_theme_id": major_theme_id,
        "subtheme_id": subtheme_id,
        "event_score": score,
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
        positive_count = sum(safe_float(row["event_score"]) > 0 for row in rows)
        negative_count = sum(safe_float(row["event_score"]) < 0 for row in rows)

        output[key] = {
            "event_score_total": round(total, 4),
            "event_score_avg": round(total / max(1, len(rows)), 4),
            "event_count": len(rows),
            "positive_event_count": positive_count,
            "negative_event_count": negative_count,
            "top_events": sorted(
                rows,
                key=lambda item: abs(safe_float(item["event_score"])),
                reverse=True,
            )[:10],
        }

    return output


# ============================================================
# 细分主题评分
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

    leader_avg = sum(safe_float(item.get("composite_score")) for item in leaders) / max(1, len(leaders))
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

    event_score_component = clamp(
        safe_float(event_info.get("event_score_total")) * 2.0,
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

    composite_score = clamp(composite_score, 0.0, 100.0)

    heatmap = theme_universe.heatmap_bucket(composite_score)

    return {
        "major_theme_id": major_theme_id,
        "subtheme_id": subtheme_id,
        "subtheme_name": subtheme.get("name"),
        "description": subtheme.get("description"),
        "symbols": symbols,
        "etfs": list(subtheme.get("etfs", [])),
        "matched_symbol_count": len(matched_rows),
        "total_symbol_count": len(symbols),
        "coverage_ratio": round(len(matched_rows) / max(1, len(symbols)), 4),
        "composite_score": round(composite_score, 4),
        "market_score": round(market_score, 4),
        "event_score_component": round(event_score_component, 4),
        "event_info": event_info,
        "breadth": breadth,
        "leader": leader,
        "volume": volume,
        "risk": risk,
        "heatmap": heatmap,
        "top_symbols": leader["leaders"],
        "all_scored_symbols": scored_rows,
        "score_explanation": {
            "formula": "主题分 = 行情均分45% + 扩散度15% + 龙头强度15% + 成交量确认10% + 事件分10% + 风险调整5%",
            "storage_note": "这里保存的是主题评分摘要，不替代原始行情数据。",
        },
    }


# ============================================================
# 大行业评分
# ============================================================

def score_major_theme(
    major_theme_id: str,
    major_theme: Dict[str, Any],
    subtheme_scores: List[Dict[str, Any]],
) -> Dict[str, Any]:
    if not subtheme_scores:
        composite_score = 0.0
        top_subthemes = []
    else:
        weighted_total = 0.0
        weight_sum = 0.0

        for item in subtheme_scores:
            coverage = safe_float(item.get("coverage_ratio"))
            matched_count = safe_int(item.get("matched_symbol_count"))
            weight = max(0.25, coverage) * max(1, matched_count)

            weighted_total += safe_float(item.get("composite_score")) * weight
            weight_sum += weight

        composite_score = weighted_total / max(1.0, weight_sum)

        top_subthemes = sorted(
            subtheme_scores,
            key=lambda item: safe_float(item.get("composite_score")),
            reverse=True,
        )[:8]

    event_score_total = sum(
        safe_float(item.get("event_info", {}).get("event_score_total"))
        for item in subtheme_scores
    )

    matched_symbol_count = sum(
        safe_int(item.get("matched_symbol_count"))
        for item in subtheme_scores
    )

    total_symbol_count = sum(
        safe_int(item.get("total_symbol_count"))
        for item in subtheme_scores
    )

    positive_subtheme_count = sum(
        safe_float(item.get("composite_score")) >= 60.0
        for item in subtheme_scores
    )

    hot_subtheme_count = sum(
        safe_float(item.get("composite_score")) >= 70.0
        for item in subtheme_scores
    )

    heatmap = theme_universe.heatmap_bucket(composite_score)

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": major_theme.get("name"),
        "major_display_name": major_theme.get("display_name", major_theme.get("name")),
        "description": major_theme.get("description"),
        "composite_score": round(composite_score, 4),
        "event_score_total": round(event_score_total, 4),
        "matched_symbol_count": matched_symbol_count,
        "total_symbol_count": total_symbol_count,
        "coverage_ratio": round(matched_symbol_count / max(1, total_symbol_count), 4),
        "subtheme_count": len(subtheme_scores),
        "positive_subtheme_count": positive_subtheme_count,
        "hot_subtheme_count": hot_subtheme_count,
        "heatmap": heatmap,
        "top_subthemes": [
            {
                "subtheme_id": item.get("subtheme_id"),
                "subtheme_name": item.get("subtheme_name"),
                "composite_score": item.get("composite_score"),
                "heatmap": item.get("heatmap"),
                "matched_symbol_count": item.get("matched_symbol_count"),
                "top_symbols": [
                    symbol_row.get("symbol")
                    for symbol_row in item.get("top_symbols", [])[:5]
                ],
            }
            for item in top_subthemes
        ],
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
    merged_rows = merge_market_and_signal_rows(
        market_rows=market_rows,
        signal_rows=signal_rows,
    )

    row_index = {
        row["symbol"]: row
        for row in merged_rows
    }

    event_aggregates = aggregate_event_scores(event_scores)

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
        key=lambda item: safe_float(item.get("composite_score")),
        reverse=True,
    )

    subtheme_scores.sort(
        key=lambda item: safe_float(item.get("composite_score")),
        reverse=True,
    )

    snapshot = {
        "ok": True,
        "module": "theme_strength_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_iso(),
        "input": {
            "market_row_count": len(list(market_rows or [])) if market_rows is not None else 0,
            "signal_row_count": len(list(signal_rows or [])) if signal_rows is not None else 0,
            "merged_symbol_count": len(merged_rows),
            "event_score_count": len(list(event_scores or [])) if event_scores is not None else 0,
        },
        "summary": {
            "major_theme_count": len(major_theme_scores),
            "subtheme_count": len(subtheme_scores),
            "hot_major_themes": [
                item["major_display_name"]
                for item in major_theme_scores
                if safe_float(item.get("composite_score")) >= 70
            ][:10],
            "hot_subthemes": [
                item["subtheme_name"]
                for item in subtheme_scores
                if safe_float(item.get("composite_score")) >= 70
            ][:15],
            "top_major_theme": major_theme_scores[0] if major_theme_scores else None,
            "top_subtheme": subtheme_scores[0] if subtheme_scores else None,
        },
        "major_themes": major_theme_scores,
        "subthemes": subtheme_scores,
        "methodology": {
            "major_view": "大行业蓝白热力图",
            "subtheme_view": "点击大行业后展示细分行业热力图",
            "score_formula": "主题分 = 行情均分45% + 扩散度15% + 龙头强度15% + 成交量确认10% + 事件分10% + 风险调整5%",
            "event_note": "event_scores 当前可由规则或 AI 生成，后续接东方财富资讯后写入。",
            "ui_note": "分数越高蓝色越深；负面风险可用灰色或淡红提示。",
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
    ]


def demo_event_scores() -> List[Dict[str, Any]]:
    return [
        {
            "major_theme_id": "resources_metals",
            "subtheme_id": "copper",
            "event_title": "铜价上涨，供应扰动加剧",
            "direction": "利好",
            "event_score": 8,
            "reason": "铜价和供应扰动改善铜矿企业盈利预期",
        },
        {
            "major_theme_id": "ai_technology",
            "subtheme_id": "datacenter_power_cooling",
            "event_title": "云厂商提高数据中心资本开支",
            "direction": "利好",
            "event_score": 9,
            "reason": "AI 数据中心建设直接利好电力和液冷基础设施",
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
    print("大行业 Top 5：")
    for item in snapshot["major_themes"][:5]:
        print(
            item["major_display_name"],
            item["composite_score"],
            item["heatmap"]["label"],
        )

    print()
    print("细分主题 Top 10：")
    for item in snapshot["subthemes"][:10]:
        print(
            item["subtheme_name"],
            item["composite_score"],
            item["heatmap"]["label"],
        )


if __name__ == "__main__":
    main()
