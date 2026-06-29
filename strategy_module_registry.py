# ============================================================
# 曜衡 AI 投研台
# strategy_module_registry.py
#
# 策略模块注册表
#
# 研究模拟用途：不执行真实交易
#
# 目标：
# 1. 把 Alpha / 主题 / 事件 / 防御 / 趋势等研究逻辑整理为“策略模块”。
# 2. 为后续组合配置提供统一输入：
#    - 每个模块的目标收益来源
#    - 适用市场环境
#    - 风险来源
#    - 数据依赖
#    - 当前状态
#    - 是否允许进入组合
# 3. 为后续 module_correlation.py、portfolio_allocator.py、
#    strategy_review.py 提供标准化策略模块清单。
#
# 当前版本：
# - 不读取实时行情
# - 不做真实回测
# - 不产生买卖指令
# - 只生成可解释的策略模块注册快照
# ============================================================


from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any


MODULE_NAME = "strategy_module_registry"

MODULE_VERSION = "1.0.0"

RESEARCH_MODE = "simulation_only"


BASE_DIR = Path(
    __file__
).resolve().parent

DATA_DIR = (
    BASE_DIR
    / "data"
)

REGISTRY_DIR = (
    DATA_DIR
    / "strategy_module_registry"
)

LATEST_REGISTRY_FILE = (
    REGISTRY_DIR
    / "strategy_module_registry_latest.json"
)


# ============================================================
# 时间工具
# ============================================================

def utc_now_iso() -> str:
    return (
        datetime.datetime.now(
            datetime.timezone.utc
        )
        .isoformat()
        .replace(
            "+00:00",
            "Z"
        )
    )


# ============================================================
# 通用工具
# ============================================================

def ensure_registry_dir() -> None:
    REGISTRY_DIR.mkdir(
        parents=
            True,
        exist_ok=
            True
    )


def safe_float(
    value: Any,
    default: float = 0.0
) -> float:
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
    value: Any,
    default: int = 0
) -> int:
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
    value: float,
    lower: float,
    upper: float
) -> float:
    return max(
        lower,
        min(
            value,
            upper
        )
    )


def write_json_file(
    path: Path,
    payload: dict[str, Any]
) -> None:
    ensure_registry_dir()

    path.write_text(
        json.dumps(
            payload,
            ensure_ascii=
                False,
            indent=
                2
        ),
        encoding=
            "utf-8"
    )


def read_json_file(
    path: Path
) -> dict[str, Any] | None:
    if not path.exists():
        return None

    try:
        return json.loads(
            path.read_text(
                encoding=
                    "utf-8"
            )
        )

    except Exception:
        return None


# ============================================================
# 策略模块定义
#
# 说明：
# - module_id：稳定 ID，后续组合相关模块引用它。
# - module_type：模块类别。
# - return_source：理论收益来源。
# - market_fit：适用环境。
# - risk_sources：主要风险。
# - input_dependencies：依赖哪些已存在模块。
# - output_role：输出给组合系统的角色。
# ============================================================

DEFAULT_STRATEGY_MODULES: list[dict[str, Any]] = [
    {
        "module_id":
            "CORE_INTERNAL_ALPHA",

        "module_name":
            "内部 Alpha 综合评分模块",

        "module_type":
            "alpha",

        "description":
            "基于曜衡自有历史研究指标、动量、趋势、波动质量和量价确认构建的内部 Alpha 评分模块。",

        "return_source":
            "通过横截面排序寻找短中期更有可能跑赢市场的股票。",

        "market_fit": [
            "趋势延续市场",
            "行业分化市场",
            "个股强弱分明市场"
        ],

        "risk_sources": [
            "历史数据覆盖不足",
            "Alpha 过拟合",
            "高波动环境下信号失真",
            "短期反转导致动量失效"
        ],

        "input_dependencies": [
            "data_quality.py",
            "internal_alpha_library.py",
            "alpha_backtest.py",
            "alpha_forward_tracker.py"
        ],

        "output_role":
            "提供股票层面的 Alpha 分数和排序，作为模拟仓位建议的重要输入。",

        "default_weight_hint":
            0.30,

        "max_weight_hint":
            0.45,

        "min_quality_score":
            60,

        "min_confidence_score":
            55,

        "requires_backtest":
            True,

        "requires_forward_test":
            True,

        "enabled_by_default":
            True
    },

    {
        "module_id":
            "THEME_MAINLINE_MOMENTUM",

        "module_name":
            "市场主线与主题动量模块",

        "module_type":
            "theme",

        "description":
            "基于大方向主题热力图、细分行业评分、代表股涨幅扩散和成交量确认，识别当前市场主线。",

        "return_source":
            "捕捉市场资金集中流入的行业和主题方向。",

        "market_fit": [
            "主题行情",
            "结构性牛市",
            "行业轮动明显市场"
        ],

        "risk_sources": [
            "主题拥挤",
            "追高风险",
            "假突破",
            "代表股覆盖不足"
        ],

        "input_dependencies": [
            "theme_universe.py",
            "theme_strength_engine.py",
            "theme_coverage_audit.py",
            "market_signal.py"
        ],

        "output_role":
            "提供主题层面的方向判断和主题仓位上限。",

        "default_weight_hint":
            0.25,

        "max_weight_hint":
            0.40,

        "min_quality_score":
            55,

        "min_confidence_score":
            55,

        "requires_backtest":
            False,

        "requires_forward_test":
            True,

        "enabled_by_default":
            True
    },

    {
        "module_id":
            "EVENT_CATALYST_DECAY",

        "module_name":
            "事件催化与衰减评分模块",

        "module_type":
            "event",

        "description":
            "将新闻、政策、业绩、产品进展和主题事件转换为可衰减、可解释、可聚合的事件分。",

        "return_source":
            "捕捉短中期由事件驱动的估值重定价和情绪修复。",

        "market_fit": [
            "事件驱动市场",
            "财报季",
            "政策催化期",
            "主题扩散早期"
        ],

        "risk_sources": [
            "新闻误判",
            "事件已被市场提前定价",
            "利好兑现后回落",
            "事件持续时间估计错误"
        ],

        "input_dependencies": [
            "event_scoring_engine.py",
            "theme_strength_engine.py",
            "decision_engine.py"
        ],

        "output_role":
            "提供主题和个股的事件加减分，用于修正主线判断与候选优先级。",

        "default_weight_hint":
            0.15,

        "max_weight_hint":
            0.25,

        "min_quality_score":
            50,

        "min_confidence_score":
            50,

        "requires_backtest":
            False,

        "requires_forward_test":
            True,

        "enabled_by_default":
            True
    },

    {
        "module_id":
            "LOW_DRAWDOWN_DEFENSIVE",

        "module_name":
            "低回撤防御配置模块",

        "module_type":
            "risk_control",

        "description":
            "在市场高波动、主线不清晰或 Alpha 可信度不足时，提高现金、防御资产或低波动方向权重。",

        "return_source":
            "通过降低回撤和减少错误暴露，提高组合长期稳定性。",

        "market_fit": [
            "高波动市场",
            "主线不清晰市场",
            "风险释放阶段",
            "Alpha 失效阶段"
        ],

        "risk_sources": [
            "过度防御导致错过行情",
            "防御资产阶段性失效",
            "市场快速反转时仓位不足"
        ],

        "input_dependencies": [
            "decision_engine.py",
            "market_signal.py",
            "simulated_portfolio.py"
        ],

        "output_role":
            "提供现金仓位、防御仓位和总权益仓位上限。",

        "default_weight_hint":
            0.20,

        "max_weight_hint":
            0.50,

        "min_quality_score":
            50,

        "min_confidence_score":
            45,

        "requires_backtest":
            False,

        "requires_forward_test":
            False,

        "enabled_by_default":
            True
    },

    {
        "module_id":
            "SHORT_TERM_REVERSAL_WATCH",

        "module_name":
            "短期反转观察模块",

        "module_type":
            "timing",

        "description":
            "观察短期过热、放量冲高回落、接近日内极值和短周期动量背离，用于降低追高风险。",

        "return_source":
            "通过改善入场时机、避免过热买入，提高模拟组合的风险收益比。",

        "market_fit": [
            "震荡市场",
            "高波动市场",
            "短线资金主导市场"
        ],

        "risk_sources": [
            "强趋势中提前降级",
            "反转信号过多导致错失主线",
            "分钟线噪声影响判断"
        ],

        "input_dependencies": [
            "market_signal.py",
            "signal_store.py",
            "realtime_decision_overlay.py"
        ],

        "output_role":
            "提供盘中增强、降级、等待刷新和模拟仓位微调建议。",

        "default_weight_hint":
            0.10,

        "max_weight_hint":
            0.20,

        "min_quality_score":
            45,

        "min_confidence_score":
            45,

        "requires_backtest":
            False,

        "requires_forward_test":
            True,

        "enabled_by_default":
            True
    },

    {
        "module_id":
            "EXTERNAL_ALPHA_RESEARCH",

        "module_name":
            "外部 Alpha 研究迁移模块",

        "module_type":
            "external_research",

        "description":
            "将 WorldQuant Brain submitted Alpha、Forum 样本和外部研究想法解释后迁移到曜衡内部 Alpha 库。",

        "return_source":
            "吸收外部高质量 Alpha 思路，并转化为可在自有数据上验证的研究资产。",

        "market_fit": [
            "长期研究积累阶段",
            "内部 Alpha 扩容阶段",
            "策略想法迁移阶段"
        ],

        "risk_sources": [
            "表达式不可迁移",
            "字段不匹配",
            "外部 Alpha 失效",
            "只在 Brain 环境有效"
        ],

        "input_dependencies": [
            "worldquantbrain.py",
            "alpha_research_bridge.py",
            "alpha_idea_library.py",
            "internal_alpha_library.py"
        ],

        "output_role":
            "提供可解释的外部 Alpha 候选，进入候选池、forward test 或内部迁移计划。",

        "default_weight_hint":
            0.10,

        "max_weight_hint":
            0.20,

        "min_quality_score":
            45,

        "min_confidence_score":
            40,

        "requires_backtest":
            True,

        "requires_forward_test":
            True,

        "enabled_by_default":
            True
    }
]


# ============================================================
# 模块评分逻辑
#
# 当前版本是注册表层面的基础评分：
# - 不使用收益率回测
# - 不伪造表现
# - 只根据模块定义、数据依赖、是否启用、是否需要验证给出初始状态
#
# 后续 strategy_review.py 会用真实 forward test / backtest / 组合表现
# 覆盖这些初始分。
# ============================================================

def evaluate_module_initial_state(
    module: dict[str, Any]
) -> dict[str, Any]:
    enabled = bool(
        module.get(
            "enabled_by_default",
            True
        )
    )

    requires_backtest = bool(
        module.get(
            "requires_backtest",
            False
        )
    )

    requires_forward_test = bool(
        module.get(
            "requires_forward_test",
            False
        )
    )

    default_weight = safe_float(
        module.get(
            "default_weight_hint",
            0.0
        )
    )

    max_weight = safe_float(
        module.get(
            "max_weight_hint",
            0.0
        )
    )

    base_score = 50.0

    if enabled:
        base_score += 10.0

    if default_weight > 0:
        base_score += min(
            10.0,
            default_weight
            *
            20.0
        )

    if requires_backtest:
        base_score -= 5.0

    if requires_forward_test:
        base_score -= 3.0

    if max_weight >= 0.40:
        base_score += 2.0

    quality_score = round(
        clamp(
            base_score,
            0.0,
            100.0
        ),
        2
    )

    confidence_score = quality_score

    if requires_backtest:
        confidence_score -= 8.0

    if requires_forward_test:
        confidence_score -= 5.0

    confidence_score = round(
        clamp(
            confidence_score,
            0.0,
            100.0
        ),
        2
    )

    min_quality_score = safe_float(
        module.get(
            "min_quality_score",
            50
        )
    )

    min_confidence_score = safe_float(
        module.get(
            "min_confidence_score",
            50
        )
    )

    allowed_for_portfolio = (
        enabled
        and
        quality_score >= min_quality_score
        and
        confidence_score >= min_confidence_score
    )

    if not enabled:
        review_status = "disabled"

        suggested_action = "暂不启用"

    elif allowed_for_portfolio:
        if requires_backtest or requires_forward_test:
            review_status = "watch_and_validate"

            suggested_action = "允许低权重进入模拟组合，并继续 forward test / 回测验证"

        else:
            review_status = "usable"

            suggested_action = "可作为组合风控或仓位约束模块使用"

    else:
        review_status = "needs_validation"

        suggested_action = "暂不进入组合主权重，先补充数据、回测或 forward test"

    return {
        "enabled":
            enabled,

        "quality_score":
            quality_score,

        "confidence_score":
            confidence_score,

        "allowed_for_portfolio":
            allowed_for_portfolio,

        "review_status":
            review_status,

        "suggested_action":
            suggested_action,

        "needs_backtest":
            requires_backtest,

        "needs_forward_test":
            requires_forward_test
    }


def enrich_strategy_module(
    module: dict[str, Any]
) -> dict[str, Any]:
    state = (
        evaluate_module_initial_state(
            module
        )
    )

    return {
        **module,

        "research_mode":
            RESEARCH_MODE,

        "state":
            state,

        "portfolio_constraints": {
            "default_weight_hint":
                safe_float(
                    module.get(
                        "default_weight_hint",
                        0.0
                    )
                ),

            "max_weight_hint":
                safe_float(
                    module.get(
                        "max_weight_hint",
                        0.0
                    )
                ),

            "allowed_for_portfolio":
                state.get(
                    "allowed_for_portfolio",
                    False
                )
        }
    }


# ============================================================
# 汇总统计
# ============================================================

def build_summary(
    modules: list[dict[str, Any]]
) -> dict[str, Any]:
    module_count = len(
        modules
    )

    enabled_count = sum(
        1
        for item in modules
        if item.get(
            "state",
            {}
        ).get(
            "enabled"
        )
        is True
    )

    allowed_for_portfolio_count = sum(
        1
        for item in modules
        if item.get(
            "state",
            {}
        ).get(
            "allowed_for_portfolio"
        )
        is True
    )

    needs_backtest_count = sum(
        1
        for item in modules
        if item.get(
            "state",
            {}
        ).get(
            "needs_backtest"
        )
        is True
    )

    needs_forward_test_count = sum(
        1
        for item in modules
        if item.get(
            "state",
            {}
        ).get(
            "needs_forward_test"
        )
        is True
    )

    type_counts: dict[str, int] = {}

    status_counts: dict[str, int] = {}

    total_default_weight = 0.0

    total_max_weight = 0.0

    for item in modules:
        module_type = str(
            item.get(
                "module_type",
                "unknown"
            )
        )

        type_counts[
            module_type
        ] = (
            type_counts.get(
                module_type,
                0
            )
            +
            1
        )

        review_status = str(
            item.get(
                "state",
                {}
            ).get(
                "review_status",
                "unknown"
            )
        )

        status_counts[
            review_status
        ] = (
            status_counts.get(
                review_status,
                0
            )
            +
            1
        )

        constraints = item.get(
            "portfolio_constraints",
            {}
        )

        total_default_weight += safe_float(
            constraints.get(
                "default_weight_hint",
                0.0
            )
        )

        total_max_weight += safe_float(
            constraints.get(
                "max_weight_hint",
                0.0
            )
        )

    return {
        "module_count":
            module_count,

        "enabled_count":
            enabled_count,

        "allowed_for_portfolio_count":
            allowed_for_portfolio_count,

        "needs_backtest_count":
            needs_backtest_count,

        "needs_forward_test_count":
            needs_forward_test_count,

        "type_counts":
            type_counts,

        "status_counts":
            status_counts,

        "total_default_weight_hint":
            round(
                total_default_weight,
                4
            ),

        "total_max_weight_hint":
            round(
                total_max_weight,
                4
            ),

        "note": (
            "当前权重只是策略模块注册表中的初始参考值，"
            "不是最终组合仓位。后续 portfolio_allocator.py 会根据市场风险、"
            "相关性、forward test 和回测结果重新约束。"
        )
    }


# ============================================================
# 公开 API 函数
# ============================================================

def build_strategy_module_registry_snapshot(
    write_file: bool = True
) -> dict[str, Any]:
    generated_at = (
        utc_now_iso()
    )

    modules = [
        enrich_strategy_module(
            module
        )
        for module in DEFAULT_STRATEGY_MODULES
    ]

    summary = (
        build_summary(
            modules
        )
    )

    payload = {
        "ok":
            True,

        "module":
            MODULE_NAME,

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "generated_at":
            generated_at,

        "message":
            "策略模块注册表已生成",

        "summary":
            summary,

        "strategy_modules":
            modules,

        "next_steps": [
            "接入 main.py API，提供 /api/strategy-modules/latest 与 /api/strategy-modules/refresh。",
            "新增 module_correlation.py，根据模块收益序列或代理信号估算模块相关性。",
            "升级 portfolio_allocator.py，根据模块质量、相关性、市场风险和最大回撤约束分配模拟权重。",
            "新增 strategy_review.py，定期判断模块继续使用、降权、优化或放弃。"
        ]
    }

    if write_file:
        write_json_file(
            LATEST_REGISTRY_FILE,
            payload
        )

    return payload


def get_strategy_module_registry_latest() -> dict[str, Any]:
    payload = (
        read_json_file(
            LATEST_REGISTRY_FILE
        )
    )

    if payload is not None:
        return {
            "ok":
                True,

            "module":
                MODULE_NAME,

            "module_version":
                MODULE_VERSION,

            "research_mode":
                RESEARCH_MODE,

            "message":
                "最近一次策略模块注册表读取成功",

            "from_cache":
                True,

            "latest_file_exists":
                True,

            "latest_file":
                str(
                    LATEST_REGISTRY_FILE
                ),

            "registry":
                payload,

            "summary":
                payload.get(
                    "summary",
                    {}
                )
        }

    return {
        "ok":
            False,

        "module":
            MODULE_NAME,

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            "尚未生成策略模块注册表",

        "from_cache":
            False,

        "latest_file_exists":
            False,

        "latest_file":
            str(
                LATEST_REGISTRY_FILE
            ),

        "registry":
            None,

        "summary":
            {}
    }


def refresh_strategy_module_registry() -> dict[str, Any]:
    registry = (
        build_strategy_module_registry_snapshot(
            write_file=
                True
        )
    )

    return {
        "ok":
            bool(
                registry.get(
                    "ok",
                    False
                )
            ),

        "module":
            MODULE_NAME,

        "module_version":
            MODULE_VERSION,

        "research_mode":
            RESEARCH_MODE,

        "message":
            registry.get(
                "message",
                "策略模块注册表已刷新"
            ),

        "from_cache":
            False,

        "latest_file_exists":
            LATEST_REGISTRY_FILE.exists(),

        "latest_file":
            str(
                LATEST_REGISTRY_FILE
            ),

        "registry":
            registry,

        "summary":
            registry.get(
                "summary",
                {}
            )
    }


def get_strategy_modules_for_portfolio() -> list[dict[str, Any]]:
    latest = (
        get_strategy_module_registry_latest()
    )

    registry = (
        latest.get(
            "registry"
        )
        or
        {}
    )

    modules = registry.get(
        "strategy_modules",
        []
    )

    if not isinstance(
        modules,
        list
    ):
        return []

    return [
        item
        for item in modules
        if item.get(
            "state",
            {}
        ).get(
            "allowed_for_portfolio"
        )
        is True
    ]


def get_strategy_module_by_id(
    module_id: str
) -> dict[str, Any] | None:
    clean_module_id = (
        str(
            module_id
            or
            ""
        )
        .strip()
        .upper()
    )

    latest = (
        get_strategy_module_registry_latest()
    )

    registry = (
        latest.get(
            "registry"
        )
        or
        {}
    )

    modules = registry.get(
        "strategy_modules",
        []
    )

    if not isinstance(
        modules,
        list
    ):
        return None

    for item in modules:
        if (
            str(
                item.get(
                    "module_id",
                    ""
                )
            )
            .strip()
            .upper()
            ==
            clean_module_id
        ):
            return item

    return None


# ============================================================
# 命令行测试
# ============================================================

if __name__ == "__main__":
    result = (
        refresh_strategy_module_registry()
    )

    print(
        json.dumps(
            {
                "ok":
                    result.get(
                        "ok"
                    ),

                "module":
                    result.get(
                        "module"
                    ),

                "module_version":
                    result.get(
                        "module_version"
                    ),

                "latest_file_exists":
                    result.get(
                        "latest_file_exists"
                    ),

                "summary":
                    result.get(
                        "summary"
                    )
            },
            ensure_ascii=
                False,
            indent=
                2
        )
    )