import datetime
import json
import math
from pathlib import Path


# ============================================================
# 曜衡 AI 投研台：组合仓位分配器
#
# 版本：v1.1.0
#
# 本次升级：
# 1. 保留 v1.0.0 的低回撤组合配置逻辑。
# 2. 新增读取 strategy_module_registry.py 的策略模块注册表。
# 3. 新增读取 module_correlation.py 的模块相关性结果。
# 4. 组合仓位不再只看主线 / 个股分数，而是加入：
#    - 策略模块是否允许进入组合
#    - 策略模块是否需要更多回测 / forward test
#    - 高相关模块之间是否需要降权
#    - 单策略模块仓位上限
# 5. 输出 module_allocations、strategy_module_context、
#    correlation_controls 和 allocation_quality，方便前端后续展示。
#
# 注意：
# - 本模块只用于研究模拟。
# - 不连接券商。
# - 不执行真实交易。
# - 不构成投资建议。
# ============================================================


MODULE_VERSION = "1.1.0"
RESEARCH_MODE = "simulation_only"


# ============================================================
# 路径
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

PORTFOLIO_DIR = BASE_DIR / "data" / "portfolio_allocation"
LATEST_ALLOCATION_FILE = PORTFOLIO_DIR / "portfolio_allocation_latest.json"

STRATEGY_MODULE_REGISTRY_FILE = (
    BASE_DIR
    / "data"
    / "strategy_module_registry"
    / "strategy_module_registry_latest.json"
)

MODULE_CORRELATION_FILE = (
    BASE_DIR
    / "data"
    / "module_correlation"
    / "module_correlation_latest.json"
)


# ============================================================
# 默认参数
# ============================================================

DEFAULT_TOTAL_EQUITY_TARGET_PCT = 40.0

LOW_DRAWDOWN_MAX_EQUITY_PCT = 55.0
HIGH_RISK_MAX_EQUITY_PCT = 30.0
DEFENSIVE_MAX_EQUITY_PCT = 25.0

MIN_CASH_TARGET_PCT = 25.0
HIGH_RISK_MIN_CASH_PCT = 60.0
DEFENSIVE_MIN_CASH_PCT = 70.0

MAX_THEME_ALLOCATION_PCT = 18.0
MAX_SINGLE_STOCK_WEIGHT_PCT = 6.0
MAX_PREPARE_STOCK_WEIGHT_PCT = 3.5

MAX_STOCKS_PER_THEME = 5
MAX_THEME_ALLOCATIONS = 8
MAX_STOCK_ALLOCATIONS = 20

MIN_MAINLINE_SCORE_FOR_THEME_ALLOCATION = 55.0
MIN_MAINLINE_SCORE_FOR_CORE_THEME = 72.0
MIN_STOCK_SCORE_FOR_ALLOCATION = 60.0

DEFAULT_MAX_MODULE_WEIGHT_PCT = 16.0
HIGH_CORRELATION_MODULE_CAP_PCT = 10.0
WATCH_MODULE_WEIGHT_MULTIPLIER = 0.65
NEEDS_VALIDATION_WEIGHT_MULTIPLIER = 0.50
BLOCKED_MODULE_WEIGHT_MULTIPLIER = 0.0

HIGH_CORRELATION_THRESHOLD = 0.75
MEDIUM_CORRELATION_THRESHOLD = 0.55


# ============================================================
# 基础工具函数
# ============================================================

def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def safe_float(value, default=0.0):
    try:
        if value in (None, "", "--"):
            return default

        number = float(value)

        if not math.isfinite(number):
            return default

        return number

    except Exception:
        return default


def safe_int(value, default=0):
    try:
        if value in (None, "", "--"):
            return default

        return int(value)

    except Exception:
        return default


def clamp(value, lower=0.0, upper=100.0):
    return max(lower, min(upper, value))


def round_number(value, digits=2):
    return round(safe_float(value), digits)


def as_list(value):
    return value if isinstance(value, list) else []


def as_dict(value):
    return value if isinstance(value, dict) else {}


def normalize_symbol(value):
    return str(value or "").strip().upper()


def clean_text(value, fallback="--"):
    text = str(value or "").strip()
    return text if text else fallback


def unique_list(values):
    seen = set()
    output = []

    for value in values or []:
        clean = str(value or "").strip()

        if not clean or clean in seen:
            continue

        seen.add(clean)
        output.append(clean)

    return output


def read_json_file(path):
    try:
        if not path.exists():
            return {}

        return json.loads(
            path.read_text(encoding="utf-8")
        )

    except Exception:
        return {}


def first_existing_list(payload, keys):
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value

    return []


def first_existing_dict(payload, keys):
    for key in keys:
        value = payload.get(key)
        if isinstance(value, dict):
            return value

    return {}


# ============================================================
# 策略模块注册表读取
# ============================================================

def load_strategy_module_registry_payload():
    payload = read_json_file(
        STRATEGY_MODULE_REGISTRY_FILE
    )

    if not payload:
        return {}

    if isinstance(
        payload.get("strategy_module_registry"),
        dict
    ):
        return payload.get("strategy_module_registry", {})

    if isinstance(
        payload.get("registry"),
        dict
    ):
        return payload.get("registry", {})

    return payload


def strategy_module_rows_from_registry(registry):
    if not isinstance(registry, dict):
        return []

    candidates = [
        registry.get("modules"),
        registry.get("strategy_modules"),
        registry.get("rows"),
        registry.get("items")
    ]

    for value in candidates:
        if isinstance(value, list):
            return value

    modules_by_id = registry.get("modules_by_id")

    if isinstance(modules_by_id, dict):
        rows = []

        for module_id, item in modules_by_id.items():
            if isinstance(item, dict):
                rows.append(
                    {
                        "module_id": module_id,
                        **item
                    }
                )

        return rows

    return []


def strategy_module_id_from_item(item):
    if not isinstance(item, dict):
        return "UNCLASSIFIED"

    raw = (
        item.get("strategy_module")
        or item.get("strategy_module_id")
        or item.get("module")
        or item.get("module_id")
        or item.get("source_module")
        or item.get("alpha_type")
        or item.get("category")
        or "UNCLASSIFIED"
    )

    module_id = str(raw or "UNCLASSIFIED").strip()

    if not module_id:
        return "UNCLASSIFIED"

    return module_id.upper().replace(" ", "_")


def strategy_module_status(item):
    if not isinstance(item, dict):
        return "unknown"

    return str(
        item.get("status")
        or item.get("portfolio_status")
        or item.get("validation_status")
        or "unknown"
    )


def strategy_module_allowed_for_portfolio(item):
    if not isinstance(item, dict):
        return False

    direct = item.get("allowed_for_portfolio")

    if isinstance(direct, bool):
        return direct

    direct = item.get("portfolio_ready")

    if isinstance(direct, bool):
        return direct

    status = strategy_module_status(item).lower()

    if any(word in status for word in ["blocked", "disabled", "rejected", "not_allowed"]):
        return False

    if any(word in status for word in ["allowed", "ready", "active", "watch"]):
        return True

    return bool(item.get("enabled", False))


def strategy_module_needs_validation(item):
    if not isinstance(item, dict):
        return True

    for key in (
        "needs_backtest",
        "needs_more_history",
        "needs_validation",
        "needs_forward_test"
    ):
        value = item.get(key)

        if isinstance(value, bool) and value:
            return True

    status = strategy_module_status(item).lower()

    return any(word in status for word in ["needs", "watch", "validation", "forward"])


def build_strategy_module_context():
    registry = load_strategy_module_registry_payload()
    rows = strategy_module_rows_from_registry(registry)

    modules = {}

    for item in rows:
        module_id = strategy_module_id_from_item(item)

        max_weight = safe_float(
            item.get("max_weight_pct")
            or item.get("max_portfolio_weight_pct")
            or item.get("portfolio_max_weight_pct")
            or DEFAULT_MAX_MODULE_WEIGHT_PCT,
            DEFAULT_MAX_MODULE_WEIGHT_PCT
        )

        allowed = strategy_module_allowed_for_portfolio(item)
        needs_validation = strategy_module_needs_validation(item)

        if not allowed:
            multiplier = BLOCKED_MODULE_WEIGHT_MULTIPLIER
            decision = "blocked"
        elif needs_validation:
            multiplier = NEEDS_VALIDATION_WEIGHT_MULTIPLIER
            decision = "needs_validation"
        else:
            multiplier = 1.0
            decision = "allowed"

        modules[module_id] = {
            "module_id": module_id,
            "name": item.get("name") or item.get("display_name") or module_id,
            "status": strategy_module_status(item),
            "enabled": item.get("enabled"),
            "allowed_for_portfolio": allowed,
            "needs_validation": needs_validation,
            "decision": decision,
            "weight_multiplier": multiplier,
            "max_weight_pct": round_number(max_weight),
            "raw": item
        }

    if "UNCLASSIFIED" not in modules:
        modules["UNCLASSIFIED"] = {
            "module_id": "UNCLASSIFIED",
            "name": "未分类策略模块",
            "status": "fallback",
            "enabled": True,
            "allowed_for_portfolio": True,
            "needs_validation": True,
            "decision": "needs_validation",
            "weight_multiplier": WATCH_MODULE_WEIGHT_MULTIPLIER,
            "max_weight_pct": min(DEFAULT_MAX_MODULE_WEIGHT_PCT, 8.0),
            "raw": {}
        }

    summary = as_dict(registry.get("summary"))

    return {
        "ok": bool(registry),
        "module": "strategy_module_registry",
        "source_file": str(STRATEGY_MODULE_REGISTRY_FILE),
        "generated_at": registry.get("generated_at"),
        "summary": {
            "module_count": summary.get("module_count", len(modules)),
            "enabled_count": summary.get(
                "enabled_count",
                sum(1 for item in modules.values() if item.get("enabled") is not False)
            ),
            "allowed_for_portfolio_count": summary.get(
                "allowed_for_portfolio_count",
                sum(1 for item in modules.values() if item.get("allowed_for_portfolio"))
            ),
            "needs_validation_count": sum(
                1 for item in modules.values() if item.get("needs_validation")
            )
        },
        "modules": modules,
        "notes": [
            "策略模块注册表用于限制组合仓位来源。",
            "未通过验证或仍需 forward test 的模块可以保留观察权重，但会被降权。",
            "被禁用或不允许进入组合的模块不会获得模拟仓位。"
        ]
    }


def module_profile(strategy_context, module_id):
    modules = as_dict(strategy_context.get("modules"))
    clean_id = str(module_id or "UNCLASSIFIED").upper().replace(" ", "_")

    return (
        modules.get(clean_id)
        or modules.get("UNCLASSIFIED")
        or {
            "module_id": "UNCLASSIFIED",
            "name": "未分类策略模块",
            "allowed_for_portfolio": True,
            "needs_validation": True,
            "weight_multiplier": WATCH_MODULE_WEIGHT_MULTIPLIER,
            "max_weight_pct": 8.0,
            "decision": "needs_validation"
        }
    )


def module_weight_multiplier(strategy_context, module_id):
    profile = module_profile(
        strategy_context,
        module_id
    )

    return safe_float(
        profile.get("weight_multiplier"),
        WATCH_MODULE_WEIGHT_MULTIPLIER
    )


def module_weight_cap_pct(strategy_context, module_id):
    profile = module_profile(
        strategy_context,
        module_id
    )

    return safe_float(
        profile.get("max_weight_pct"),
        DEFAULT_MAX_MODULE_WEIGHT_PCT
    )


# ============================================================
# 模块相关性读取
# ============================================================

def load_module_correlation_payload():
    payload = read_json_file(
        MODULE_CORRELATION_FILE
    )

    if not payload:
        return {}

    if isinstance(
        payload.get("module_correlation"),
        dict
    ):
        return payload.get("module_correlation", {})

    if isinstance(
        payload.get("correlation"),
        dict
    ):
        return payload.get("correlation", {})

    return payload


def normalize_pair_key(left, right):
    a = str(left or "").upper().replace(" ", "_")
    b = str(right or "").upper().replace(" ", "_")

    return tuple(sorted([a, b]))


def extract_correlation_pairs(payload):
    if not isinstance(payload, dict):
        return []

    pairs = []

    list_candidates = [
        payload.get("correlation_pairs"),
        payload.get("module_pairs"),
        payload.get("pairs"),
        payload.get("rows"),
        payload.get("items")
    ]

    for value in list_candidates:
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    left = (
                        item.get("module_a")
                        or item.get("left_module")
                        or item.get("module_1")
                        or item.get("source")
                    )

                    right = (
                        item.get("module_b")
                        or item.get("right_module")
                        or item.get("module_2")
                        or item.get("target")
                    )

                    corr = safe_float(
                        item.get("correlation")
                        or item.get("corr")
                        or item.get("pearson")
                        or item.get("rank_correlation")
                    )

                    if left and right:
                        pairs.append(
                            {
                                "module_a": str(left).upper().replace(" ", "_"),
                                "module_b": str(right).upper().replace(" ", "_"),
                                "correlation": corr,
                                "risk_level": item.get("risk_level") or item.get("level") or "",
                                "message": item.get("message") or item.get("reason") or ""
                            }
                        )

    matrix = payload.get("correlation_matrix")

    if isinstance(matrix, dict):
        for left, row in matrix.items():
            if not isinstance(row, dict):
                continue

            for right, corr in row.items():
                if str(left) == str(right):
                    continue

                key = normalize_pair_key(left, right)

                already = any(
                    normalize_pair_key(item.get("module_a"), item.get("module_b")) == key
                    for item in pairs
                )

                if already:
                    continue

                pairs.append(
                    {
                        "module_a": str(left).upper().replace(" ", "_"),
                        "module_b": str(right).upper().replace(" ", "_"),
                        "correlation": safe_float(corr),
                        "risk_level": "",
                        "message": ""
                    }
                )

    return pairs


def build_correlation_context():
    payload = load_module_correlation_payload()
    pairs = extract_correlation_pairs(payload)

    pair_map = {}
    high_pairs = []
    medium_pairs = []

    for item in pairs:
        key = normalize_pair_key(
            item.get("module_a"),
            item.get("module_b")
        )

        corr = safe_float(
            item.get("correlation")
        )

        pair_map[key] = item

        if abs(corr) >= HIGH_CORRELATION_THRESHOLD:
            high_pairs.append(item)

        elif abs(corr) >= MEDIUM_CORRELATION_THRESHOLD:
            medium_pairs.append(item)

    summary = as_dict(payload.get("summary"))

    return {
        "ok": bool(payload),
        "module": "module_correlation",
        "source_file": str(MODULE_CORRELATION_FILE),
        "generated_at": payload.get("generated_at"),
        "pair_count": len(pairs),
        "high_correlation_pair_count": summary.get(
            "high_correlation_pair_count",
            len(high_pairs)
        ),
        "medium_correlation_pair_count": summary.get(
            "medium_correlation_pair_count",
            len(medium_pairs)
        ),
        "pairs": pairs,
        "pair_map": pair_map,
        "high_pairs": high_pairs,
        "medium_pairs": medium_pairs,
        "notes": [
            "模块相关性用于控制相似收益来源的重复暴露。",
            "高相关模块不会被简单删除，但会触发仓位上限收缩。",
            "相关性结果不足时，组合仍可运行，但会在 allocation_quality 中提示。"
        ]
    }


def module_pair_correlation(correlation_context, left_module, right_module):
    pair_map = as_dict(
        correlation_context.get("pair_map")
    )

    key = normalize_pair_key(
        left_module,
        right_module
    )

    item = pair_map.get(key)

    if not isinstance(item, dict):
        return 0.0

    return safe_float(
        item.get("correlation")
    )


def module_correlation_cap_multiplier(correlation_context, module_id, already_used_modules):
    if not already_used_modules:
        return 1.0

    clean_module = str(module_id or "UNCLASSIFIED").upper().replace(" ", "_")
    strongest = 0.0

    for used in already_used_modules:
        corr = abs(
            module_pair_correlation(
                correlation_context,
                clean_module,
                used
            )
        )

        strongest = max(
            strongest,
            corr
        )

    if strongest >= HIGH_CORRELATION_THRESHOLD:
        return 0.60

    if strongest >= MEDIUM_CORRELATION_THRESHOLD:
        return 0.78

    return 1.0


# ============================================================
# 市场风险预算
# ============================================================

def classify_market_risk(market):
    market = as_dict(market)

    regime = str(market.get("regime", ""))
    risk_budget = str(market.get("risk_budget", ""))

    suggested_exposure = safe_float(
        market.get("suggested_equity_exposure_pct", DEFAULT_TOTAL_EQUITY_TARGET_PCT),
        DEFAULT_TOTAL_EQUITY_TARGET_PCT
    )

    if "防御" in regime or "防御" in risk_budget:
        return "defensive"

    if "高波" in regime or "高波" in risk_budget or suggested_exposure <= 30:
        return "high_risk"

    if "谨慎" in risk_budget or suggested_exposure <= 40:
        return "cautious"

    if suggested_exposure >= 60:
        return "risk_on"

    return "neutral"


def market_risk_label_cn(market_risk):
    mapping = {
        "defensive": "防御模式",
        "high_risk": "高波风险",
        "cautious": "谨慎配置",
        "neutral": "中性配置",
        "risk_on": "风险偏好较高"
    }

    return mapping.get(market_risk, "状态未知")


def calculate_total_equity_target_pct(market):
    market = as_dict(market)

    suggested = safe_float(
        market.get("suggested_equity_exposure_pct", DEFAULT_TOTAL_EQUITY_TARGET_PCT),
        DEFAULT_TOTAL_EQUITY_TARGET_PCT
    )

    market_risk = classify_market_risk(market)

    if market_risk == "defensive":
        return min(suggested, DEFENSIVE_MAX_EQUITY_PCT)

    if market_risk == "high_risk":
        return min(suggested, HIGH_RISK_MAX_EQUITY_PCT)

    if market_risk == "cautious":
        return min(suggested, 40.0)

    if market_risk == "risk_on":
        return min(suggested, LOW_DRAWDOWN_MAX_EQUITY_PCT)

    return min(suggested, 45.0)


def calculate_cash_target_pct(total_equity_target_pct, market_risk):
    raw_cash = 100.0 - safe_float(total_equity_target_pct)

    if market_risk == "defensive":
        return max(raw_cash, DEFENSIVE_MIN_CASH_PCT)

    if market_risk == "high_risk":
        return max(raw_cash, HIGH_RISK_MIN_CASH_PCT)

    return max(raw_cash, MIN_CASH_TARGET_PCT)


# ============================================================
# 主线评分与仓位
# ============================================================

def mainline_name(item):
    item = as_dict(item)

    return (
        item.get("name")
        or item.get("major_display_name")
        or item.get("sector_name")
        or "--"
    )


def mainline_score(item):
    item = as_dict(item)

    return safe_float(
        item.get(
            "final_score",
            item.get(
                "mainline_strength_score",
                0.0
            )
        )
    )


def mainline_risk_adjusted_score(item):
    item = as_dict(item)

    return safe_float(
        item.get(
            "risk_adjusted_score",
            item.get(
                "final_score",
                0.0
            )
        )
    )


def mainline_confidence_multiplier(item):
    level = str(
        as_dict(item).get("confidence_level", "medium")
    ).lower()

    if level == "high":
        return 1.00

    if level == "medium":
        return 0.82

    if level == "low":
        return 0.55

    return 0.72


def mainline_stage_multiplier(item):
    item = as_dict(item)

    stage = str(
        item.get(
            "stage",
            item.get("decision_label", "")
        )
    )

    if "确认" in stage:
        return 1.00

    if "共振" in stage:
        return 0.82

    if "升温" in stage:
        return 0.78

    if "观察" in stage:
        return 0.55

    if "回避" in stage or "降温" in stage:
        return 0.15

    return 0.50


def mainline_sector_confirmation_multiplier(item):
    item = as_dict(item)
    sector = item.get("sector_confirmation", {})

    if not isinstance(sector, dict):
        return 0.70

    if sector.get("matched"):
        score = safe_float(
            sector.get("confirmation_score", 50.0)
        )

        if score >= 75:
            return 1.00

        if score >= 60:
            return 0.88

        return 0.72

    return 0.62


def market_risk_theme_multiplier(market_risk):
    if market_risk == "defensive":
        return 0.45

    if market_risk == "high_risk":
        return 0.58

    if market_risk == "cautious":
        return 0.75

    if market_risk == "risk_on":
        return 1.00

    return 0.88


def calculate_theme_raw_weight(
    item,
    market_risk,
    strategy_context=None
):
    item = as_dict(item)
    score = mainline_score(item)

    if score < MIN_MAINLINE_SCORE_FOR_THEME_ALLOCATION:
        return 0.0

    module_id = strategy_module_id_from_item(item)

    module_multiplier = module_weight_multiplier(
        strategy_context or {},
        module_id
    )

    if module_multiplier <= 0:
        return 0.0

    score_component = clamp(
        (score - 50.0) / 50.0,
        0.0,
        1.0
    )

    raw = (
        score_component
        * 100.0
        * mainline_confidence_multiplier(item)
        * mainline_stage_multiplier(item)
        * mainline_sector_confirmation_multiplier(item)
        * market_risk_theme_multiplier(market_risk)
        * module_multiplier
    )

    return clamp(raw, 0.0, 100.0)


def build_theme_allocations(
    mainline_decisions,
    total_equity_target_pct,
    market_risk,
    strategy_context=None,
    correlation_context=None
):
    strategy_context = strategy_context or {}
    correlation_context = correlation_context or {}

    candidates = []

    for item in as_list(mainline_decisions):
        module_id = strategy_module_id_from_item(item)

        raw_weight = calculate_theme_raw_weight(
            item,
            market_risk,
            strategy_context
        )

        if raw_weight <= 0:
            continue

        module = module_profile(
            strategy_context,
            module_id
        )

        candidates.append(
            {
                "raw": item,
                "name": mainline_name(item),
                "stage": item.get("stage", item.get("decision_label", "--")),
                "action": item.get("action", "--"),
                "mainline_score": round_number(mainline_score(item)),
                "risk_adjusted_score": round_number(mainline_risk_adjusted_score(item)),
                "raw_weight": raw_weight,
                "confidence_level": item.get("confidence_level", "medium"),
                "sector_confirmation": item.get("sector_confirmation", {}),
                "reason": item.get("reason", "--"),
                "strategy_module": module_id,
                "strategy_module_name": module.get("name", module_id),
                "strategy_module_decision": module.get("decision", "unknown"),
                "strategy_module_multiplier": module.get("weight_multiplier", 1.0)
            }
        )

    candidates.sort(
        key=lambda item: item.get("raw_weight", 0.0),
        reverse=True
    )

    candidates = candidates[:MAX_THEME_ALLOCATIONS]

    total_raw_weight = sum(
        item.get("raw_weight", 0.0)
        for item in candidates
    )

    if total_raw_weight <= 0:
        return []

    allocations = []
    remaining_equity = safe_float(total_equity_target_pct)
    module_usage = {}
    used_modules = []

    for item in candidates:
        module_id = item.get("strategy_module", "UNCLASSIFIED")

        target = (
            item.get("raw_weight", 0.0)
            / total_raw_weight
            * safe_float(total_equity_target_pct)
        )

        module_cap = module_weight_cap_pct(
            strategy_context,
            module_id
        )

        corr_multiplier = module_correlation_cap_multiplier(
            correlation_context,
            module_id,
            used_modules
        )

        adjusted_module_cap = min(
            module_cap,
            HIGH_CORRELATION_MODULE_CAP_PCT if corr_multiplier < 0.70 else module_cap
        )

        remaining_module_capacity = max(
            0.0,
            adjusted_module_cap - module_usage.get(module_id, 0.0)
        )

        target = min(
            target,
            MAX_THEME_ALLOCATION_PCT,
            remaining_equity,
            remaining_module_capacity
        )

        target = target * corr_multiplier

        if target <= 0:
            continue

        remaining_equity -= target
        module_usage[module_id] = module_usage.get(module_id, 0.0) + target

        if module_id not in used_modules:
            used_modules.append(module_id)

        allocations.append(
            {
                "theme_name": item.get("name", "--"),
                "stage": item.get("stage", "--"),
                "action": item.get("action", "--"),
                "mainline_score": item.get("mainline_score", 0.0),
                "risk_adjusted_score": item.get("risk_adjusted_score", 0.0),
                "target_weight_pct": round_number(target),
                "max_weight_pct": MAX_THEME_ALLOCATION_PCT,
                "strategy_module": module_id,
                "strategy_module_name": item.get("strategy_module_name", module_id),
                "strategy_module_decision": item.get("strategy_module_decision", "unknown"),
                "strategy_module_multiplier": item.get("strategy_module_multiplier", 1.0),
                "module_cap_pct": round_number(adjusted_module_cap),
                "correlation_cap_multiplier": round_number(corr_multiplier, 2),
                "confidence_level": item.get("confidence_level", "medium"),
                "reason": build_theme_allocation_reason(
                    item,
                    target,
                    market_risk,
                    corr_multiplier
                )
            }
        )

    return allocations


def build_theme_allocation_reason(
    item,
    target_weight_pct,
    market_risk,
    correlation_multiplier=1.0
):
    risk_text = market_risk_label_cn(market_risk)

    correlation_note = ""

    if safe_float(correlation_multiplier, 1.0) < 1.0:
        correlation_note = (
            f" 因与已有策略模块相关性较高，本轮相关性降权系数为 "
            f"{round_number(correlation_multiplier, 2)}。"
        )

    module_note = ""

    if item.get("strategy_module_decision") == "needs_validation":
        module_note = " 该策略模块仍需更多验证，因此已降低权重。"

    return (
        f"{item.get('name', '--')} 主线分 {item.get('mainline_score', '--')}，"
        f"风险调整后 {item.get('risk_adjusted_score', '--')}，"
        f"阶段为“{item.get('stage', '--')}”。"
        f"在{risk_text}下，建议主题模拟仓位约 {round_number(target_weight_pct)}%。"
        f"{module_note}{correlation_note}"
    )


# ============================================================
# 个股仓位
# ============================================================

def stock_score(item):
    item = as_dict(item)

    return safe_float(
        item.get(
            "stock_score",
            item.get("composite_score", 0.0)
        )
    )


def stock_action(item):
    return clean_text(
        as_dict(item).get("action"),
        "观察"
    )


def stock_theme_name(item):
    item = as_dict(item)

    return clean_text(
        item.get(
            "theme_name",
            item.get("major_display_name", "尚未映射")
        )
    )


def stock_base_weight_pct(item):
    score = stock_score(item)
    action = stock_action(item)

    if score < MIN_STOCK_SCORE_FOR_ALLOCATION:
        return 0.0

    if action == "模拟买入候选":
        base = 3.0

    elif action == "提前铺垫":
        base = 1.6

    elif action == "持有观察":
        base = 1.0

    else:
        return 0.0

    score_bonus = clamp(
        (score - 60.0) / 25.0,
        0.0,
        1.0
    )

    return base + score_bonus * 2.0


def stock_action_cap_pct(item):
    action = stock_action(item)

    if action == "提前铺垫":
        return MAX_PREPARE_STOCK_WEIGHT_PCT

    return MAX_SINGLE_STOCK_WEIGHT_PCT


def find_theme_allocation_for_stock(stock, theme_allocations):
    theme_name = stock_theme_name(stock)

    for item in theme_allocations:
        if item.get("theme_name") == theme_name:
            return item

    return None


def build_stock_allocations(
    actions,
    theme_allocations,
    total_equity_target_pct,
    strategy_context=None,
    correlation_context=None
):
    strategy_context = strategy_context or {}
    correlation_context = correlation_context or {}

    rows = []

    candidate_rows = (
        as_list(actions.get("buy_candidates"))
        + as_list(actions.get("prepare_candidates"))
        + as_list(actions.get("hold_candidates"))
    )

    candidate_rows.sort(
        key=lambda item: stock_score(item),
        reverse=True
    )

    theme_usage = {}
    module_usage = {}
    module_stock_count = {}
    used_modules = []

    for item in candidate_rows:
        module_id = strategy_module_id_from_item(item)

        module_multiplier = module_weight_multiplier(
            strategy_context,
            module_id
        )

        if module_multiplier <= 0:
            continue

        base_weight = stock_base_weight_pct(item) * module_multiplier

        if base_weight <= 0:
            continue

        theme_allocation = find_theme_allocation_for_stock(
            item,
            theme_allocations
        )

        theme_name = stock_theme_name(item)

        if theme_allocation:
            theme_cap = safe_float(
                theme_allocation.get("target_weight_pct")
            )
        else:
            theme_cap = min(
                4.0,
                safe_float(total_equity_target_pct) * 0.10
            )

        used_theme_weight = theme_usage.get(theme_name, 0.0)
        remaining_theme_capacity = max(0.0, theme_cap - used_theme_weight)

        if remaining_theme_capacity <= 0:
            continue

        module_cap = module_weight_cap_pct(
            strategy_context,
            module_id
        )

        corr_multiplier = module_correlation_cap_multiplier(
            correlation_context,
            module_id,
            used_modules
        )

        adjusted_module_cap = min(
            module_cap,
            HIGH_CORRELATION_MODULE_CAP_PCT if corr_multiplier < 0.70 else module_cap
        )

        remaining_module_capacity = max(
            0.0,
            adjusted_module_cap - module_usage.get(module_id, 0.0)
        )

        if remaining_module_capacity <= 0:
            continue

        if module_stock_count.get(module_id, 0) >= MAX_STOCKS_PER_THEME:
            continue

        stock_cap = stock_action_cap_pct(item)

        target_weight = min(
            base_weight,
            stock_cap,
            remaining_theme_capacity,
            remaining_module_capacity
        )

        target_weight = target_weight * corr_multiplier

        if target_weight <= 0:
            continue

        theme_usage[theme_name] = used_theme_weight + target_weight
        module_usage[module_id] = module_usage.get(module_id, 0.0) + target_weight
        module_stock_count[module_id] = module_stock_count.get(module_id, 0) + 1

        if module_id not in used_modules:
            used_modules.append(module_id)

        module = module_profile(
            strategy_context,
            module_id
        )

        rows.append(
            {
                "symbol": normalize_symbol(item.get("symbol")),
                "action": stock_action(item),
                "stock_score": round_number(stock_score(item)),
                "theme_name": theme_name,
                "subtheme_name": item.get("subtheme_name", "--"),
                "target_weight_pct": round_number(target_weight),
                "max_weight_pct": stock_cap,
                "theme_cap_pct": round_number(theme_cap),
                "strategy_module": module_id,
                "strategy_module_name": module.get("name", module_id),
                "strategy_module_decision": module.get("decision", "unknown"),
                "strategy_module_multiplier": round_number(module_multiplier, 2),
                "module_cap_pct": round_number(adjusted_module_cap),
                "correlation_cap_multiplier": round_number(corr_multiplier, 2),
                "reason": build_stock_allocation_reason(
                    item,
                    target_weight,
                    theme_cap,
                    module,
                    corr_multiplier
                ),
                "add_condition": item.get("add_condition", "--"),
                "reduce_condition": item.get("reduce_condition", "--"),
                "exit_condition": item.get("exit_condition", "--")
            }
        )

        if len(rows) >= MAX_STOCK_ALLOCATIONS:
            break

    return rows


def build_stock_allocation_reason(
    item,
    target_weight_pct,
    theme_cap_pct,
    module=None,
    correlation_multiplier=1.0
):
    module = as_dict(module)
    symbol = normalize_symbol(item.get("symbol"))

    module_note = ""

    if module.get("decision") == "needs_validation":
        module_note = " 该策略模块仍需更多验证，因此个股权重已降权。"

    correlation_note = ""

    if safe_float(correlation_multiplier, 1.0) < 1.0:
        correlation_note = (
            f" 与已有模块相关性偏高，相关性降权系数 "
            f"{round_number(correlation_multiplier, 2)}。"
        )

    return (
        f"{symbol} 动作为“{stock_action(item)}”，"
        f"个股分 {round_number(stock_score(item))}，"
        f"所属主题为 {stock_theme_name(item)}。"
        f"在主题上限 {round_number(theme_cap_pct)}% 内，"
        f"建议模拟仓位 {round_number(target_weight_pct)}%。"
        f"{module_note}{correlation_note}"
    )


# ============================================================
# 模块配置汇总
# ============================================================

def build_module_allocations(
    theme_allocations,
    stock_allocations,
    strategy_context,
    correlation_context
):
    modules = {}

    for row in theme_allocations:
        module_id = row.get("strategy_module", "UNCLASSIFIED")
        item = modules.setdefault(
            module_id,
            {
                "module_id": module_id,
                "module_name": row.get("strategy_module_name", module_id),
                "theme_weight_pct": 0.0,
                "stock_weight_pct": 0.0,
                "theme_count": 0,
                "stock_count": 0,
                "max_weight_pct": module_weight_cap_pct(strategy_context, module_id),
                "decision": module_profile(strategy_context, module_id).get("decision", "unknown"),
                "needs_validation": module_profile(strategy_context, module_id).get("needs_validation", True),
                "allowed_for_portfolio": module_profile(strategy_context, module_id).get("allowed_for_portfolio", True)
            }
        )

        item["theme_weight_pct"] += safe_float(row.get("target_weight_pct"))
        item["theme_count"] += 1

    for row in stock_allocations:
        module_id = row.get("strategy_module", "UNCLASSIFIED")
        item = modules.setdefault(
            module_id,
            {
                "module_id": module_id,
                "module_name": row.get("strategy_module_name", module_id),
                "theme_weight_pct": 0.0,
                "stock_weight_pct": 0.0,
                "theme_count": 0,
                "stock_count": 0,
                "max_weight_pct": module_weight_cap_pct(strategy_context, module_id),
                "decision": module_profile(strategy_context, module_id).get("decision", "unknown"),
                "needs_validation": module_profile(strategy_context, module_id).get("needs_validation", True),
                "allowed_for_portfolio": module_profile(strategy_context, module_id).get("allowed_for_portfolio", True)
            }
        )

        item["stock_weight_pct"] += safe_float(row.get("target_weight_pct"))
        item["stock_count"] += 1

    rows = []

    for item in modules.values():
        total = safe_float(item.get("theme_weight_pct")) + safe_float(item.get("stock_weight_pct"))

        item["theme_weight_pct"] = round_number(item.get("theme_weight_pct"))
        item["stock_weight_pct"] = round_number(item.get("stock_weight_pct"))
        item["total_weight_pct"] = round_number(total)

        item["over_module_cap"] = (
            safe_float(item.get("total_weight_pct"))
            >
            safe_float(item.get("max_weight_pct"))
        )

        rows.append(item)

    rows.sort(
        key=lambda item: item.get("total_weight_pct", 0.0),
        reverse=True
    )

    return rows


def build_correlation_controls(correlation_context, module_allocations):
    rows = []
    active_modules = [
        item.get("module_id")
        for item in module_allocations
        if safe_float(item.get("total_weight_pct")) > 0
    ]

    for pair in as_list(correlation_context.get("pairs")):
        left = pair.get("module_a")
        right = pair.get("module_b")

        if left not in active_modules or right not in active_modules:
            continue

        corr = safe_float(pair.get("correlation"))

        if abs(corr) < MEDIUM_CORRELATION_THRESHOLD:
            continue

        left_weight = next(
            (
                item.get("total_weight_pct")
                for item in module_allocations
                if item.get("module_id") == left
            ),
            0.0
        )

        right_weight = next(
            (
                item.get("total_weight_pct")
                for item in module_allocations
                if item.get("module_id") == right
            ),
            0.0
        )

        if abs(corr) >= HIGH_CORRELATION_THRESHOLD:
            action = "高相关降权"
            risk_level = "high"
        else:
            action = "相关性观察"
            risk_level = "medium"

        rows.append(
            {
                "module_a": left,
                "module_b": right,
                "correlation": round_number(corr, 4),
                "risk_level": risk_level,
                "action": action,
                "module_a_weight_pct": round_number(left_weight),
                "module_b_weight_pct": round_number(right_weight),
                "message": (
                    pair.get("message")
                    or f"{left} 与 {right} 相关性为 {round_number(corr, 4)}，组合需要避免重复暴露。"
                )
            }
        )

    rows.sort(
        key=lambda item: abs(safe_float(item.get("correlation"))),
        reverse=True
    )

    return rows


def build_allocation_quality(
    strategy_context,
    correlation_context,
    theme_allocations,
    stock_allocations,
    module_allocations,
    correlation_controls
):
    warnings = []
    score = 100.0

    if not strategy_context.get("ok"):
        warnings.append("未读取到 strategy_module_registry 最新文件，组合模块约束使用兜底逻辑。")
        score -= 15

    if not correlation_context.get("ok"):
        warnings.append("未读取到 module_correlation 最新文件，组合相关性约束使用兜底逻辑。")
        score -= 15

    needs_validation_count = sum(
        1
        for item in module_allocations
        if item.get("needs_validation")
    )

    if needs_validation_count > 0:
        warnings.append(f"{needs_validation_count} 个已分配模块仍需更多验证，仓位已降权。")
        score -= min(20, needs_validation_count * 5)

    high_corr_count = sum(
        1
        for item in correlation_controls
        if item.get("risk_level") == "high"
    )

    if high_corr_count > 0:
        warnings.append(f"存在 {high_corr_count} 组高相关策略模块，已触发相关性降权。")
        score -= min(20, high_corr_count * 6)

    if not theme_allocations:
        warnings.append("没有达到仓位分配阈值的主题主线。")
        score -= 10

    if not stock_allocations:
        warnings.append("没有足够稳定的单股模拟仓位候选。")
        score -= 8

    score = clamp(score, 0.0, 100.0)

    if score >= 80:
        quality = "high"

    elif score >= 60:
        quality = "medium"

    else:
        quality = "low"

    return {
        "quality": quality,
        "score": round_number(score),
        "warning_count": len(warnings),
        "warnings": warnings
    }


# ============================================================
# 风险控制与说明
# ============================================================

def build_risk_controls(
    market,
    market_risk,
    total_equity_target_pct,
    cash_target_pct,
    theme_allocations,
    stock_allocations,
    module_allocations=None,
    correlation_controls=None
):
    controls = []

    controls.append(
        {
            "name": "总权益仓位上限",
            "value": f"{round_number(total_equity_target_pct)}%",
            "reason": "低回撤组合优先控制总风险敞口，不因单一主线升温而满仓。"
        }
    )

    controls.append(
        {
            "name": "现金 / 防御仓位",
            "value": f"{round_number(cash_target_pct)}%",
            "reason": "保留现金用于降低回撤，并为主线回撤后的再配置保留空间。"
        }
    )

    controls.append(
        {
            "name": "单主题上限",
            "value": f"{MAX_THEME_ALLOCATION_PCT}%",
            "reason": "避免 AI、半导体、资源等相关方向高度集中导致回撤放大。"
        }
    )

    controls.append(
        {
            "name": "单股票上限",
            "value": f"{MAX_SINGLE_STOCK_WEIGHT_PCT}%",
            "reason": "单只股票不承担组合主要风险，优先让组合收益来自多主线分散。"
        }
    )

    controls.append(
        {
            "name": "单策略模块上限",
            "value": f"{DEFAULT_MAX_MODULE_WEIGHT_PCT}%",
            "reason": "组合不让单一策略模块成为唯一收益来源，避免模型失效时组合同时回撤。"
        }
    )

    if market_risk in ("defensive", "high_risk"):
        controls.append(
            {
                "name": "高波风险保护",
                "value": "已启用",
                "reason": "当前市场风险偏高，即使主线存在，也优先降低权益仓位、减少追高和拥挤交易。"
            }
        )

    if not stock_allocations:
        controls.append(
            {
                "name": "不强行买入",
                "value": "已启用",
                "reason": "当前没有足够质量的个股候选时，组合只输出主题观察仓位，不为了填仓位而买入低质量标的。"
            }
        )

    blocked_modules = [
        item
        for item in as_list(module_allocations)
        if item.get("allowed_for_portfolio") is False
    ]

    if blocked_modules:
        controls.append(
            {
                "name": "禁用模块保护",
                "value": f"{len(blocked_modules)} 个模块",
                "reason": "不允许进入组合的策略模块已被剔除，不参与本轮模拟仓位分配。"
            }
        )

    high_corr_controls = [
        item
        for item in as_list(correlation_controls)
        if item.get("risk_level") == "high"
    ]

    if high_corr_controls:
        controls.append(
            {
                "name": "高相关模块降权",
                "value": f"{len(high_corr_controls)} 组",
                "reason": "高相关策略模块代表相似收益来源，组合已降低重复暴露。"
            }
        )

    return controls


def build_rebalance_notes(
    market_risk,
    theme_allocations,
    stock_allocations,
    module_allocations=None,
    allocation_quality=None
):
    notes = []

    if not theme_allocations:
        notes.append(
            "当前没有达到仓位分配阈值的综合主线，组合建议以现金和防御观察为主。"
        )

    else:
        top_theme = theme_allocations[0]

        notes.append(
            (
                f"当前最高优先级主线为 {top_theme.get('theme_name', '--')}，"
                f"建议模拟主题仓位 {top_theme.get('target_weight_pct', 0)}%。"
            )
        )

    if stock_allocations:
        top_symbols = ", ".join(
            item.get("symbol", "--")
            for item in stock_allocations[:5]
        )

        notes.append(
            f"当前可进入模拟仓位候选的标的包括：{top_symbols}。"
        )

    else:
        notes.append(
            "当前没有足够稳定的单股模拟仓位候选，等待个股分数、事件分或主线确认改善。"
        )

    if module_allocations:
        top_modules = ", ".join(
            f"{item.get('module_id', '--')} {item.get('total_weight_pct', 0)}%"
            for item in module_allocations[:4]
        )

        notes.append(
            f"本轮组合主要收益来源模块：{top_modules}。"
        )

    if allocation_quality:
        quality = allocation_quality.get("quality", "--")
        score = allocation_quality.get("score", "--")

        notes.append(
            f"本轮组合配置质量：{quality}，质量分 {score}。"
        )

    if market_risk in ("defensive", "high_risk"):
        notes.append(
            "当前市场处于风险压制阶段，组合目标不是追求最大收益，而是降低回撤并等待更好的再配置窗口。"
        )

    else:
        notes.append(
            "当前市场风险预算允许适度配置，但仍应控制主题集中度、策略模块集中度和单股仓位。"
        )

    return notes


def build_allocation_review_plan():
    return {
        "1d": "观察主线评分、个股评分、策略模块状态和市场风险是否继续支持当前仓位建议。",
        "5d": "检查主题仓位是否贡献收益；若主线分下降、事件分衰减或模块相关性上升，应降低模拟配置。",
        "20d": "复盘组合是否实现低回撤目标，比较多模块分散组合与单一高波方向的收益 / 回撤差异。"
    }


# ============================================================
# 主入口
# ============================================================

def build_portfolio_allocation(decision_report, persist=True):
    """
    从每日决策单生成组合仓位建议。

    参数：
    - decision_report: decision_engine.py 输出的 report
    - persist: 是否写入 data/portfolio_allocation/latest.json
    """
    if not isinstance(decision_report, dict):
        return {
            "ok": False,
            "message": "decision_report 不是 dict，无法生成组合仓位建议。"
        }

    strategy_context = build_strategy_module_context()
    correlation_context = build_correlation_context()

    market = as_dict(
        decision_report.get("market", {})
    )

    mainline_decisions = as_list(
        decision_report.get("mainline_decisions")
    )

    if not mainline_decisions:
        mainline_decisions = as_list(
            as_dict(
                decision_report.get("decision_center", {})
            ).get("mainline_table_rows")
        )

    actions = as_dict(
        decision_report.get("actions", {})
    )

    market_risk = classify_market_risk(market)

    total_equity_target_pct = calculate_total_equity_target_pct(market)

    cash_target_pct = calculate_cash_target_pct(
        total_equity_target_pct,
        market_risk
    )

    theme_allocations = build_theme_allocations(
        mainline_decisions,
        total_equity_target_pct,
        market_risk,
        strategy_context,
        correlation_context
    )

    stock_allocations = build_stock_allocations(
        actions,
        theme_allocations,
        total_equity_target_pct,
        strategy_context,
        correlation_context
    )

    module_allocations = build_module_allocations(
        theme_allocations,
        stock_allocations,
        strategy_context,
        correlation_context
    )

    correlation_controls = build_correlation_controls(
        correlation_context,
        module_allocations
    )

    allocation_quality = build_allocation_quality(
        strategy_context,
        correlation_context,
        theme_allocations,
        stock_allocations,
        module_allocations,
        correlation_controls
    )

    allocated_stock_weight = sum(
        safe_float(item.get("target_weight_pct"))
        for item in stock_allocations
    )

    allocated_theme_weight = sum(
        safe_float(item.get("target_weight_pct"))
        for item in theme_allocations
    )

    unallocated_equity_pct = max(
        0.0,
        safe_float(total_equity_target_pct) - allocated_stock_weight
    )

    risk_controls = build_risk_controls(
        market,
        market_risk,
        total_equity_target_pct,
        cash_target_pct,
        theme_allocations,
        stock_allocations,
        module_allocations,
        correlation_controls
    )

    report = {
        "ok": True,
        "module": "portfolio_allocator",
        "module_version": MODULE_VERSION,
        "research_mode": RESEARCH_MODE,
        "message": "低回撤研究模拟组合仓位建议已生成",
        "generated_at": now_text(),
        "allocation_date": today_text(),
        "market_risk": market_risk,
        "market_risk_label": market_risk_label_cn(market_risk),
        "total_equity_target_pct": round_number(total_equity_target_pct),
        "cash_target_pct": round_number(cash_target_pct),
        "allocated_theme_weight_pct": round_number(allocated_theme_weight),
        "allocated_stock_weight_pct": round_number(allocated_stock_weight),
        "unallocated_equity_pct": round_number(unallocated_equity_pct),
        "theme_allocations": theme_allocations,
        "stock_allocations": stock_allocations,
        "module_allocations": module_allocations,
        "correlation_controls": correlation_controls,
        "risk_controls": risk_controls,
        "rebalance_notes": build_rebalance_notes(
            market_risk,
            theme_allocations,
            stock_allocations,
            module_allocations,
            allocation_quality
        ),
        "review_plan": build_allocation_review_plan(),
        "strategy_module_context": {
            "ok": strategy_context.get("ok"),
            "generated_at": strategy_context.get("generated_at"),
            "summary": strategy_context.get("summary"),
            "notes": strategy_context.get("notes"),
            "modules": {
                key: {
                    "module_id": value.get("module_id"),
                    "name": value.get("name"),
                    "status": value.get("status"),
                    "enabled": value.get("enabled"),
                    "allowed_for_portfolio": value.get("allowed_for_portfolio"),
                    "needs_validation": value.get("needs_validation"),
                    "decision": value.get("decision"),
                    "weight_multiplier": value.get("weight_multiplier"),
                    "max_weight_pct": value.get("max_weight_pct")
                }
                for key, value in as_dict(strategy_context.get("modules")).items()
            }
        },
        "correlation_context": {
            "ok": correlation_context.get("ok"),
            "generated_at": correlation_context.get("generated_at"),
            "pair_count": correlation_context.get("pair_count"),
            "high_correlation_pair_count": correlation_context.get("high_correlation_pair_count"),
            "medium_correlation_pair_count": correlation_context.get("medium_correlation_pair_count"),
            "notes": correlation_context.get("notes")
        },
        "allocation_quality": allocation_quality,
        "constraints": {
            "max_theme_allocation_pct": MAX_THEME_ALLOCATION_PCT,
            "max_single_stock_weight_pct": MAX_SINGLE_STOCK_WEIGHT_PCT,
            "max_prepare_stock_weight_pct": MAX_PREPARE_STOCK_WEIGHT_PCT,
            "default_max_module_weight_pct": DEFAULT_MAX_MODULE_WEIGHT_PCT,
            "high_correlation_module_cap_pct": HIGH_CORRELATION_MODULE_CAP_PCT,
            "low_drawdown_max_equity_pct": LOW_DRAWDOWN_MAX_EQUITY_PCT,
            "high_risk_max_equity_pct": HIGH_RISK_MAX_EQUITY_PCT,
            "defensive_max_equity_pct": DEFENSIVE_MAX_EQUITY_PCT
        },
        "notes": [
            "本模块只生成研究模拟仓位，不执行真实交易。",
            "低回撤优先：总权益仓位、单主题上限、单股票上限、单策略模块上限同时约束。",
            "高波动风险下，即使主线存在，也优先保留现金和再配置空间。",
            "没有高质量个股候选时，不强行买入。",
            "策略模块注册表和模块相关性结果会影响仓位分配，但不会生成真实交易指令。"
        ]
    }

    if persist:
        PORTFOLIO_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        LATEST_ALLOCATION_FILE.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

    return report


# ============================================================
# 读取最新结果
# ============================================================

def load_latest_portfolio_allocation():
    payload = read_json_file(
        LATEST_ALLOCATION_FILE
    )

    if not payload:
        return {
            "ok": False,
            "module": "portfolio_allocator",
            "module_version": MODULE_VERSION,
            "message": "尚未找到最新组合仓位建议，请先运行 build_portfolio_allocation。"
        }

    return payload


def get_public_status():
    latest = load_latest_portfolio_allocation()

    return {
        "ok": True,
        "module": "portfolio_allocator",
        "module_version": MODULE_VERSION,
        "latest_file_exists": LATEST_ALLOCATION_FILE.exists(),
        "latest_ok": latest.get("ok") is True,
        "latest_generated_at": latest.get("generated_at"),
        "theme_allocation_count": len(as_list(latest.get("theme_allocations"))),
        "stock_allocation_count": len(as_list(latest.get("stock_allocations"))),
        "module_allocation_count": len(as_list(latest.get("module_allocations"))),
        "allocation_quality": as_dict(latest.get("allocation_quality")).get("quality"),
        "message": latest.get("message", "--")
    }


# ============================================================
# 终端测试
# ============================================================

def print_portfolio_allocation_report(report):
    print(report.get("message", "--"))
    print()

    if not report.get("ok"):
        print(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            )
        )

        return

    print("=" * 72)
    print("曜衡低回撤研究模拟组合仓位建议")
    print("=" * 72)

    print(f"市场风险：{report.get('market_risk_label', '--')}")
    print(f"权益目标：{report.get('total_equity_target_pct', 0)}%")
    print(f"现金 / 防御：{report.get('cash_target_pct', 0)}%")
    print(f"配置质量：{as_dict(report.get('allocation_quality')).get('quality', '--')} / {as_dict(report.get('allocation_quality')).get('score', '--')}")
    print()

    print("主题仓位：")

    for item in report.get("theme_allocations", []):
        print(
            f"  - {item.get('theme_name', '--'):<16} | "
            f"{item.get('target_weight_pct', 0):>5}% | "
            f"{item.get('strategy_module', '--'):<24} | "
            f"{item.get('stage', '--')} | "
            f"{item.get('action', '--')}"
        )

    if not report.get("theme_allocations"):
        print("  暂无主题仓位。")

    print()
    print("个股模拟仓位：")

    for item in report.get("stock_allocations", []):
        print(
            f"  - {item.get('symbol', '--'):<6} | "
            f"{item.get('target_weight_pct', 0):>5}% | "
            f"{item.get('strategy_module', '--'):<24} | "
            f"{item.get('action', '--'):<8} | "
            f"{item.get('theme_name', '--')}"
        )

    if not report.get("stock_allocations"):
        print("  暂无个股模拟仓位。")

    print()
    print("策略模块仓位：")

    for item in report.get("module_allocations", []):
        print(
            f"  - {item.get('module_id', '--'):<24} | "
            f"{item.get('total_weight_pct', 0):>5}% | "
            f"cap {item.get('max_weight_pct', 0):>5}% | "
            f"{item.get('decision', '--')}"
        )

    if not report.get("module_allocations"):
        print("  暂无策略模块仓位。")

    print()
    print("相关性控制：")

    for item in report.get("correlation_controls", [])[:8]:
        print(
            f"  - {item.get('module_a', '--')} / {item.get('module_b', '--')} | "
            f"corr {item.get('correlation', 0)} | "
            f"{item.get('action', '--')}"
        )

    if not report.get("correlation_controls"):
        print("  暂无需要展示的相关性控制。")

    print()
    print("风控约束：")

    for item in report.get("risk_controls", []):
        print(
            f"  - {item.get('name', '--')}: {item.get('value', '--')} | {item.get('reason', '--')}"
        )

    print()
    print("组合建议已保存：")
    print(LATEST_ALLOCATION_FILE)


if __name__ == "__main__":
    try:
        import decision_engine

        decision = decision_engine.build_daily_decision_snapshot(
            window_days=30,
            limit=100
        )

        allocation = build_portfolio_allocation(
            decision,
            persist=True
        )

        print_portfolio_allocation_report(
            allocation
        )

    except Exception as exc:
        print("组合仓位模块测试失败：")
        print(repr(exc))