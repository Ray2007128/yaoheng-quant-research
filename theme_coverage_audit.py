"""
曜衡投研台：主题覆盖审计模块

用途：
1. 检查 Alpaca 行情池中的股票是否已经被 theme_universe.py 正确归类。
2. 检查大方向 / 细分板块的市场数据覆盖率。
3. 找出“行情池中存在、但主题体系未识别”的重要股票。
4. 给主题热力图提供可信度提示，避免因为漏掉代表性股票而误判主线。
5. 当前仅做覆盖审计，不修改主题库，不执行真实交易。

典型问题：
- SPCX 已经出现在 Alpaca market snapshot 中，但 /api/themes/symbol/SPCX 返回空。
- 商业航天主题如果没有 SPCX，热力图可能被 RKLB / ASTS / LUNR / BA / LMT 等代理股拖偏。
- 新上市股票可能没有足够历史覆盖率，但今日行情仍应被纳入主题判断，并提示“7天历史不足”。

后续接入计划：
- main.py 新增 /api/themes/coverage-audit
- Dashboard 在主题热力图旁展示覆盖质量
- Alpaca News / 东方财富 / AI 事件评分接入后，覆盖审计会同时检查资讯覆盖
"""

from __future__ import annotations

import json
import math

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import theme_universe


MODULE_VERSION = "1.1.0"
RESEARCH_MODE = "simulation_only"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
AUDIT_OUTPUT_DIR = DATA_DIR / "theme_coverage"
LATEST_AUDIT_FILE = AUDIT_OUTPUT_DIR / "latest.json"


# ============================================================
# 代表性股票提示表
# ============================================================
#
# 这个表不是替代 theme_universe.py。
# 它只用于审计：如果这些股票出现在行情池中却没有主题归类，就提示用户修正主题库。
#
# 后续可以逐步扩展为：
# 1. 自动热门股发现
# 2. 新闻事件关联
# 3. 新股 / IPO / 高成交额标的跟踪
# ============================================================

REPRESENTATIVE_SYMBOL_HINTS: Dict[str, Dict[str, Any]] = {
    "SPCX": {
        "priority": "critical",
        "expected_major_theme_id": "aerospace_defense",
        "expected_subtheme_keywords": [
            "commercial_space",
            "space",
            "satellite",
            "starlink",
            "launch",
        ],
        "display_name": "SpaceX",
        "reason": "SPCX 是商业航天 / SpaceX 主题的核心代表性股票。若行情池有 SPCX 但主题库未归类，商业航天热力图会失真。",
    },
    "RKLB": {
        "priority": "high",
        "expected_major_theme_id": "aerospace_defense",
        "expected_subtheme_keywords": [
            "commercial_space",
            "launch",
            "space",
        ],
        "display_name": "Rocket Lab",
        "reason": "RKLB 是商业航天上市代理股之一。",
    },
    "ASTS": {
        "priority": "high",
        "expected_major_theme_id": "aerospace_defense",
        "expected_subtheme_keywords": [
            "satellite",
            "space",
            "communication",
        ],
        "display_name": "AST SpaceMobile",
        "reason": "ASTS 是卫星通信 / 商业航天代表股之一。",
    },
    "LUNR": {
        "priority": "high",
        "expected_major_theme_id": "aerospace_defense",
        "expected_subtheme_keywords": [
            "space",
            "lunar",
            "commercial_space",
        ],
        "display_name": "Intuitive Machines",
        "reason": "LUNR 是月球商业航天方向代表股之一。",
    },
    "PL": {
        "priority": "medium",
        "expected_major_theme_id": "aerospace_defense",
        "expected_subtheme_keywords": [
            "satellite",
            "space",
            "imagery",
        ],
        "display_name": "Planet Labs",
        "reason": "PL 是卫星遥感方向代表股之一。",
    },
    "NVDA": {
        "priority": "critical",
        "expected_major_theme_id": "ai_technology",
        "expected_subtheme_keywords": [
            "gpu",
            "ai",
            "accelerator",
            "datacenter",
        ],
        "display_name": "NVIDIA",
        "reason": "NVDA 是 AI 算力核心龙头。",
    },
    "AVGO": {
        "priority": "critical",
        "expected_major_theme_id": "semiconductors_electronics",
        "expected_subtheme_keywords": [
            "semiconductor",
            "asic",
            "network",
        ],
        "display_name": "Broadcom",
        "reason": "AVGO 是 AI ASIC / 网络芯片 / 半导体核心代表。",
    },
    "VRT": {
        "priority": "high",
        "expected_major_theme_id": "ai_technology",
        "expected_subtheme_keywords": [
            "power",
            "cooling",
            "datacenter",
        ],
        "display_name": "Vertiv",
        "reason": "VRT 是 AI 数据中心电力和冷却基础设施代表股。",
    },
    "FCX": {
        "priority": "high",
        "expected_major_theme_id": "resources_metals",
        "expected_subtheme_keywords": [
            "copper",
            "resources",
            "metals",
        ],
        "display_name": "Freeport-McMoRan",
        "reason": "FCX 是铜 / 有色资源代表股。",
    },
    "SCCO": {
        "priority": "high",
        "expected_major_theme_id": "resources_metals",
        "expected_subtheme_keywords": [
            "copper",
            "resources",
            "metals",
        ],
        "display_name": "Southern Copper",
        "reason": "SCCO 是铜方向代表股。",
    },
}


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


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def ensure_output_dir() -> None:
    AUDIT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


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


def as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def first_present(payload: Dict[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    if not isinstance(payload, dict):
        return default

    for key in keys:
        value = payload.get(key)

        if value not in [None, "", "--"]:
            return value

    return default


# ============================================================
# 行情 rows 标准化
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

    return {
        "symbol": symbol,
        "price": safe_float(
            first_present(
                row,
                [
                    "price",
                    "latest_price",
                    "close",
                    "last",
                ],
            )
        ),
        "change_pct": safe_float(
            first_present(
                row,
                [
                    "change_pct",
                    "pct_change",
                    "return_pct",
                    "day_change_pct",
                ],
            )
        ),
        "volume": safe_float(
            first_present(
                row,
                [
                    "volume",
                    "day_volume",
                    "latest_volume",
                ],
            )
        ),
        "volume_ratio": safe_float(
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
        ),
        "source": first_present(row, ["source"], "--"),
        "updated_at": first_present(row, ["updated_at", "timestamp", "time"], "--"),
        "raw": row,
    }


def normalize_market_rows(
    market_rows: Optional[Iterable[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    output = []

    for row in market_rows or []:
        normalized = normalize_market_row(row)

        if normalized:
            output.append(normalized)

    return output


# ============================================================
# 主题索引构建
# ============================================================

def build_theme_symbol_index() -> Dict[str, List[Dict[str, Any]]]:
    """
    从 theme_universe.get_theme_tree() 构建：
    symbol -> [theme mapping, theme mapping, ...]
    """
    theme_tree = theme_universe.get_theme_tree()
    index: Dict[str, List[Dict[str, Any]]] = {}

    for major_theme_id, major_theme in theme_tree.items():
        major_name = (
            major_theme.get("display_name")
            or major_theme.get("name")
            or major_theme_id
        )

        for subtheme_id, subtheme in major_theme.get("subthemes", {}).items():
            subtheme_name = subtheme.get("name") or subtheme_id

            for symbol in as_list(subtheme.get("symbols")):
                clean_symbol = normalize_symbol(symbol)

                if not clean_symbol:
                    continue

                index.setdefault(clean_symbol, []).append(
                    {
                        "major_theme_id": major_theme_id,
                        "major_theme_name": major_name,
                        "subtheme_id": subtheme_id,
                        "subtheme_name": subtheme_name,
                    }
                )

    return index


def build_expected_theme_symbol_set() -> Set[str]:
    return set(build_theme_symbol_index().keys())


def get_symbol_theme_mappings(symbol: str) -> List[Dict[str, Any]]:
    clean_symbol = normalize_symbol(symbol)
    return build_theme_symbol_index().get(clean_symbol, [])


def build_core_symbol_index() -> Dict[str, List[Dict[str, Any]]]:
    """
    从 theme_universe.get_theme_tree() 构建：
    core_symbol -> [theme mapping, theme mapping, ...]

    core_symbols 是主题覆盖审计的关键字段：
    - symbols 可以很宽，用于扩散度和跟随验证。
    - core_symbols 是核心代表股，漏掉会显著影响热力图可信度。
    """
    theme_tree = theme_universe.get_theme_tree()
    index: Dict[str, List[Dict[str, Any]]] = {}

    for major_theme_id, major_theme in theme_tree.items():
        major_name = (
            major_theme.get("display_name")
            or major_theme.get("name")
            or major_theme_id
        )

        for subtheme_id, subtheme in major_theme.get("subthemes", {}).items():
            subtheme_name = subtheme.get("name") or subtheme_id

            for symbol in as_list(subtheme.get("core_symbols")):
                clean_symbol = normalize_symbol(symbol)

                if not clean_symbol:
                    continue

                index.setdefault(clean_symbol, []).append(
                    {
                        "major_theme_id": major_theme_id,
                        "major_theme_name": major_name,
                        "subtheme_id": subtheme_id,
                        "subtheme_name": subtheme_name,
                    }
                )

    return index


def build_theme_core_symbol_set() -> Set[str]:
    return set(build_core_symbol_index().keys())


def get_subtheme_core_symbols(subtheme: Dict[str, Any]) -> List[str]:
    core_symbols = [
        normalize_symbol(symbol)
        for symbol in as_list(subtheme.get("core_symbols"))
        if normalize_symbol(symbol)
    ]

    if core_symbols:
        return core_symbols

    # 兼容旧主题库：如果某个细分板块暂时没有 core_symbols，
    # 就把前 3 个 symbols 当作临时核心代表股，避免审计字段为空。
    fallback_symbols = [
        normalize_symbol(symbol)
        for symbol in as_list(subtheme.get("symbols"))
        if normalize_symbol(symbol)
    ]

    return fallback_symbols[:3]


# ============================================================
# 未归类股票审计
# ============================================================

def classify_unmapped_priority(
    row: Dict[str, Any],
) -> Dict[str, Any]:
    symbol = normalize_symbol(row.get("symbol"))
    hint = REPRESENTATIVE_SYMBOL_HINTS.get(symbol)

    if hint:
        return {
            "priority": hint.get("priority", "high"),
            "reason": hint.get("reason", "代表性股票未归类"),
            "expected_major_theme_id": hint.get("expected_major_theme_id"),
            "expected_subtheme_keywords": hint.get("expected_subtheme_keywords", []),
            "display_name": hint.get("display_name", symbol),
        }

    change_pct = abs(safe_float(row.get("change_pct")))
    volume = safe_float(row.get("volume"))

    if change_pct >= 8.0:
        return {
            "priority": "high",
            "reason": "该股票日内涨跌幅较大，但未被主题体系归类，可能影响热力图主线判断。",
            "expected_major_theme_id": None,
            "expected_subtheme_keywords": [],
            "display_name": symbol,
        }

    if volume >= 5_000_000:
        return {
            "priority": "medium",
            "reason": "该股票成交活跃但未被主题体系归类，建议检查是否属于新增热门方向。",
            "expected_major_theme_id": None,
            "expected_subtheme_keywords": [],
            "display_name": symbol,
        }

    return {
        "priority": "low",
        "reason": "行情池中存在但主题体系未归类。",
        "expected_major_theme_id": None,
        "expected_subtheme_keywords": [],
        "display_name": symbol,
    }


def audit_unmapped_market_symbols(
    normalized_market_rows: List[Dict[str, Any]],
    theme_symbol_index: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    unmapped = []

    for row in normalized_market_rows:
        symbol = normalize_symbol(row.get("symbol"))

        if not symbol:
            continue

        if symbol in theme_symbol_index:
            continue

        priority_info = classify_unmapped_priority(row)

        unmapped.append(
            {
                "symbol": symbol,
                "display_name": priority_info.get("display_name", symbol),
                "priority": priority_info.get("priority", "low"),
                "price": row.get("price"),
                "change_pct": row.get("change_pct"),
                "volume": row.get("volume"),
                "source": row.get("source"),
                "updated_at": row.get("updated_at"),
                "reason": priority_info.get("reason"),
                "expected_major_theme_id": priority_info.get("expected_major_theme_id"),
                "expected_subtheme_keywords": priority_info.get("expected_subtheme_keywords", []),
            }
        )

    priority_order = {
        "critical": 0,
        "high": 1,
        "medium": 2,
        "low": 3,
    }

    unmapped.sort(
        key=lambda item: (
            priority_order.get(item.get("priority"), 9),
            -abs(safe_float(item.get("change_pct"))),
            item.get("symbol", ""),
        )
    )

    return unmapped


# ============================================================
# 主题覆盖审计
# ============================================================

def coverage_level(coverage_ratio: float, matched_count: int) -> str:
    if matched_count <= 0:
        return "none"

    if coverage_ratio >= 0.70 and matched_count >= 3:
        return "high"

    if coverage_ratio >= 0.35 and matched_count >= 1:
        return "medium"

    return "low"


def coverage_message(level: str) -> str:
    if level == "high":
        return "覆盖较充分，主题分数可信度较高。"

    if level == "medium":
        return "覆盖中等，主题分数可参考，但需要注意是否漏掉核心标的。"

    if level == "low":
        return "覆盖偏低，主题分数容易失真，建议补充核心标的或行情池。"

    return "没有覆盖到行情标的，当前主题分数不可靠。"


def audit_subtheme_coverage(
    major_theme_id: str,
    major_theme_name: str,
    subtheme_id: str,
    subtheme: Dict[str, Any],
    market_symbol_set: Set[str],
) -> Dict[str, Any]:
    expected_symbols = [
        normalize_symbol(symbol)
        for symbol in as_list(subtheme.get("symbols"))
        if normalize_symbol(symbol)
    ]

    core_symbols = get_subtheme_core_symbols(subtheme)

    matched_symbols = [
        symbol
        for symbol in expected_symbols
        if symbol in market_symbol_set
    ]

    missing_symbols = [
        symbol
        for symbol in expected_symbols
        if symbol not in market_symbol_set
    ]

    core_matched_symbols = [
        symbol
        for symbol in core_symbols
        if symbol in market_symbol_set
    ]

    core_missing_symbols = [
        symbol
        for symbol in core_symbols
        if symbol not in market_symbol_set
    ]

    coverage_ratio = (
        len(matched_symbols) / max(1, len(expected_symbols))
    )

    core_coverage_ratio = (
        len(core_matched_symbols) / max(1, len(core_symbols))
    )

    level = coverage_level(
        coverage_ratio=coverage_ratio,
        matched_count=len(matched_symbols),
    )

    core_level = coverage_level(
        coverage_ratio=core_coverage_ratio,
        matched_count=len(core_matched_symbols),
    )

    core_warning = ""

    if core_symbols and not core_matched_symbols:
        core_warning = "核心代表股当前没有进入行情池，主题热力图可信度较低。"
    elif core_symbols and core_coverage_ratio < 0.5:
        core_warning = "核心代表股行情覆盖不足，主题分数需要谨慎参考。"
    else:
        core_warning = "核心代表股覆盖尚可。"

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": major_theme_name,
        "subtheme_id": subtheme_id,
        "subtheme_name": subtheme.get("name") or subtheme_id,
        "expected_symbol_count": len(expected_symbols),
        "matched_symbol_count": len(matched_symbols),
        "missing_symbol_count": len(missing_symbols),
        "coverage_ratio": round(coverage_ratio, 4),
        "coverage_level": level,
        "coverage_message": coverage_message(level),
        "matched_symbols": matched_symbols,
        "missing_symbols": missing_symbols[:30],
        "missing_symbols_truncated": len(missing_symbols) > 30,
        "core_expected_symbol_count": len(core_symbols),
        "core_matched_symbol_count": len(core_matched_symbols),
        "core_missing_symbol_count": len(core_missing_symbols),
        "core_coverage_ratio": round(core_coverage_ratio, 4),
        "core_coverage_level": core_level,
        "core_coverage_message": core_warning,
        "core_symbols": core_symbols,
        "core_matched_symbols": core_matched_symbols,
        "core_missing_symbols": core_missing_symbols[:30],
        "core_missing_symbols_truncated": len(core_missing_symbols) > 30,
    }

def audit_major_theme_coverage(
    major_theme_id: str,
    major_theme: Dict[str, Any],
    subtheme_audits: List[Dict[str, Any]],
) -> Dict[str, Any]:
    expected_total = sum(
        safe_int(item.get("expected_symbol_count"))
        for item in subtheme_audits
    )

    matched_total = sum(
        safe_int(item.get("matched_symbol_count"))
        for item in subtheme_audits
    )

    core_expected_total = sum(
        safe_int(item.get("core_expected_symbol_count"))
        for item in subtheme_audits
    )

    core_matched_total = sum(
        safe_int(item.get("core_matched_symbol_count"))
        for item in subtheme_audits
    )

    coverage_ratio = matched_total / max(1, expected_total)
    core_coverage_ratio = core_matched_total / max(1, core_expected_total)

    low_subtheme_count = sum(
        item.get("coverage_level") in ["none", "low"]
        for item in subtheme_audits
    )

    low_core_subtheme_count = sum(
        item.get("core_coverage_level") in ["none", "low"]
        for item in subtheme_audits
    )

    level = coverage_level(
        coverage_ratio=coverage_ratio,
        matched_count=matched_total,
    )

    core_level = coverage_level(
        coverage_ratio=core_coverage_ratio,
        matched_count=core_matched_total,
    )

    return {
        "major_theme_id": major_theme_id,
        "major_theme_name": (
            major_theme.get("display_name")
            or major_theme.get("name")
            or major_theme_id
        ),
        "expected_symbol_count": expected_total,
        "matched_symbol_count": matched_total,
        "missing_symbol_count": max(0, expected_total - matched_total),
        "coverage_ratio": round(coverage_ratio, 4),
        "coverage_level": level,
        "coverage_message": coverage_message(level),
        "core_expected_symbol_count": core_expected_total,
        "core_matched_symbol_count": core_matched_total,
        "core_missing_symbol_count": max(0, core_expected_total - core_matched_total),
        "core_coverage_ratio": round(core_coverage_ratio, 4),
        "core_coverage_level": core_level,
        "core_coverage_message": coverage_message(core_level),
        "subtheme_count": len(subtheme_audits),
        "low_coverage_subtheme_count": low_subtheme_count,
        "low_core_coverage_subtheme_count": low_core_subtheme_count,
        "low_coverage_subthemes": [
            {
                "subtheme_id": item.get("subtheme_id"),
                "subtheme_name": item.get("subtheme_name"),
                "coverage_ratio": item.get("coverage_ratio"),
                "coverage_level": item.get("coverage_level"),
                "matched_symbol_count": item.get("matched_symbol_count"),
                "expected_symbol_count": item.get("expected_symbol_count"),
                "core_coverage_ratio": item.get("core_coverage_ratio"),
                "core_coverage_level": item.get("core_coverage_level"),
                "core_matched_symbol_count": item.get("core_matched_symbol_count"),
                "core_expected_symbol_count": item.get("core_expected_symbol_count"),
            }
            for item in subtheme_audits
            if (
                item.get("coverage_level") in ["none", "low"]
                or item.get("core_coverage_level") in ["none", "low"]
            )
        ][:10],
    }

def audit_theme_coverage(
    normalized_market_rows: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    market_symbol_set = {
        normalize_symbol(row.get("symbol"))
        for row in normalized_market_rows
        if normalize_symbol(row.get("symbol"))
    }

    theme_tree = theme_universe.get_theme_tree()

    all_subtheme_audits = []
    major_audits = []

    for major_theme_id, major_theme in theme_tree.items():
        major_theme_name = (
            major_theme.get("display_name")
            or major_theme.get("name")
            or major_theme_id
        )

        current_subtheme_audits = []

        for subtheme_id, subtheme in major_theme.get("subthemes", {}).items():
            audit = audit_subtheme_coverage(
                major_theme_id=major_theme_id,
                major_theme_name=major_theme_name,
                subtheme_id=subtheme_id,
                subtheme=subtheme,
                market_symbol_set=market_symbol_set,
            )

            current_subtheme_audits.append(audit)
            all_subtheme_audits.append(audit)

        major_audit = audit_major_theme_coverage(
            major_theme_id=major_theme_id,
            major_theme=major_theme,
            subtheme_audits=current_subtheme_audits,
        )

        major_audits.append(major_audit)

    major_audits.sort(
        key=lambda item: (
            {
                "none": 0,
                "low": 1,
                "medium": 2,
                "high": 3,
            }.get(item.get("coverage_level"), 9),
            item.get("major_theme_name", ""),
        )
    )

    all_subtheme_audits.sort(
        key=lambda item: (
            {
                "none": 0,
                "low": 1,
                "medium": 2,
                "high": 3,
            }.get(item.get("coverage_level"), 9),
            item.get("major_theme_name", ""),
            item.get("subtheme_name", ""),
        )
    )

    return major_audits, all_subtheme_audits


# ============================================================
# 代表性股票审计
# ============================================================

def audit_representative_symbols(
    normalized_market_rows: List[Dict[str, Any]],
    theme_symbol_index: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    market_index = {
        normalize_symbol(row.get("symbol")): row
        for row in normalized_market_rows
        if normalize_symbol(row.get("symbol"))
    }

    findings = []

    for symbol, hint in REPRESENTATIVE_SYMBOL_HINTS.items():
        market_row = market_index.get(symbol)
        theme_mappings = theme_symbol_index.get(symbol, [])

        if market_row and not theme_mappings:
            findings.append(
                {
                    "symbol": symbol,
                    "display_name": hint.get("display_name", symbol),
                    "priority": hint.get("priority", "high"),
                    "issue": "market_symbol_unmapped",
                    "message": f"{symbol} 已出现在行情池中，但没有任何主题归类。",
                    "expected_major_theme_id": hint.get("expected_major_theme_id"),
                    "expected_subtheme_keywords": hint.get("expected_subtheme_keywords", []),
                    "price": market_row.get("price"),
                    "change_pct": market_row.get("change_pct"),
                    "volume": market_row.get("volume"),
                    "reason": hint.get("reason"),
                }
            )
            continue

        if market_row and theme_mappings:
            expected_major_theme_id = hint.get("expected_major_theme_id")

            if expected_major_theme_id:
                matched_expected_major = any(
                    mapping.get("major_theme_id") == expected_major_theme_id
                    for mapping in theme_mappings
                )

                if not matched_expected_major:
                    findings.append(
                        {
                            "symbol": symbol,
                            "display_name": hint.get("display_name", symbol),
                            "priority": hint.get("priority", "high"),
                            "issue": "representative_symbol_mapped_to_unexpected_theme",
                            "message": f"{symbol} 已归类，但没有归入预期大方向 {expected_major_theme_id}。",
                            "current_mappings": theme_mappings,
                            "expected_major_theme_id": expected_major_theme_id,
                            "expected_subtheme_keywords": hint.get("expected_subtheme_keywords", []),
                            "price": market_row.get("price"),
                            "change_pct": market_row.get("change_pct"),
                            "volume": market_row.get("volume"),
                            "reason": hint.get("reason"),
                        }
                    )

    priority_order = {
        "critical": 0,
        "high": 1,
        "medium": 2,
        "low": 3,
    }

    findings.sort(
        key=lambda item: (
            priority_order.get(item.get("priority"), 9),
            item.get("symbol", ""),
        )
    )

    return findings


# ============================================================
# 修复建议
# ============================================================

def build_recommendations(
    unmapped_symbols: List[Dict[str, Any]],
    representative_findings: List[Dict[str, Any]],
    major_audits: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    recommendations = []

    for finding in representative_findings:
        if finding.get("issue") == "market_symbol_unmapped":
            recommendations.append(
                {
                    "priority": finding.get("priority", "high"),
                    "action": "update_theme_universe",
                    "symbol": finding.get("symbol"),
                    "message": (
                        f"建议把 {finding.get('symbol')} 加入 theme_universe.py，"
                        f"预期大方向为 {finding.get('expected_major_theme_id') or '待人工判断'}。"
                    ),
                    "reason": finding.get("reason"),
                    "expected_major_theme_id": finding.get("expected_major_theme_id"),
                    "expected_subtheme_keywords": finding.get("expected_subtheme_keywords", []),
                }
            )

    important_unmapped = [
        item
        for item in unmapped_symbols
        if item.get("priority") in ["critical", "high"]
    ]

    for item in important_unmapped[:10]:
        if any(
            recommendation.get("symbol") == item.get("symbol")
            for recommendation in recommendations
        ):
            continue

        recommendations.append(
            {
                "priority": item.get("priority", "high"),
                "action": "review_unmapped_market_symbol",
                "symbol": item.get("symbol"),
                "message": f"建议人工检查 {item.get('symbol')} 是否属于已有主题或需要新建主题。",
                "reason": item.get("reason"),
                "expected_major_theme_id": item.get("expected_major_theme_id"),
                "expected_subtheme_keywords": item.get("expected_subtheme_keywords", []),
            }
        )

    low_coverage_majors = [
        item
        for item in major_audits
        if (
            item.get("coverage_level") in ["none", "low"]
            or item.get("core_coverage_level") in ["none", "low"]
        )
    ]

    for item in low_coverage_majors[:8]:
        recommendations.append(
            {
                "priority": "medium",
                "action": "improve_theme_market_coverage",
                "major_theme_id": item.get("major_theme_id"),
                "message": (
                    f"{item.get('major_theme_name')} 行情覆盖偏低，"
                    f"普通覆盖 matched {item.get('matched_symbol_count')} / {item.get('expected_symbol_count')}，"
                    f"核心覆盖 matched {item.get('core_matched_symbol_count')} / {item.get('core_expected_symbol_count')}。"
                ),
                "reason": (
                    item.get("core_coverage_message")
                    if item.get("core_coverage_level") in ["none", "low"]
                    else item.get("coverage_message")
                ),
            }
        )

    priority_order = {
        "critical": 0,
        "high": 1,
        "medium": 2,
        "low": 3,
    }

    recommendations.sort(
        key=lambda item: (
            priority_order.get(item.get("priority"), 9),
            item.get("symbol") or item.get("major_theme_id") or "",
        )
    )

    return recommendations


# ============================================================
# 总审计入口
# ============================================================

def build_theme_coverage_audit(
    market_rows: Optional[Iterable[Dict[str, Any]]] = None,
    persist: bool = False,
) -> Dict[str, Any]:
    normalized_market_rows = normalize_market_rows(market_rows)
    theme_symbol_index = build_theme_symbol_index()

    mapped_market_symbol_count = 0

    for row in normalized_market_rows:
        symbol = normalize_symbol(row.get("symbol"))

        if symbol in theme_symbol_index:
            mapped_market_symbol_count += 1

    unmapped_symbols = audit_unmapped_market_symbols(
        normalized_market_rows=normalized_market_rows,
        theme_symbol_index=theme_symbol_index,
    )

    major_audits, subtheme_audits = audit_theme_coverage(
        normalized_market_rows=normalized_market_rows,
    )

    representative_findings = audit_representative_symbols(
        normalized_market_rows=normalized_market_rows,
        theme_symbol_index=theme_symbol_index,
    )

    recommendations = build_recommendations(
        unmapped_symbols=unmapped_symbols,
        representative_findings=representative_findings,
        major_audits=major_audits,
    )

    market_symbol_count = len(normalized_market_rows)
    unmapped_count = len(unmapped_symbols)
    important_unmapped_count = sum(
        item.get("priority") in ["critical", "high"]
        for item in unmapped_symbols
    )

    mapped_ratio = mapped_market_symbol_count / max(1, market_symbol_count)

    core_expected_symbol_count = sum(
        safe_int(item.get("core_expected_symbol_count"))
        for item in subtheme_audits
    )

    core_matched_symbol_count = sum(
        safe_int(item.get("core_matched_symbol_count"))
        for item in subtheme_audits
    )

    core_missing_symbol_count = max(
        0,
        core_expected_symbol_count - core_matched_symbol_count,
    )

    core_coverage_ratio = (
        core_matched_symbol_count / max(1, core_expected_symbol_count)
    )

    low_core_coverage_major_count = sum(
        item.get("core_coverage_level") in ["none", "low"]
        for item in major_audits
    )

    if important_unmapped_count > 0:
        overall_quality = "low"
        quality_message = "存在重要行情标的未归类，主题热力图可能明显失真。"
    elif core_coverage_ratio < 0.35:
        overall_quality = "low"
        quality_message = "核心代表股行情覆盖偏低，主题热力图可信度偏低。"
    elif mapped_ratio >= 0.80 and core_coverage_ratio >= 0.65:
        overall_quality = "high"
        quality_message = "行情池大部分股票已有主题归类，核心代表股覆盖较好。"
    elif mapped_ratio >= 0.50 and core_coverage_ratio >= 0.45:
        overall_quality = "medium"
        quality_message = "行情池与核心代表股覆盖中等，热力图可参考，但需关注覆盖缺口。"
    else:
        overall_quality = "low"
        quality_message = "行情池或核心代表股覆盖不足，热力图可信度偏低。"

    snapshot = {
        "ok": True,
        "module": "theme_coverage_audit",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "generated_at": utc_iso(),
        "summary": {
            "market_symbol_count": market_symbol_count,
            "theme_symbol_count": len(theme_symbol_index),
            "mapped_market_symbol_count": mapped_market_symbol_count,
            "unmapped_market_symbol_count": unmapped_count,
            "mapped_market_symbol_ratio": round(mapped_ratio, 4),
            "important_unmapped_symbol_count": important_unmapped_count,
            "representative_finding_count": len(representative_findings),
            "core_expected_symbol_count": core_expected_symbol_count,
            "core_matched_symbol_count": core_matched_symbol_count,
            "core_missing_symbol_count": core_missing_symbol_count,
            "core_coverage_ratio": round(core_coverage_ratio, 4),
            "low_core_coverage_major_count": low_core_coverage_major_count,
            "overall_quality": overall_quality,
            "quality_message": quality_message,
        },
        "unmapped_symbols": unmapped_symbols[:80],
        "representative_findings": representative_findings,
        "major_coverage": major_audits,
        "subtheme_coverage": subtheme_audits[:200],
        "recommendations": recommendations[:50],
        "methodology": {
            "purpose": "检查主题热力图的数据覆盖质量，避免漏掉代表性股票导致主题分数失真。",
            "important_rule": "行情池中存在但未归类的 critical/high priority 股票，会直接降低主题热力图总体可信度。",
            "core_symbol_rule": "core_symbols 是各主题核心代表股。普通 symbols 覆盖不足会影响扩散判断，core_symbols 覆盖不足会影响主题主线判断。",
            "spcx_example": "如果 SPCX 在 /api/market/snapshot 中存在，但 /api/themes/symbol/SPCX 返回空，则商业航天主题分数不应直接信任。",
            "next_step": "把审计结果接入 Dashboard 热力图旁，展示覆盖质量、核心代表股覆盖和修复建议。",
        },
    }

    if persist:
        safe_json_write(LATEST_AUDIT_FILE, snapshot)

    return snapshot


def get_latest_theme_coverage_audit() -> Dict[str, Any]:
    return safe_json_read(
        LATEST_AUDIT_FILE,
        default={
            "ok": False,
            "message": "theme coverage audit not generated yet",
            "summary": {},
            "recommendations": [],
        },
    )


# ============================================================
# Demo
# ============================================================

def demo_market_rows() -> List[Dict[str, Any]]:
    return [
        {
            "symbol": "SPCX",
            "price": 201.88,
            "previous_close": 192.36,
            "change_pct": 4.95,
            "volume": 8274310,
            "source": "Alpaca 动态 Snapshot",
        },
        {
            "symbol": "RKLB",
            "price": 8.2,
            "change_pct": 5.1,
            "volume": 3200000,
            "source": "Alpaca 动态 Snapshot",
        },
        {
            "symbol": "NVDA",
            "price": 135.0,
            "change_pct": 2.8,
            "volume": 42000000,
            "source": "Alpaca 动态 Snapshot",
        },
        {
            "symbol": "FCX",
            "price": 52.1,
            "change_pct": 3.2,
            "volume": 9100000,
            "source": "Alpaca 动态 Snapshot",
        },
    ]


def main() -> None:
    audit = build_theme_coverage_audit(
        market_rows=demo_market_rows(),
        persist=False,
    )

    print(json.dumps(audit["summary"], ensure_ascii=False, indent=2))
    print()
    print("代表性股票问题：")
    for item in audit["representative_findings"]:
        print(
            item.get("priority"),
            item.get("symbol"),
            item.get("message"),
        )

    print()
    print("修复建议：")
    for item in audit["recommendations"][:10]:
        print(
            item.get("priority"),
            item.get("action"),
            item.get("symbol") or item.get("major_theme_id"),
            item.get("message"),
        )


if __name__ == "__main__":
    main()
