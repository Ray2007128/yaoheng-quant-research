"""
曜衡投研台：资讯事件评分引擎

用途：
1. 把新闻、公告、研报摘要、人工输入的信息转化为可复盘的事件分。
2. 判断事件方向、事件类型、影响主题、影响细分板块和影响股票。
3. 根据半衰期自动衰减事件影响，避免旧资讯长期污染市场主线热力图。
4. 输出可接入 theme_strength_engine.py 的 event_scores。
5. 仅用于研究模拟，不构成任何真实交易建议。

核心公式：
当前事件分 = 初始事件分 × 0.5 ^ (经过天数 / 半衰期天数)
初始事件分 = 方向 × 强度 × 可信度 × (1 - 已反映折扣)

生命周期：
active：仍参与主题评分。
decayed：弱参与或只用于解释。
archived：不再参与评分，只用于复盘。
"""

from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import theme_universe


MODULE_VERSION = "1.0.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EVENT_DIR = DATA_DIR / "news_events"
EVENT_FILE = EVENT_DIR / "events.json"
LATEST_SNAPSHOT_FILE = EVENT_DIR / "latest_event_scores.json"

STATUS_ACTIVE = "active"
STATUS_DECAYED = "decayed"
STATUS_ARCHIVED = "archived"


EVENT_TYPE_CONFIG: Dict[str, Dict[str, Any]] = {
    "rumor_sentiment": {"name": "短期情绪 / 传闻", "half_life_days": 1.0, "max_life_days": 2.0, "default_intensity": 3.0},
    "analyst_rating": {"name": "分析师评级 / 目标价", "half_life_days": 2.0, "max_life_days": 7.0, "default_intensity": 4.0},
    "earnings_guidance": {"name": "财报 / 指引", "half_life_days": 5.0, "max_life_days": 15.0, "default_intensity": 6.0},
    "orders_contracts_capex": {"name": "订单 / 合同 / Capex", "half_life_days": 10.0, "max_life_days": 30.0, "default_intensity": 7.0},
    "policy_regulation": {"name": "政策 / 监管", "half_life_days": 15.0, "max_life_days": 60.0, "default_intensity": 6.0},
    "industry_trend": {"name": "产业趋势", "half_life_days": 20.0, "max_life_days": 90.0, "default_intensity": 8.0},
    "shock_disruption": {"name": "一次性冲击 / 供应扰动", "half_life_days": 5.0, "max_life_days": 20.0, "default_intensity": 6.0},
    "approval_clinical": {"name": "药品审批 / 临床数据", "half_life_days": 7.0, "max_life_days": 30.0, "default_intensity": 7.0},
    "default": {"name": "一般资讯", "half_life_days": 3.0, "max_life_days": 10.0, "default_intensity": 4.0},
}


EVENT_TYPE_KEYWORDS: Dict[str, List[str]] = {
    "rumor_sentiment": ["传闻", "据传", "社媒", "热议", "market chatter", "rumor", "speculation", "viral"],
    "analyst_rating": ["评级", "目标价", "上调评级", "下调评级", "price target", "upgrade", "downgrade", "initiates"],
    "earnings_guidance": ["财报", "业绩", "营收", "利润", "毛利率", "指引", "超预期", "不及预期", "earnings", "revenue", "guidance", "margin", "profit", "beat", "miss"],
    "orders_contracts_capex": ["订单", "合同", "中标", "资本开支", "capex", "contract", "order", "backlog", "award", "supply agreement"],
    "policy_regulation": ["政策", "监管", "关税", "补贴", "出口管制", "制裁", "FDA", "regulation", "tariff", "subsidy", "export control", "sanction"],
    "industry_trend": ["产业趋势", "长期需求", "供需缺口", "结构性增长", "主线", "周期", "secular", "long-term demand", "structural growth", "supply deficit"],
    "shock_disruption": ["事故", "罢工", "供应中断", "召回", "停产", "disruption", "strike", "accident", "recall", "shutdown", "outage"],
    "approval_clinical": ["获批", "临床", "试验", "管线", "适应症", "approval", "clinical", "trial", "pipeline", "phase 2", "phase 3"],
}


POSITIVE_KEYWORDS = [
    "利好", "上涨", "涨价", "上调", "超预期", "获批", "中标", "订单增加", "需求增长",
    "资本开支增加", "供给收缩", "供应扰动", "库存下降", "利润改善", "beat",
    "raise guidance", "approval", "surge", "strong demand", "shortage", "supply disruption",
    "inventory draw", "record revenue",
]

NEGATIVE_KEYWORDS = [
    "利空", "下跌", "降价", "下调", "不及预期", "订单减少", "需求疲弱", "库存上升",
    "亏损", "监管压力", "制裁", "事故", "召回", "利润下滑", "miss", "cut guidance",
    "decline", "weak demand", "oversupply", "inventory build", "recall", "loss",
]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: Optional[datetime] = None) -> str:
    target = value or utc_now()
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target.astimezone(timezone.utc).isoformat()


def parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    text = str(value or "").strip()
    if not text:
        return utc_now()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except Exception:
        return utc_now()


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in [None, "", "--"]:
            return default
        number = float(value)
        return number if math.isfinite(number) else default
    except Exception:
        return default


def normalize_text(value: Any) -> str:
    return str(value or "").strip().lower()


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def unique_list(values: Iterable[Any]) -> List[str]:
    seen = set()
    output = []
    for value in values or []:
        clean = normalize_symbol(value)
        if clean and clean not in seen:
            seen.add(clean)
            output.append(clean)
    return output


def keyword_hit_count(text: str, keywords: Iterable[str]) -> int:
    normalized = normalize_text(text)
    return sum(1 for keyword in keywords if normalize_text(keyword) and normalize_text(keyword) in normalized)


def age_days(published_at: Any, now: Optional[datetime] = None) -> float:
    current = now or utc_now()
    published = parse_datetime(published_at)
    return max(0.0, (current - published).total_seconds() / 86400.0)


def ensure_event_dir() -> None:
    EVENT_DIR.mkdir(parents=True, exist_ok=True)


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return deepcopy(default)
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return deepcopy(default)


def write_json(path: Path, payload: Any) -> None:
    ensure_event_dir()
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
    temporary_path.replace(path)


def stable_event_id(payload: Dict[str, Any]) -> str:
    base_text = "|".join([
        str(payload.get("source", "")),
        str(payload.get("published_at", "")),
        str(payload.get("title", "")),
        str(payload.get("url", "")),
    ])
    digest = hashlib.sha256(base_text.encode("utf-8")).hexdigest()[:20]
    return f"evt_{digest}"


def classify_event_type(text: str) -> Dict[str, Any]:
    scores = []
    for event_type, keywords in EVENT_TYPE_KEYWORDS.items():
        hits = keyword_hit_count(text, keywords)
        if hits > 0:
            scores.append((event_type, hits))
    if not scores:
        return {"event_type": "default", "event_type_name": EVENT_TYPE_CONFIG["default"]["name"], "matched_keyword_count": 0, "method": "default"}
    scores.sort(key=lambda item: item[1], reverse=True)
    best_type, best_hits = scores[0]
    return {"event_type": best_type, "event_type_name": EVENT_TYPE_CONFIG[best_type]["name"], "matched_keyword_count": best_hits, "method": "keyword_rules_v1"}


def estimate_direction(text: str) -> Dict[str, Any]:
    positive_hits = keyword_hit_count(text, POSITIVE_KEYWORDS)
    negative_hits = keyword_hit_count(text, NEGATIVE_KEYWORDS)
    raw_score = positive_hits - negative_hits
    if raw_score > 0:
        direction, label = "positive", "利好"
    elif raw_score < 0:
        direction, label = "negative", "利空"
    else:
        direction, label = "neutral", "中性"
    return {"direction": direction, "direction_label": label, "raw_direction_score": raw_score, "positive_hits": positive_hits, "negative_hits": negative_hits}


def estimate_intensity(text: str, event_type: str) -> Dict[str, Any]:
    config = EVENT_TYPE_CONFIG.get(event_type, EVENT_TYPE_CONFIG["default"])
    base_intensity = safe_float(config.get("default_intensity"), 4.0)
    strong_hits = keyword_hit_count(text, ["大幅", "显著", "创纪录", "重大", "超预期", "长期", "record", "significant", "major", "surge", "strong"])
    weak_hits = keyword_hit_count(text, ["小幅", "短期", "初步", "传闻", "minor", "slight", "preliminary", "rumor"])
    intensity = max(1.0, min(10.0, base_intensity + strong_hits * 1.0 - weak_hits * 0.8))
    return {"intensity": round(intensity, 4), "base_intensity": base_intensity, "strong_hits": strong_hits, "weak_hits": weak_hits}


def estimate_confidence(text: str, source: str, symbols: List[str]) -> Dict[str, Any]:
    source_text = normalize_text(source)
    confidence = 0.55
    if source_text in ["alpaca_news", "benzinga", "sec", "company_press_release"]:
        confidence += 0.20
    elif source_text in ["manual", "user_input"]:
        confidence += 0.05
    if symbols:
        confidence += 0.10
    if len(text) >= 80:
        confidence += 0.05
    if keyword_hit_count(text, ["传闻", "rumor", "speculation"]) > 0:
        confidence -= 0.20
    return {"confidence": round(max(0.10, min(1.00, confidence)), 4), "method": "source_symbol_length_rules_v1"}


def estimate_reflected_penalty(text: str, market_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    context = market_context or {}
    move_pct = abs(safe_float(context.get("change_pct"), 0.0))
    penalty = 0.0
    if move_pct >= 12:
        penalty = 0.55
    elif move_pct >= 8:
        penalty = 0.40
    elif move_pct >= 5:
        penalty = 0.25
    elif move_pct >= 3:
        penalty = 0.12
    if keyword_hit_count(text, ["已反映", "price in", "priced in"]) > 0:
        penalty = max(penalty, 0.45)
    return {"reflected_penalty": round(max(0.0, min(0.8, penalty)), 4), "market_move_pct": move_pct, "method": "price_move_rules_v1"}


def classify_theme_from_text(text: str, symbols: Optional[List[str]] = None) -> Dict[str, Any]:
    candidates = theme_universe.classify_event_text(text, max_results=8)
    clean_symbols = unique_list(symbols or [])
    if clean_symbols:
        symbol_matches = []
        for symbol in clean_symbols:
            for mapping in theme_universe.find_symbol_themes(symbol):
                symbol_matches.append({
                    "major_theme_id": mapping.get("major_theme_id"),
                    "major_theme_name": mapping.get("major_theme_name"),
                    "major_display_name": mapping.get("major_display_name"),
                    "subtheme_id": mapping.get("subtheme_id"),
                    "subtheme_name": mapping.get("subtheme_name"),
                    "matched_keyword_score": 99,
                    "estimated_direction": "symbol_match",
                    "affected_symbols": [symbol],
                    "classification_method": "symbol_theme_index",
                })
        if symbol_matches:
            return {"best_match": symbol_matches[0], "candidates": symbol_matches + candidates, "method": "symbol_first_then_keyword"}
    return {"best_match": candidates[0] if candidates else None, "candidates": candidates, "method": "keyword_only"}


def decay_multiplier(elapsed_days: float, half_life_days: float) -> float:
    half_life = max(0.1, safe_float(half_life_days, 3.0))
    elapsed = max(0.0, safe_float(elapsed_days, 0.0))
    return 0.5 ** (elapsed / half_life)


def event_status_by_age(elapsed_days: float, half_life_days: float, max_life_days: float) -> str:
    elapsed = max(0.0, elapsed_days)
    if elapsed > max(0.1, max_life_days):
        return STATUS_ARCHIVED
    if elapsed > half_life_days * 2:
        return STATUS_DECAYED
    return STATUS_ACTIVE


def calculate_current_score(initial_score: float, published_at: Any, half_life_days: float, max_life_days: float, now: Optional[datetime] = None) -> Dict[str, Any]:
    elapsed = age_days(published_at, now=now)
    status = event_status_by_age(elapsed, half_life_days, max_life_days)
    if status == STATUS_ARCHIVED:
        current_score, multiplier = 0.0, 0.0
    else:
        multiplier = decay_multiplier(elapsed, half_life_days)
        current_score = initial_score * multiplier
    return {"current_score": round(current_score, 4), "decay_multiplier": round(multiplier, 4), "age_days": round(elapsed, 4), "status": status}


def build_event_reason(event: Dict[str, Any]) -> str:
    return (
        f"{event.get('direction_label') or '中性'}事件；类型={event.get('event_type_name') or '一般资讯'}；"
        f"强度={round(safe_float(event.get('intensity')), 2)}；可信度={round(safe_float(event.get('confidence')), 2)}；"
        f"已反映折扣={round(safe_float(event.get('reflected_penalty')), 2)}；"
        f"半衰期={event.get('half_life_days')}天；当前分={round(safe_float(event.get('current_score')), 2)}；"
        f"状态={event.get('status')}。"
    )


def build_event_score(
    title: str,
    summary: str = "",
    source: str = "manual",
    published_at: Optional[str] = None,
    symbols: Optional[List[str]] = None,
    url: str = "",
    market_context: Optional[Dict[str, Any]] = None,
    raw: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    title_text = str(title or "").strip()
    summary_text = str(summary or "").strip()
    full_text = f"{title_text}\n{summary_text}".strip()
    if not full_text:
        return {"ok": False, "message": "事件标题和摘要为空，无法评分。"}

    clean_symbols = unique_list(symbols or [])
    published_text = published_at or utc_iso()
    event_type_info = classify_event_type(full_text)
    event_type = event_type_info["event_type"]
    life_config = deepcopy(EVENT_TYPE_CONFIG.get(event_type, EVENT_TYPE_CONFIG["default"]))
    direction_info = estimate_direction(full_text)
    intensity_info = estimate_intensity(full_text, event_type)
    confidence_info = estimate_confidence(full_text, source, clean_symbols)
    reflected_info = estimate_reflected_penalty(full_text, market_context)
    theme_info = classify_theme_from_text(full_text, clean_symbols)
    best_match = theme_info.get("best_match") or {}

    direction_multiplier = {"positive": 1.0, "negative": -1.0, "neutral": 0.0}.get(direction_info["direction"], 0.0)
    intensity = safe_float(intensity_info.get("intensity"), 4.0)
    confidence = safe_float(confidence_info.get("confidence"), 0.5)
    reflected_penalty = safe_float(reflected_info.get("reflected_penalty"), 0.0)
    initial_score = direction_multiplier * intensity * confidence * (1.0 - reflected_penalty)
    half_life_days = safe_float(life_config.get("half_life_days"), 3.0)
    max_life_days = safe_float(life_config.get("max_life_days"), 10.0)
    current = calculate_current_score(initial_score, published_text, half_life_days, max_life_days)

    event_payload = {
        "ok": True,
        "event_id": "",
        "module": "event_scoring_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "created_at": utc_iso(),
        "published_at": published_text,
        "source": source,
        "title": title_text,
        "summary": summary_text,
        "url": url,
        "symbols": clean_symbols,
        "event_type": event_type,
        "event_type_name": event_type_info.get("event_type_name"),
        "event_type_detail": event_type_info,
        "direction": direction_info.get("direction"),
        "direction_label": direction_info.get("direction_label"),
        "direction_detail": direction_info,
        "intensity": intensity,
        "intensity_detail": intensity_info,
        "confidence": confidence,
        "confidence_detail": confidence_info,
        "reflected_penalty": reflected_penalty,
        "reflected_detail": reflected_info,
        "initial_score": round(initial_score, 4),
        "current_score": current["current_score"],
        "decay_multiplier": current["decay_multiplier"],
        "age_days": current["age_days"],
        "half_life_days": half_life_days,
        "max_life_days": max_life_days,
        "status": current["status"],
        "major_theme_id": best_match.get("major_theme_id"),
        "major_theme_name": best_match.get("major_theme_name"),
        "major_display_name": best_match.get("major_display_name"),
        "subtheme_id": best_match.get("subtheme_id"),
        "subtheme_name": best_match.get("subtheme_name"),
        "affected_symbols": unique_list(clean_symbols or best_match.get("affected_symbols", [])),
        "affected_etfs": unique_list(best_match.get("affected_etfs", [])),
        "theme_classification": theme_info,
        "raw": raw or {},
    }
    event_payload["event_id"] = stable_event_id(event_payload)
    event_payload["reason"] = build_event_reason(event_payload)
    return event_payload


def load_events() -> List[Dict[str, Any]]:
    payload = read_json(EVENT_FILE, default={"events": []})
    events = payload.get("events", []) if isinstance(payload, dict) else []
    return events if isinstance(events, list) else []


def save_events(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    clean_events = [event for event in events if isinstance(event, dict) and event.get("event_id")]
    clean_events.sort(key=lambda item: str(item.get("published_at", "")), reverse=True)
    payload = {
        "ok": True,
        "module": "event_scoring_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "updated_at": utc_iso(),
        "event_count": len(clean_events),
        "events": clean_events,
    }
    write_json(EVENT_FILE, payload)
    return payload


def upsert_event(event: Dict[str, Any]) -> Dict[str, Any]:
    if not event.get("ok", False):
        return event
    events = load_events()
    event_id = event.get("event_id")
    replaced = False
    output = []
    for existing in events:
        if existing.get("event_id") == event_id:
            output.append(event)
            replaced = True
        else:
            output.append(existing)
    if not replaced:
        output.append(event)
    save_events(output)
    return {"ok": True, "message": "事件已保存" if not replaced else "事件已更新", "event": event, "replaced": replaced}


def add_manual_event(
    title: str,
    summary: str = "",
    symbols: Optional[List[str]] = None,
    source: str = "manual",
    published_at: Optional[str] = None,
    url: str = "",
    market_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    event = build_event_score(
        title=title,
        summary=summary,
        source=source,
        published_at=published_at,
        symbols=symbols,
        url=url,
        market_context=market_context,
    )
    return upsert_event(event)


def refresh_event_scores(events: Optional[List[Dict[str, Any]]] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    source_events = events if events is not None else load_events()
    refreshed = []
    for event in source_events:
        if not isinstance(event, dict):
            continue
        current = calculate_current_score(
            initial_score=safe_float(event.get("initial_score")),
            published_at=event.get("published_at"),
            half_life_days=safe_float(event.get("half_life_days"), 3.0),
            max_life_days=safe_float(event.get("max_life_days"), 10.0),
            now=now,
        )
        updated = dict(event)
        updated.update(current)
        refreshed.append(updated)
    return refreshed


def active_score_statuses(include_decayed: bool = True) -> List[str]:
    return [STATUS_ACTIVE, STATUS_DECAYED] if include_decayed else [STATUS_ACTIVE]


def get_active_events(include_decayed: bool = True, limit: int = 500) -> List[Dict[str, Any]]:
    valid_statuses = set(active_score_statuses(include_decayed))
    rows = [
        item
        for item in refresh_event_scores()
        if item.get("status") in valid_statuses and abs(safe_float(item.get("current_score"))) > 0.05
    ]
    rows.sort(key=lambda item: abs(safe_float(item.get("current_score"))), reverse=True)
    return rows[: max(1, limit)]


def aggregate_theme_event_scores(
    events: Optional[List[Dict[str, Any]]] = None,
    include_decayed: bool = True,
) -> List[Dict[str, Any]]:
    source_events = events if events is not None else get_active_events(include_decayed)
    bucket: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for event in source_events:
        major_theme_id = event.get("major_theme_id")
        subtheme_id = event.get("subtheme_id")
        if not major_theme_id or not subtheme_id:
            continue

        key = (major_theme_id, subtheme_id)
        if key not in bucket:
            bucket[key] = {
                "major_theme_id": major_theme_id,
                "major_theme_name": event.get("major_theme_name"),
                "major_display_name": event.get("major_display_name"),
                "subtheme_id": subtheme_id,
                "subtheme_name": event.get("subtheme_name"),
                "event_score": 0.0,
                "positive_event_score": 0.0,
                "negative_event_score": 0.0,
                "event_count": 0,
                "active_event_count": 0,
                "decayed_event_count": 0,
                "top_events": [],
            }

        current_score = safe_float(event.get("current_score"))
        bucket[key]["event_score"] += current_score
        bucket[key]["event_count"] += 1
        if event.get("status") == STATUS_ACTIVE:
            bucket[key]["active_event_count"] += 1
        elif event.get("status") == STATUS_DECAYED:
            bucket[key]["decayed_event_count"] += 1
        if current_score >= 0:
            bucket[key]["positive_event_score"] += current_score
        else:
            bucket[key]["negative_event_score"] += current_score
        bucket[key]["top_events"].append({
            "event_id": event.get("event_id"),
            "title": event.get("title"),
            "source": event.get("source"),
            "published_at": event.get("published_at"),
            "direction_label": event.get("direction_label"),
            "event_type_name": event.get("event_type_name"),
            "current_score": round(current_score, 4),
            "status": event.get("status"),
            "reason": event.get("reason"),
        })

    rows = []
    for item in bucket.values():
        item["event_score"] = round(item["event_score"], 4)
        item["positive_event_score"] = round(item["positive_event_score"], 4)
        item["negative_event_score"] = round(item["negative_event_score"], 4)
        item["top_events"] = sorted(item["top_events"], key=lambda event: abs(safe_float(event.get("current_score"))), reverse=True)[:5]
        rows.append(item)

    rows.sort(key=lambda item: abs(safe_float(item.get("event_score"))), reverse=True)
    return rows


def build_event_score_snapshot(include_decayed: bool = True, persist: bool = False) -> Dict[str, Any]:
    refreshed = refresh_event_scores()
    active_events = [item for item in refreshed if item.get("status") == STATUS_ACTIVE]
    decayed_events = [item for item in refreshed if item.get("status") == STATUS_DECAYED]
    archived_events = [item for item in refreshed if item.get("status") == STATUS_ARCHIVED]
    score_events = [item for item in refreshed if item.get("status") in active_score_statuses(include_decayed)]
    event_scores = aggregate_theme_event_scores(events=score_events, include_decayed=include_decayed)

    snapshot = {
        "ok": True,
        "module": "event_scoring_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_iso(),
        "summary": {
            "total_event_count": len(refreshed),
            "active_event_count": len(active_events),
            "decayed_event_count": len(decayed_events),
            "archived_event_count": len(archived_events),
            "theme_event_score_count": len(event_scores),
            "include_decayed": include_decayed,
        },
        "event_scores": event_scores,
        "active_events": sorted(active_events, key=lambda item: abs(safe_float(item.get("current_score"))), reverse=True)[:50],
        "decayed_events": sorted(decayed_events, key=lambda item: abs(safe_float(item.get("current_score"))), reverse=True)[:50],
        "methodology": {
            "formula": "当前事件分 = 初始事件分 × 0.5^(经过天数 / 半衰期天数)",
            "initial_score": "初始事件分 = 方向 × 强度 × 可信度 × (1 - 已反映折扣)",
            "lifecycle": "active 参与主要评分；decayed 可弱参与或解释；archived 只保留复盘，不进入评分。",
        },
    }

    if persist:
        write_json(LATEST_SNAPSHOT_FILE, snapshot)
        save_events(refreshed)

    return snapshot


def get_latest_event_score_snapshot() -> Dict[str, Any]:
    return read_json(
        LATEST_SNAPSHOT_FILE,
        default={"ok": False, "message": "event score snapshot not generated yet", "summary": {}, "event_scores": []},
    )


def get_active_theme_event_scores(include_decayed: bool = True) -> List[Dict[str, Any]]:
    return aggregate_theme_event_scores(
        events=get_active_events(include_decayed=include_decayed),
        include_decayed=include_decayed,
    )


def demo_events() -> List[Dict[str, Any]]:
    examples = [
        {
            "title": "微软上调 AI 数据中心资本开支，供应链订单继续增加",
            "summary": "市场认为数据中心供电、液冷和 AI 服务器需求将继续强劲。",
            "symbols": ["MSFT", "VRT", "NVDA"],
            "source": "manual",
        },
        {
            "title": "铜矿供应扰动加剧，铜价上涨并带动矿业股走强",
            "summary": "供应扰动和电网需求提升使铜供需缺口受到关注。",
            "symbols": ["FCX", "SCCO"],
            "source": "manual",
        },
        {
            "title": "SpaceX 星链发射需求超预期，商业航天情绪升温",
            "summary": "卫星互联网和发射服务需求改善，商业航天主题受到关注。",
            "symbols": ["SPCX", "RKLB", "ASTS"],
            "source": "manual",
        },
        {
            "title": "某生物科技公司临床数据不及预期，创新药板块短线承压",
            "summary": "市场担忧同类管线估值回调。",
            "symbols": ["XBI"],
            "source": "manual",
        },
    ]
    return [build_event_score(**item) for item in examples]


def main() -> None:
    events = demo_events()
    print("单条事件评分示例：")
    for event in events:
        print(
            event.get("direction_label"),
            event.get("event_type_name"),
            event.get("major_display_name"),
            event.get("subtheme_name"),
            event.get("current_score"),
            event.get("reason"),
        )

    print()
    print("聚合后的主题事件分：")
    rows = aggregate_theme_event_scores(events=events)
    print(json.dumps(rows, ensure_ascii=False, indent=2))



# ============================================================
# Alpaca News 自动事件评分层
#
# 目的：
# - 直接读取 alpaca_news_ingestor.py 的新闻。
# - 将新闻自动转成可衰减、可聚合、可解释的事件分。
# - 给主题热力图提供事件驱动分。
# - 失败时降级，不影响 main.py 启动。
# ============================================================

import time as _event_time


ALPACA_EVENT_STATUS_FILE = (
    EVENT_DIR
    /
    "alpaca_event_status.json"
)

NEWS_REFRESH_MIN_INTERVAL_SECONDS = 15 * 60

DEFAULT_NEWS_LOOKBACK_DAYS = 7

DEFAULT_MAX_NEWS_ITEMS = 120

DEFAULT_NEWS_SYMBOL_LIMIT = 80


try:
    import alpaca_news_ingestor as _alpaca_news_ingestor

    ALPACA_NEWS_INGESTOR_AVAILABLE = True

    ALPACA_NEWS_INGESTOR_IMPORT_ERROR = ""

except Exception as _alpaca_import_exc:
    _alpaca_news_ingestor = None

    ALPACA_NEWS_INGESTOR_AVAILABLE = False

    ALPACA_NEWS_INGESTOR_IMPORT_ERROR = repr(
        _alpaca_import_exc
    )


_EVENT_SNAPSHOT_BEFORE_ALPACA_LAYER = build_event_score_snapshot

_GET_ACTIVE_THEME_EVENT_SCORES_BEFORE_ALPACA_LAYER = get_active_theme_event_scores


def read_alpaca_event_status() -> Dict[str, Any]:
    return read_json(
        ALPACA_EVENT_STATUS_FILE,
        default={
            "ok":
                False,

            "last_refresh_at":
                "--",

            "last_refresh_epoch":
                0.0,

            "last_message":
                "尚未刷新 Alpaca News 事件分",

            "last_error":
                "",

            "last_news_count":
                0,

            "last_scored_event_count":
                0,
        },
    )


def write_alpaca_event_status(
    payload: Dict[str, Any]
) -> None:
    write_json(
        ALPACA_EVENT_STATUS_FILE,
        payload,
    )


def seconds_since_last_news_refresh() -> float:
    status = read_alpaca_event_status()

    last_epoch = safe_float(
        status.get(
            "last_refresh_epoch"
        ),
        0.0,
    )

    if last_epoch <= 0:
        return 10 ** 9

    return max(
        0.0,
        _event_time.time()
        -
        last_epoch,
    )


def should_refresh_alpaca_news(
    force: bool = False,
    min_interval_seconds: int = NEWS_REFRESH_MIN_INTERVAL_SECONDS,
) -> bool:
    if force:
        return True

    elapsed = seconds_since_last_news_refresh()

    return elapsed >= max(
        60,
        int(
            min_interval_seconds
            or
            NEWS_REFRESH_MIN_INTERVAL_SECONDS
        ),
    )


def get_default_news_symbols(
    max_symbols: int = DEFAULT_NEWS_SYMBOL_LIMIT,
) -> List[str]:
    """
    默认新闻读取股票池。

    第一版不直接依赖 market_data / universe_manager，避免循环依赖。
    优先使用 theme_universe 的全量股票映射，再用重点主线股票置顶。
    """

    priority_symbols = [
        "SPCX",
        "RKLB",
        "ASTS",
        "LUNR",
        "NVDA",
        "AMD",
        "AVGO",
        "MSFT",
        "GOOGL",
        "AMZN",
        "META",
        "AAPL",
        "TSLA",
        "VRT",
        "SMCI",
        "MU",
        "TSM",
        "ASML",
        "FCX",
        "SCCO",
        "NEM",
        "GOLD",
        "XOM",
        "CVX",
        "LLY",
        "NVO",
        "XBI",
        "IBB",
    ]

    universe_symbols: List[str] = []

    try:
        raw_symbols = (
            theme_universe
            .get_all_symbols()
        )

        universe_symbols = unique_list(
            raw_symbols
        )

    except Exception:
        universe_symbols = []

    merged = unique_list(
        priority_symbols
        +
        universe_symbols
    )

    return merged[
        :
        max(
            1,
            int(
                max_symbols
                or
                DEFAULT_NEWS_SYMBOL_LIMIT
            ),
        )
    ]


def normalize_news_event_input(
    item: Dict[str, Any]
) -> Dict[str, Any]:
    """
    将 alpaca_news_ingestor 的 news item 转成 build_event_score 可识别格式。
    """

    headline = str(
        item.get(
            "headline"
        )
        or
        item.get(
            "title"
        )
        or
        ""
    ).strip()

    summary = str(
        item.get(
            "summary"
        )
        or
        item.get(
            "content"
        )
        or
        ""
    ).strip()

    if not summary:
        summary = headline

    source = str(
        item.get(
            "source"
        )
        or
        "Alpaca News"
    ).strip()

    published_at = str(
        item.get(
            "published_at"
        )
        or
        item.get(
            "created_at"
        )
        or
        utc_iso()
    ).strip()

    return {
        "title":
            headline,

        "summary":
            summary,

        "source":
            source,

        "published_at":
            published_at,

        "symbols":
            unique_list(
                item.get(
                    "symbols",
                    [],
                )
            ),

        "url":
            item.get(
                "url",
                "",
            ),

        "raw":
            item,
    }


def score_news_items(
    news_items: List[Dict[str, Any]],
    persist_events: bool = True,
    max_items: int = DEFAULT_MAX_NEWS_ITEMS,
) -> Dict[str, Any]:
    """
    批量将新闻转成事件分。
    """

    scored_events: List[Dict[str, Any]] = []
    failed_items: List[Dict[str, Any]] = []

    clean_max_items = max(
        1,
        int(
            max_items
            or
            DEFAULT_MAX_NEWS_ITEMS
        ),
    )

    for item in news_items[
        :
        clean_max_items
    ]:
        if not isinstance(
            item,
            dict,
        ):
            continue

        normalized = normalize_news_event_input(
            item
        )

        if (
            not normalized.get(
                "title"
            )
            and
            not normalized.get(
                "summary"
            )
        ):
            continue

        try:
            event = build_event_score(
                title=
                    normalized.get(
                        "title",
                        "",
                    ),

                summary=
                    normalized.get(
                        "summary",
                        "",
                    ),

                source=
                    normalized.get(
                        "source",
                        "Alpaca News",
                    ),

                published_at=
                    normalized.get(
                        "published_at",
                        utc_iso(),
                    ),

                symbols=
                    normalized.get(
                        "symbols",
                        [],
                    ),

                url=
                    normalized.get(
                        "url",
                        "",
                    ),

                market_context=
                    None,

                raw=
                    normalized.get(
                        "raw",
                        {},
                    ),
            )

            if not event.get(
                "ok"
            ):
                failed_items.append(
                    {
                        "title":
                            normalized.get(
                                "title",
                                "",
                            ),

                        "message":
                            event.get(
                                "message",
                                "评分失败",
                            ),
                    }
                )

                continue

            if persist_events:
                save_result = upsert_event(
                    event
                )

                saved_event = (
                    save_result.get(
                        "event"
                    )
                    if isinstance(
                        save_result,
                        dict,
                    )
                    else event
                )

                scored_events.append(
                    saved_event
                    or
                    event
                )

            else:
                scored_events.append(
                    event
                )

        except Exception as exc:
            failed_items.append(
                {
                    "title":
                        normalized.get(
                            "title",
                            "",
                        ),

                    "message":
                        repr(
                            exc
                        ),
                }
            )

    return {
        "ok":
            True,

        "scored_event_count":
            len(
                scored_events
            ),

        "failed_count":
            len(
                failed_items
            ),

        "scored_events":
            scored_events,

        "failed_items":
            failed_items[
                :
                20
            ],
    }


def refresh_events_from_alpaca_news(
    symbols: Optional[Iterable[Any]] = None,
    lookback_days: int = DEFAULT_NEWS_LOOKBACK_DAYS,
    limit_per_request: int = 50,
    max_pages_per_request: int = 1,
    max_news_items: int = DEFAULT_MAX_NEWS_ITEMS,
    persist_news_snapshot: bool = True,
    persist_events: bool = True,
    force: bool = False,
) -> Dict[str, Any]:
    """
    直接读取 Alpaca News 并生成事件分。

    注意：
    - 不在 import 时执行。
    - 有刷新间隔保护。
    - 失败时返回 ok=False，但不抛出异常。
    """

    generated_at = utc_iso()

    if not ALPACA_NEWS_INGESTOR_AVAILABLE:
        result = {
            "ok":
                False,

            "message":
                "alpaca_news_ingestor 不可用，无法自动读取 Alpaca News",

            "detail":
                ALPACA_NEWS_INGESTOR_IMPORT_ERROR,

            "generated_at":
                generated_at,

            "news_count":
                0,

            "scored_event_count":
                0,
        }

        write_alpaca_event_status(
            {
                **result,
                "last_refresh_at":
                    generated_at,

                "last_refresh_epoch":
                    _event_time.time(),

                "last_message":
                    result.get(
                        "message"
                    ),

                "last_error":
                    result.get(
                        "detail",
                        "",
                    ),

                "last_news_count":
                    0,

                "last_scored_event_count":
                    0,
            }
        )

        return result

    if not should_refresh_alpaca_news(
        force=
            force,
    ):
        status = read_alpaca_event_status()

        return {
            "ok":
                True,

            "skipped":
                True,

            "message":
                "Alpaca News 事件分刷新间隔未到，已使用缓存事件",

            "last_status":
                status,

            "seconds_since_last_refresh":
                round(
                    seconds_since_last_news_refresh(),
                    2,
                ),
        }

    clean_symbols = unique_list(
        symbols
        or
        get_default_news_symbols()
    )

    try:
        news_snapshot = (
            _alpaca_news_ingestor
            .fetch_alpaca_news(
                symbols=
                    clean_symbols,

                lookback_days=
                    lookback_days,

                limit_per_request=
                    limit_per_request,

                max_pages_per_request=
                    max_pages_per_request,

                persist=
                    persist_news_snapshot,
            )
        )

        news_rows = (
            news_snapshot.get(
                "news",
                []
            )
            if isinstance(
                news_snapshot,
                dict,
            )
            else []
        )

        score_result = score_news_items(
            news_items=
                news_rows,

            persist_events=
                persist_events,

            max_items=
                max_news_items,
        )

        result = {
            "ok":
                news_snapshot.get(
                    "ok",
                    False,
                )
                and
                score_result.get(
                    "ok",
                    False,
                ),

            "skipped":
                False,

            "message":
                "Alpaca News 已读取并转换为事件分",

            "generated_at":
                generated_at,

            "symbol_count":
                len(
                    clean_symbols
                ),

            "news_count":
                len(
                    news_rows
                ),

            "scored_event_count":
                score_result.get(
                    "scored_event_count",
                    0,
                ),

            "failed_count":
                score_result.get(
                    "failed_count",
                    0,
                ),

            "news_summary":
                news_snapshot.get(
                    "summary",
                    {},
                ),

            "failed_items":
                score_result.get(
                    "failed_items",
                    [],
                ),
        }

        write_alpaca_event_status(
            {
                **result,
                "last_refresh_at":
                    generated_at,

                "last_refresh_epoch":
                    _event_time.time(),

                "last_message":
                    result.get(
                        "message"
                    ),

                "last_error":
                    "",

                "last_news_count":
                    len(
                        news_rows
                    ),

                "last_scored_event_count":
                    score_result.get(
                        "scored_event_count",
                        0,
                    ),
            }
        )

        return result

    except Exception as exc:
        result = {
            "ok":
                False,

            "skipped":
                False,

            "message":
                "Alpaca News 事件分刷新异常",

            "detail":
                repr(
                    exc
                ),

            "generated_at":
                generated_at,

            "news_count":
                0,

            "scored_event_count":
                0,
        }

        write_alpaca_event_status(
            {
                **result,
                "last_refresh_at":
                    generated_at,

                "last_refresh_epoch":
                    _event_time.time(),

                "last_message":
                    result.get(
                        "message"
                    ),

                "last_error":
                    result.get(
                        "detail",
                        "",
                    ),

                "last_news_count":
                    0,

                "last_scored_event_count":
                    0,
            }
        )

        return result


def get_event_engine_status() -> Dict[str, Any]:
    """
    事件评分引擎状态。
    """

    alpaca_status = read_alpaca_event_status()

    return {
        "ok":
            True,

        "module":
            "event_scoring_engine",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "alpaca_news_ingestor_available":
            ALPACA_NEWS_INGESTOR_AVAILABLE,

        "alpaca_news_ingestor_import_error":
            ALPACA_NEWS_INGESTOR_IMPORT_ERROR,

        "news_refresh_min_interval_seconds":
            NEWS_REFRESH_MIN_INTERVAL_SECONDS,

        "default_news_lookback_days":
            DEFAULT_NEWS_LOOKBACK_DAYS,

        "default_news_symbol_limit":
            DEFAULT_NEWS_SYMBOL_LIMIT,

        "alpaca_event_status":
            alpaca_status,

        "stored_event_count":
            len(
                load_events()
            ),
    }


def get_active_theme_event_scores(
    max_age_hours: int = 168,
    include_decayed: bool = True,
    refresh_news: bool = False,
) -> List[Dict[str, Any]]:
    """
    main.py / theme_strength_engine 稳定调用入口。

    默认 refresh_news=False，避免主题热力图高频轮询时频繁请求 Alpaca News。
    """

    if refresh_news:
        refresh_events_from_alpaca_news(
            force=
                False,
        )

    events = filter_events_by_max_age_hours(
        max_age_hours=
            max_age_hours,

        include_decayed=
            include_decayed,
    )

    return aggregate_theme_event_scores(
        events=
            events,

        include_decayed=
            include_decayed,
    )


def build_event_score_snapshot(
    max_age_hours: int = 168,
    include_decayed: bool = True,
    persist: bool = False,
    refresh_news: bool = True,
    force_news_refresh: bool = False,
) -> Dict[str, Any]:
    """
    构建事件评分快照。

    默认 refresh_news=True：
    - /api/events/scores 会直接读取 Alpaca News。
    - 内置 15 分钟刷新保护。
    - 失败不影响主站，只在 snapshot 中返回 news_refresh 状态。
    """

    news_refresh_result = {
        "ok":
            True,

        "skipped":
            True,

        "message":
            "未请求刷新 Alpaca News",
    }

    if refresh_news:
        news_refresh_result = refresh_events_from_alpaca_news(
            force=
                force_news_refresh,
        )

    refreshed = refresh_event_scores()

    active_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_ACTIVE
    ]

    decayed_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_DECAYED
    ]

    archived_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_ARCHIVED
    ]

    scoring_events = filter_events_by_max_age_hours(
        events=
            refreshed,

        max_age_hours=
            max_age_hours,

        include_decayed=
            include_decayed,
    )

    event_scores = aggregate_theme_event_scores(
        events=
            scoring_events,

        include_decayed=
            include_decayed,
    )

    snapshot = {
        "ok":
            True,

        "module":
            "event_scoring_engine",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "generated_at":
            utc_iso(),

        "news_refresh":
            news_refresh_result,

        "status":
            get_event_engine_status(),

        "summary": {
            "total_event_count":
                len(
                    refreshed
                ),

            "active_event_count":
                len(
                    active_events
                ),

            "decayed_event_count":
                len(
                    decayed_events
                ),

            "archived_event_count":
                len(
                    archived_events
                ),

            "scoring_event_count":
                len(
                    scoring_events
                ),

            "theme_event_score_count":
                len(
                    event_scores
                ),

            "max_age_hours":
                max_age_hours,

            "include_decayed":
                include_decayed,

            "refresh_news":
                refresh_news,
        },

        "event_scores":
            event_scores,

        "active_events":
            sorted(
                active_events,
                key=lambda item: abs(
                    safe_float(
                        item.get(
                            "current_score"
                        ),
                        0.0,
                    )
                ),
                reverse=
                    True,
            )[:50],

        "decayed_events":
            sorted(
                decayed_events,
                key=lambda item: abs(
                    safe_float(
                        item.get(
                            "current_score"
                        ),
                        0.0,
                    )
                ),
                reverse=
                    True,
            )[:50],

        "archived_events":
            sorted(
                archived_events,
                key=lambda item: str(
                    item.get(
                        "published_at",
                        "",
                    )
                ),
                reverse=
                    True,
            )[:50],

        "methodology": {
            "formula":
                "当前事件分 = 初始事件分 × 0.5^(经过天数 / 半衰期天数)",

            "initial_score":
                "初始事件分 = 方向 × 强度 × 可信度 × (1 - 已反映折扣)",

            "news_pipeline":
                "Alpaca News → 标准化新闻 → 事件类型 / 方向 / 强度 / 主题映射 → 半衰期衰减 → 主题事件分",

            "lifecycle":
                "active 参与主要评分；decayed 可弱参与或解释；archived 只保留复盘，不进入评分。",

            "max_age_rule":
                "超过 max_age_hours 的事件不进入当前主题热力图评分。",
        },
    }

    if persist:
        write_json(
            LATEST_SNAPSHOT_FILE,
            snapshot,
        )

        save_events(
            refreshed
        )

    return snapshot


def main() -> None:
    """
    独立运行测试：
    1. 尝试读取 Alpaca News。
    2. 转成事件分。
    3. 输出主题事件分摘要。
    """

    print("事件评分引擎版本：", MODULE_VERSION)
    print("Alpaca News ingestor:", "可用" if ALPACA_NEWS_INGESTOR_AVAILABLE else "不可用")

    if ALPACA_NEWS_INGESTOR_IMPORT_ERROR:
        print("Alpaca News ingestor import error:", ALPACA_NEWS_INGESTOR_IMPORT_ERROR)

    print()

    refresh_result = refresh_events_from_alpaca_news(
        force=
            True,
    )

    print("Alpaca News 刷新结果：")
    print(
        json.dumps(
            refresh_result,
            ensure_ascii=
                False,
            indent=
                2,
        )
    )

    print()

    snapshot = build_event_score_snapshot(
        max_age_hours=
            168,

        include_decayed=
            True,

        persist=
            False,

        refresh_news=
            False,
    )

    print("事件评分摘要：")
    print(
        json.dumps(
            snapshot.get(
                "summary",
                {},
            ),
            ensure_ascii=
                False,
            indent=
                2,
        )
    )

    print()

    print("Top 主题事件分：")
    print(
        json.dumps(
            snapshot.get(
                "event_scores",
                [],
            )[:10],
            ensure_ascii=
                False,
            indent=
                2,
        )
    )



# ============================================================
# main.py 兼容接口
#
# 目的：
# - 给 main.py 提供稳定函数名与稳定参数。
# - 避免事件引擎内部函数签名调整时导致 Railway 启动失败。
# - 不改变上方原有评分逻辑，只增加兼容入口。
# ============================================================

_LEGACY_ADD_MANUAL_EVENT = add_manual_event
_LEGACY_BUILD_EVENT_SCORE_SNAPSHOT = build_event_score_snapshot
_LEGACY_GET_ACTIVE_THEME_EVENT_SCORES = get_active_theme_event_scores


def filter_events_by_max_age_hours(
    events: Optional[List[Dict[str, Any]]] = None,
    max_age_hours: int = 168,
    include_decayed: bool = True,
) -> List[Dict[str, Any]]:
    """
    按最大有效小时数过滤事件。

    max_age_hours 默认 168 小时，即 7 天。
    这保证旧资讯不会长期污染主题热力图。
    """

    clean_max_age_hours = max(
        1,
        int(
            safe_float(
                max_age_hours,
                168,
            )
        ),
    )

    max_days = clean_max_age_hours / 24.0

    refreshed = (
        refresh_event_scores(
            events
        )
        if events is not None
        else get_active_events(
            include_decayed=
                include_decayed,
            limit=
                1000,
        )
    )

    valid_statuses = set(
        active_score_statuses(
            include_decayed
        )
    )

    filtered = []

    for event in refreshed:
        if not isinstance(
            event,
            dict,
        ):
            continue

        if event.get(
            "status"
        ) not in valid_statuses:
            continue

        if safe_float(
            event.get(
                "age_days"
            ),
            0.0,
        ) > max_days:
            continue

        if abs(
            safe_float(
                event.get(
                    "current_score"
                ),
                0.0,
            )
        ) <= 0.05:
            continue

        filtered.append(
            event
        )

    filtered.sort(
        key=lambda item: abs(
            safe_float(
                item.get(
                    "current_score"
                ),
                0.0,
            )
        ),
        reverse=
            True,
    )

    return filtered


def get_active_theme_event_scores(
    max_age_hours: int = 168,
    include_decayed: bool = True,
) -> List[Dict[str, Any]]:
    """
    main.py 稳定调用入口。

    返回可直接传给 theme_strength_engine.build_theme_strength_snapshot()
    的 event_scores 列表。
    """

    events = filter_events_by_max_age_hours(
        max_age_hours=
            max_age_hours,
        include_decayed=
            include_decayed,
    )

    return aggregate_theme_event_scores(
        events=
            events,
        include_decayed=
            include_decayed,
    )


def build_event_score_snapshot(
    max_age_hours: int = 168,
    include_decayed: bool = True,
    persist: bool = False,
) -> Dict[str, Any]:
    """
    main.py 稳定调用入口。

    输出：
    - active_events
    - decayed_events
    - archived_events
    - event_scores
    - summary
    """

    refreshed = refresh_event_scores()

    active_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_ACTIVE
    ]

    decayed_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_DECAYED
    ]

    archived_events = [
        item
        for item in refreshed
        if item.get(
            "status"
        ) == STATUS_ARCHIVED
    ]

    scoring_events = filter_events_by_max_age_hours(
        events=
            refreshed,
        max_age_hours=
            max_age_hours,
        include_decayed=
            include_decayed,
    )

    event_scores = aggregate_theme_event_scores(
        events=
            scoring_events,
        include_decayed=
            include_decayed,
    )

    snapshot = {
        "ok":
            True,

        "module":
            "event_scoring_engine",

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "generated_at":
            utc_iso(),

        "summary": {
            "total_event_count":
                len(
                    refreshed
                ),

            "active_event_count":
                len(
                    active_events
                ),

            "decayed_event_count":
                len(
                    decayed_events
                ),

            "archived_event_count":
                len(
                    archived_events
                ),

            "scoring_event_count":
                len(
                    scoring_events
                ),

            "theme_event_score_count":
                len(
                    event_scores
                ),

            "max_age_hours":
                max_age_hours,

            "include_decayed":
                include_decayed,
        },

        "event_scores":
            event_scores,

        "active_events":
            sorted(
                active_events,
                key=lambda item: abs(
                    safe_float(
                        item.get(
                            "current_score"
                        ),
                        0.0,
                    )
                ),
                reverse=
                    True,
            )[:50],

        "decayed_events":
            sorted(
                decayed_events,
                key=lambda item: abs(
                    safe_float(
                        item.get(
                            "current_score"
                        ),
                        0.0,
                    )
                ),
                reverse=
                    True,
            )[:50],

        "archived_events":
            sorted(
                archived_events,
                key=lambda item: str(
                    item.get(
                        "published_at",
                        "",
                    )
                ),
                reverse=
                    True,
            )[:50],

        "methodology": {
            "formula":
                "当前事件分 = 初始事件分 × 0.5^(经过天数 / 半衰期天数)",

            "initial_score":
                "初始事件分 = 方向 × 强度 × 可信度 × (1 - 已反映折扣)",

            "lifecycle":
                "active 参与主要评分；decayed 可弱参与或解释；archived 只保留复盘，不进入评分。",

            "max_age_rule":
                "超过 max_age_hours 的事件不进入当前主题热力图评分。",
        },
    }

    if persist:
        write_json(
            LATEST_SNAPSHOT_FILE,
            snapshot,
        )

        save_events(
            refreshed
        )

    return snapshot


def score_manual_event(
    event: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    **kwargs: Any,
) -> Dict[str, Any]:
    """
    main.py 稳定调用入口。

    支持：
    score_manual_event(event={...}, persist=True)

    也支持：
    score_manual_event(title="...", summary="...", symbols=[...])
    """

    payload = dict(
        event
        or
        {}
    )

    payload.update(
        kwargs
    )

    title = (
        payload.get(
            "title"
        )
        or
        payload.get(
            "headline"
        )
        or
        ""
    )

    summary = (
        payload.get(
            "summary"
        )
        or
        payload.get(
            "content"
        )
        or
        payload.get(
            "body"
        )
        or
        ""
    )

    source = (
        payload.get(
            "source"
        )
        or
        "manual"
    )

    symbols = (
        payload.get(
            "symbols"
        )
        or
        []
    )

    published_at = (
        payload.get(
            "published_at"
        )
        or
        payload.get(
            "created_at"
        )
        or
        utc_iso()
    )

    url = (
        payload.get(
            "url"
        )
        or
        ""
    )

    market_context = (
        payload.get(
            "market_context"
        )
        or
        {}
    )

    scored_event = build_event_score(
        title=
            title,
        summary=
            summary,
        source=
            source,
        published_at=
            published_at,
        symbols=
            symbols,
        url=
            url,
        market_context=
            market_context,
        raw=
            payload,
    )

    if not scored_event.get(
        "ok"
    ):
        return scored_event

    if persist:
        return upsert_event(
            scored_event
        )

    return {
        "ok":
            True,

        "message":
            "手动事件评分完成，未写入磁盘",

        "event":
            scored_event,
    }


def add_manual_event_from_payload(
    payload: Dict[str, Any],
    persist: bool = True,
) -> Dict[str, Any]:
    """
    给未来 API 预留的清晰入口。
    """

    return score_manual_event(
        event=
            payload,
        persist=
            persist,
    )

# ============================================================
# 最终独立运行入口
#
# 放在文件最末尾，确保上方所有兼容函数与 Alpaca News 自动评分函数
# 都已经定义完成后再执行。
# ============================================================

def main() -> None:
    print("事件评分引擎版本：", MODULE_VERSION)
    print(
        "Alpaca News ingestor:",
        "可用" if ALPACA_NEWS_INGESTOR_AVAILABLE else "不可用"
    )

    if ALPACA_NEWS_INGESTOR_IMPORT_ERROR:
        print(
            "Alpaca News ingestor import error:",
            ALPACA_NEWS_INGESTOR_IMPORT_ERROR
        )

    print()

    refresh_result = refresh_events_from_alpaca_news(
        force=True
    )

    print("Alpaca News 刷新结果：")
    print(
        json.dumps(
            refresh_result,
            ensure_ascii=False,
            indent=2,
        )
    )

    print()

    # 不再传 refresh_news 参数，避免旧兼容层签名冲突。
    snapshot = build_event_score_snapshot(
        max_age_hours=168,
        include_decayed=True,
        persist=False,
    )

    print("事件评分摘要：")
    print(
        json.dumps(
            snapshot.get("summary", {}),
            ensure_ascii=False,
            indent=2,
        )
    )

    print()

    print("Top 主题事件分：")
    print(
        json.dumps(
            snapshot.get("event_scores", [])[:10],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

# ============================================================
# 最终导出覆盖层
#
# 目的：
# - 确保 FastAPI /api/events/scores 调用到支持 Alpaca News 自动刷新的最终版本。
# - 防止上方旧兼容函数覆盖新版 build_event_score_snapshot。
# - 不影响 main.py 启动；失败时降级返回空事件分。
# ============================================================

def get_active_theme_event_scores(
    max_age_hours: int = 168,
    include_decayed: bool = True,
    refresh_news: bool = False,
) -> List[Dict[str, Any]]:
    """
    给 /api/themes/strength 使用的稳定入口。

    默认不主动刷新新闻，避免主题热力图高频轮询时反复请求 Alpaca。
    """

    if refresh_news:
        try:
            refresh_events_from_alpaca_news(
                force=False,
            )
        except Exception:
            pass

    events = filter_events_by_max_age_hours(
        max_age_hours=max_age_hours,
        include_decayed=include_decayed,
    )

    return aggregate_theme_event_scores(
        events=events,
        include_decayed=include_decayed,
    )


def build_event_score_snapshot(
    max_age_hours: int = 168,
    include_decayed: bool = True,
    persist: bool = False,
    refresh_news: bool = True,
    force_news_refresh: bool = False,
) -> Dict[str, Any]:
    """
    给 /api/events/scores 使用的最终稳定入口。

    默认 refresh_news=True：
    - 首次打开 /api/events/scores 会触发 Alpaca News 读取；
    - 有 15 分钟刷新间隔保护；
    - 失败不会影响主站启动，只在 news_refresh 中返回错误。
    """

    news_refresh_result = {
        "ok": True,
        "skipped": True,
        "message": "未请求刷新 Alpaca News",
    }

    if refresh_news:
        try:
            news_refresh_result = refresh_events_from_alpaca_news(
                force=force_news_refresh,
            )
        except Exception as exc:
            news_refresh_result = {
                "ok": False,
                "skipped": False,
                "message": "Alpaca News 刷新失败，已降级使用本地事件缓存",
                "detail": repr(exc),
            }

    refreshed = refresh_event_scores()

    active_events = [
        item
        for item in refreshed
        if item.get("status") == STATUS_ACTIVE
    ]

    decayed_events = [
        item
        for item in refreshed
        if item.get("status") == STATUS_DECAYED
    ]

    archived_events = [
        item
        for item in refreshed
        if item.get("status") == STATUS_ARCHIVED
    ]

    scoring_events = filter_events_by_max_age_hours(
        events=refreshed,
        max_age_hours=max_age_hours,
        include_decayed=include_decayed,
    )

    event_scores = aggregate_theme_event_scores(
        events=scoring_events,
        include_decayed=include_decayed,
    )

    snapshot = {
        "ok": True,
        "module": "event_scoring_engine",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_iso(),
        "news_refresh": news_refresh_result,
        "status": get_event_engine_status(),
        "summary": {
            "total_event_count": len(refreshed),
            "active_event_count": len(active_events),
            "decayed_event_count": len(decayed_events),
            "archived_event_count": len(archived_events),
            "scoring_event_count": len(scoring_events),
            "theme_event_score_count": len(event_scores),
            "max_age_hours": max_age_hours,
            "include_decayed": include_decayed,
            "refresh_news": refresh_news,
        },
        "event_scores": event_scores,
        "active_events": sorted(
            active_events,
            key=lambda item: abs(safe_float(item.get("current_score"), 0.0)),
            reverse=True,
        )[:50],
        "decayed_events": sorted(
            decayed_events,
            key=lambda item: abs(safe_float(item.get("current_score"), 0.0)),
            reverse=True,
        )[:50],
        "archived_events": sorted(
            archived_events,
            key=lambda item: str(item.get("published_at", "")),
            reverse=True,
        )[:50],
        "methodology": {
            "formula": "当前事件分 = 初始事件分 × 0.5^(经过天数 / 半衰期天数)",
            "initial_score": "初始事件分 = 方向 × 强度 × 可信度 × (1 - 已反映折扣)",
            "news_pipeline": "Alpaca News → 标准化新闻 → 事件类型 / 方向 / 强度 / 主题映射 → 半衰期衰减 → 主题事件分",
            "lifecycle": "active 参与主要评分；decayed 可弱参与或解释；archived 只保留复盘，不进入评分。",
            "max_age_rule": "超过 max_age_hours 的事件不进入当前主题热力图评分。",
        },
    }

    if persist:
        write_json(
            LATEST_SNAPSHOT_FILE,
            snapshot,
        )

        save_events(
            refreshed,
        )

    return snapshot
