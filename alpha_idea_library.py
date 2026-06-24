"""
曜衡投研台 - Alpha 候选思路库

目标：
1. 建立统一 Alpha Idea Pool，解决“现在缺 Alpha”的问题。
2. 把曜衡内部 Alpha、WorldQuant Brain submitted Alpha、Alpha bridge、公开常见 Alpha 思路统一管理。
3. 不直接影响仓位，不直接进入决策中心。
4. 每个 Alpha 都必须带有状态：idea_only / data_ready / needs_more_history / external_only / backtested / forward_testing / approved / rejected。
5. 后续 alpha_backtest.py、alpha_forward_tracker.py、strategy_module_registry.py 都从这里读取候选 Alpha。

设计原则：
- 研究模拟使用，不执行真实交易。
- 当前模块只负责“候选池与状态管理”，不做回测。
- 只读读取 data_quality.py 与 internal_alpha_library.py 的输出。
- 不依赖 pandas，避免增加 Railway 依赖。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


MODULE_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

ALPHA_IDEA_DIR = DATA_DIR / "alpha_idea_library"
LATEST_ALPHA_IDEA_FILE = ALPHA_IDEA_DIR / "alpha_idea_library_latest.json"

DATA_QUALITY_FILE = DATA_DIR / "data_quality" / "data_quality_latest.json"
INTERNAL_ALPHA_LIBRARY_FILE = DATA_DIR / "internal_alpha_library" / "internal_alpha_library_latest.json"
ALPHA_RESEARCH_BRIDGE_FILE = DATA_DIR / "alpha_research" / "alpha_research_bridge_latest.json"
WORLDQUANT_BRAIN_ALPHA_FILE = DATA_DIR / "alpha_research" / "worldquant_brain_alphas_latest.json"


ALPHA_STATUS_IDEA_ONLY = "idea_only"
ALPHA_STATUS_DATA_READY = "data_ready"
ALPHA_STATUS_NEEDS_MORE_HISTORY = "needs_more_history"
ALPHA_STATUS_EXTERNAL_ONLY = "external_only"
ALPHA_STATUS_BACKTESTED = "backtested"
ALPHA_STATUS_FORWARD_TESTING = "forward_testing"
ALPHA_STATUS_APPROVED = "approved"
ALPHA_STATUS_REJECTED = "rejected"


@dataclass
class AlphaIdea:
    alpha_id: str
    name: str
    source: str
    category: str
    strategy_module: str
    description: str
    formula_hint: str
    data_required: List[str]
    current_data_availability: str
    status: str
    expected_holding_period: str
    expected_edge: str
    where_it_works: str
    failure_modes: List[str]
    risk_notes: List[str]
    can_compute_now: bool
    needs_more_history: bool
    needs_external_data: bool
    can_backtest_now: bool
    can_forward_test_now: bool
    priority: int
    tags: List[str] = field(default_factory=list)
    migration_plan: List[str] = field(default_factory=list)
    source_alpha_id: Optional[str] = None
    expression: Optional[str] = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_output_dir() -> None:
    ALPHA_IDEA_DIR.mkdir(parents=True, exist_ok=True)


def read_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}

    if isinstance(payload, dict):
        return payload

    return {}


def as_array(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def clean_text(value: Any, fallback: str = "--") -> str:
    if value is None:
        return fallback

    text = str(value).strip()

    if not text:
        return fallback

    return text


def normalize_alpha_id(value: Any, prefix: str = "ALPHA") -> str:
    text = clean_text(value, "")

    if not text:
        return prefix

    allowed = []

    for char in text.upper():
        if char.isalnum() or char in {"_", "-", "."}:
            allowed.append(char)

    clean = "".join(allowed).strip("._-")

    if not clean:
        return prefix

    return clean[:64]


def data_quality_summary() -> Dict[str, Any]:
    payload = read_json_file(DATA_QUALITY_FILE)
    return payload.get("summary", {}) if isinstance(payload.get("summary"), dict) else {}


def infer_data_environment() -> Dict[str, Any]:
    summary = data_quality_summary()

    symbol_count = int(summary.get("symbol_count", 0) or 0)
    alpha_scoring_ready_count = int(summary.get("alpha_scoring_ready_count", 0) or 0)
    backtest_ready_count = int(summary.get("backtest_ready_count", 0) or 0)
    average_coverage_ratio = float(summary.get("average_coverage_ratio", 0) or 0)

    return {
        "symbol_count": symbol_count,
        "alpha_scoring_ready_count": alpha_scoring_ready_count,
        "backtest_ready_count": backtest_ready_count,
        "average_coverage_ratio": average_coverage_ratio,
        "has_price_volume_data": alpha_scoring_ready_count > 0,
        "has_backtest_ready_data": backtest_ready_count > 0,
        "has_enough_history_for_strict_backtest": backtest_ready_count >= 20,
    }


def decide_status_for_data_requirements(
    data_required: List[str],
    env: Dict[str, Any],
    source: str,
) -> Dict[str, Any]:
    required = {item.lower() for item in data_required}

    has_price_volume_data = bool(env.get("has_price_volume_data"))
    has_backtest_ready_data = bool(env.get("has_backtest_ready_data"))

    price_volume_fields = {
        "price",
        "close",
        "open",
        "high",
        "low",
        "volume",
        "returns",
        "momentum",
        "volatility",
        "drawdown",
        "theme_mapping",
        "sector_mapping",
    }

    external_fields = {
        "fundamentals",
        "roe",
        "debt",
        "cash_flow",
        "earnings",
        "analyst_estimates",
        "news",
        "event_score",
        "options",
        "short_interest",
        "institutional_flow",
    }

    requires_external = bool(required & external_fields)
    only_price_volume = required.issubset(price_volume_fields)

    if source in {"worldquant_brain", "worldquant_brain_submitted", "worldquant_forum"}:
        return {
            "current_data_availability": "外部 Alpha 思路，需要迁移到曜衡数据环境",
            "status": ALPHA_STATUS_EXTERNAL_ONLY,
            "can_compute_now": False,
            "needs_more_history": True,
            "needs_external_data": requires_external,
            "can_backtest_now": False,
            "can_forward_test_now": False,
        }

    if requires_external and not only_price_volume:
        return {
            "current_data_availability": "需要外部数据源，当前仅可作为 Alpha 思路",
            "status": ALPHA_STATUS_IDEA_ONLY,
            "can_compute_now": False,
            "needs_more_history": True,
            "needs_external_data": True,
            "can_backtest_now": False,
            "can_forward_test_now": False,
        }

    if only_price_volume and has_backtest_ready_data:
        return {
            "current_data_availability": "当前价格/成交量数据可用于回测",
            "status": ALPHA_STATUS_DATA_READY,
            "can_compute_now": True,
            "needs_more_history": False,
            "needs_external_data": False,
            "can_backtest_now": True,
            "can_forward_test_now": True,
        }

    if only_price_volume and has_price_volume_data:
        return {
            "current_data_availability": "当前可做短期评分，但严格回测需要更多历史覆盖",
            "status": ALPHA_STATUS_NEEDS_MORE_HISTORY,
            "can_compute_now": True,
            "needs_more_history": True,
            "needs_external_data": False,
            "can_backtest_now": False,
            "can_forward_test_now": True,
        }

    return {
        "current_data_availability": "当前数据不足，暂作为想法保留",
        "status": ALPHA_STATUS_IDEA_ONLY,
        "can_compute_now": False,
        "needs_more_history": True,
        "needs_external_data": False,
        "can_backtest_now": False,
        "can_forward_test_now": False,
    }


def make_alpha_idea(
    alpha_id: str,
    name: str,
    source: str,
    category: str,
    strategy_module: str,
    description: str,
    formula_hint: str,
    data_required: List[str],
    expected_holding_period: str,
    expected_edge: str,
    where_it_works: str,
    failure_modes: List[str],
    risk_notes: List[str],
    priority: int,
    tags: Optional[List[str]] = None,
    migration_plan: Optional[List[str]] = None,
    source_alpha_id: Optional[str] = None,
    expression: Optional[str] = None,
    env: Optional[Dict[str, Any]] = None,
) -> AlphaIdea:
    current_env = env or infer_data_environment()

    status_info = decide_status_for_data_requirements(
        data_required=data_required,
        env=current_env,
        source=source,
    )

    return AlphaIdea(
        alpha_id=normalize_alpha_id(alpha_id),
        name=name,
        source=source,
        category=category,
        strategy_module=strategy_module,
        description=description,
        formula_hint=formula_hint,
        data_required=data_required,
        current_data_availability=status_info["current_data_availability"],
        status=status_info["status"],
        expected_holding_period=expected_holding_period,
        expected_edge=expected_edge,
        where_it_works=where_it_works,
        failure_modes=failure_modes,
        risk_notes=risk_notes,
        can_compute_now=bool(status_info["can_compute_now"]),
        needs_more_history=bool(status_info["needs_more_history"]),
        needs_external_data=bool(status_info["needs_external_data"]),
        can_backtest_now=bool(status_info["can_backtest_now"]),
        can_forward_test_now=bool(status_info["can_forward_test_now"]),
        priority=priority,
        tags=tags or [],
        migration_plan=migration_plan or [],
        source_alpha_id=source_alpha_id,
        expression=expression,
    )


def build_public_alpha_templates(env: Dict[str, Any]) -> List[AlphaIdea]:
    templates: List[AlphaIdea] = []

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_MOMENTUM_20D",
            name="20日价格动量",
            source="public_factor_template",
            category="动量",
            strategy_module="趋势增强模块",
            description="过去约一个月走势更强的股票，短期内可能继续保持相对强势。",
            formula_hint="rank(return_20d)",
            data_required=["price", "close", "returns", "momentum"],
            expected_holding_period="5-20 trading days",
            expected_edge="捕捉趋势延续与资金惯性。",
            where_it_works="风险偏好上升、主题扩散、市场趋势较顺时。",
            failure_modes=["震荡市场容易反复打脸", "高拥挤趋势反转时回撤较大"],
            risk_notes=["容易和 Beta / Theme 收益混在一起", "需要行业内相对排名降低风格暴露"],
            priority=90,
            tags=["price", "momentum", "trend"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_MOMENTUM_60D",
            name="60日中期动量",
            source="public_factor_template",
            category="动量",
            strategy_module="趋势增强模块",
            description="用更长窗口识别中期趋势，避免只追逐单日噪音。",
            formula_hint="rank(return_60d)",
            data_required=["price", "close", "returns", "momentum"],
            expected_holding_period="20-60 trading days",
            expected_edge="捕捉中期趋势与机构资金持仓惯性。",
            where_it_works="趋势型市场、主线行业延续期。",
            failure_modes=["趋势反转滞后", "极端行情后容易追高"],
            risk_notes=["需要与回撤和波动率过滤结合"],
            priority=88,
            tags=["price", "momentum", "medium_term"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_SHORT_TERM_REVERSAL_5D",
            name="5日短期反转",
            source="public_factor_template",
            category="反转",
            strategy_module="短期反转模块",
            description="短期跌幅过大但基本趋势未破坏的股票，可能出现均值修复。",
            formula_hint="-rank(return_5d)",
            data_required=["price", "close", "returns"],
            expected_holding_period="1-10 trading days",
            expected_edge="捕捉短期过度反应后的均值回归。",
            where_it_works="震荡市场、非系统性下跌、主题尚未破坏时。",
            failure_modes=["趋势下跌中会接飞刀", "财报或事件利空后反转可能失效"],
            risk_notes=["必须结合风险标签和止损条件"],
            priority=80,
            tags=["price", "reversal", "short_term"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_VOLUME_CONFIRMATION",
            name="上涨放量确认",
            source="public_factor_template",
            category="量价",
            strategy_module="量价确认模块",
            description="上涨同时成交量放大，说明价格变化更可能有资金确认。",
            formula_hint="rank(return_10d * volume_ratio_20d)",
            data_required=["price", "close", "volume", "returns"],
            expected_holding_period="5-20 trading days",
            expected_edge="过滤无量反弹，强调资金参与度。",
            where_it_works="突破、主题升温、财报后趋势确认阶段。",
            failure_modes=["高位放量可能是出货", "低流动性股票容易产生假信号"],
            risk_notes=["需要流动性过滤和高位拥挤度过滤"],
            priority=86,
            tags=["volume", "price_volume", "confirmation"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_BREAKOUT_VOLUME",
            name="突破放量 Alpha",
            source="public_factor_template",
            category="量价",
            strategy_module="量价确认模块",
            description="价格突破近期高点且成交量同步放大，说明趋势可能从整理转为扩散。",
            formula_hint="breakout_20d * volume_ratio_20d",
            data_required=["price", "high", "close", "volume"],
            expected_holding_period="5-30 trading days",
            expected_edge="捕捉横盘后的资金突破。",
            where_it_works="主题扩散初期、龙头带动二线补涨时。",
            failure_modes=["假突破", "大盘风险偏好下降时失败率升高"],
            risk_notes=["需要结合市场 Beta 和主题分"],
            priority=84,
            tags=["breakout", "volume", "trend"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_LOW_VOL_QUALITY",
            name="低波质量 Alpha",
            source="public_factor_template",
            category="风险质量",
            strategy_module="低波质量模块",
            description="偏低波动、低回撤且趋势不差的股票，通常更适合低回撤组合。",
            formula_hint="rank(-volatility_60d - drawdown_60d + return_60d)",
            data_required=["price", "close", "returns", "volatility", "drawdown"],
            expected_holding_period="20-90 trading days",
            expected_edge="用更低波动获得更稳定的风险调整收益。",
            where_it_works="高波震荡、组合需要防守、风险预算收缩时。",
            failure_modes=["强牛市可能跑输高 Beta", "极端风格切换时收益较慢"],
            risk_notes=["适合作为组合稳定器，不适合单独追高收益"],
            priority=92,
            tags=["low_vol", "quality", "drawdown"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_DRAWDOWN_RECOVERY",
            name="回撤修复 Alpha",
            source="public_factor_template",
            category="风险质量",
            strategy_module="低波质量模块",
            description="经历可控回撤后快速修复的股票，说明买盘承接较强。",
            formula_hint="rank(recovery_from_drawdown_20d)",
            data_required=["price", "close", "drawdown", "returns"],
            expected_holding_period="5-30 trading days",
            expected_edge="识别回撤后仍被资金买回的标的。",
            where_it_works="主线震荡洗盘后、风险偏好重新改善时。",
            failure_modes=["下跌趋势中假修复", "低流动性价格跳动误导"],
            risk_notes=["需要成交量确认"],
            priority=78,
            tags=["drawdown", "recovery", "risk"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_RELATIVE_STRENGTH_IN_THEME",
            name="主题内相对强度",
            source="public_factor_template",
            category="主题相对强度",
            strategy_module="主题主线模块",
            description="在同一主题或细分产业链中，优先选择相对同组更强的股票。",
            formula_hint="rank_within_theme(return_20d)",
            data_required=["price", "close", "returns", "theme_mapping"],
            expected_holding_period="5-30 trading days",
            expected_edge="减少市场和行业 Beta 干扰，寻找主题内部赢家。",
            where_it_works="主题明确、板块内部分化明显时。",
            failure_modes=["主题分类错误会误导排名", "主线退潮时强者也可能补跌"],
            risk_notes=["需要和主题热力图联动"],
            priority=94,
            tags=["theme", "relative_strength", "cross_section"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_SECTOR_RELATIVE_STRENGTH",
            name="行业相对强度",
            source="public_factor_template",
            category="主题相对强度",
            strategy_module="主题主线模块",
            description="识别相对大盘更强的行业或主题，作为个股选择的上层过滤。",
            formula_hint="sector_return_20d - spy_return_20d",
            data_required=["price", "close", "returns", "sector_mapping"],
            expected_holding_period="20-60 trading days",
            expected_edge="从资金轮动中识别强势行业。",
            where_it_works="行业轮动清晰、市场风险偏好中性或上升时。",
            failure_modes=["行业 ETF 映射不足", "少数龙头过强导致板块虚强"],
            risk_notes=["需要扩散度和成交额占比确认"],
            priority=89,
            tags=["sector", "relative_strength", "theme"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_TREND_ALIGNMENT",
            name="短中期趋势一致性",
            source="public_factor_template",
            category="趋势",
            strategy_module="趋势增强模块",
            description="短期和中期趋势方向一致时，信号可靠性更高。",
            formula_hint="sign(return_10d) == sign(return_60d)",
            data_required=["price", "close", "returns", "momentum"],
            expected_holding_period="10-40 trading days",
            expected_edge="减少逆势交易，提高趋势信号稳定性。",
            where_it_works="趋势延续期、主题主线中段。",
            failure_modes=["震荡横盘中信号频繁切换", "突然反转时滞后"],
            risk_notes=["需要与波动率质量配合"],
            priority=85,
            tags=["trend", "alignment", "momentum"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_EARNINGS_SURPRISE",
            name="财报超预期 Alpha",
            source="public_factor_template",
            category="事件",
            strategy_module="事件驱动模块",
            description="财报明显超预期且后续价格确认时，可能产生一段持续超额收益。",
            formula_hint="earnings_surprise_score + post_earnings_momentum",
            data_required=["earnings", "analyst_estimates", "price", "volume"],
            expected_holding_period="5-60 trading days",
            expected_edge="捕捉盈利预期修正和机构重估。",
            where_it_works="财报季、成长股盈利兑现、行业景气上行时。",
            failure_modes=["利好已提前反映", "指引不佳导致冲高回落"],
            risk_notes=["当前需要外部财报和预期数据源"],
            priority=82,
            tags=["event", "earnings", "fundamental"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_NEWS_EVENT_SCORE",
            name="资讯事件分 Alpha",
            source="public_factor_template",
            category="事件",
            strategy_module="事件驱动模块",
            description="将近 7 天资讯转化为行业/主题/个股事件分，识别基本面催化。",
            formula_hint="decayed_event_score_7d",
            data_required=["news", "event_score", "theme_mapping"],
            expected_holding_period="1-20 trading days",
            expected_edge="捕捉信息催化、政策变化、订单和产业链事件。",
            where_it_works="事件驱动市场、主题早期升温、政策催化时。",
            failure_modes=["新闻噪音高", "利好已反映", "情绪反转快"],
            risk_notes=["需要资讯源和事件评分校准"],
            priority=87,
            tags=["event", "news", "theme"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_CROWDING_REVERSAL",
            name="拥挤度反向保护",
            source="public_factor_template",
            category="拥挤度",
            strategy_module="拥挤度保护模块",
            description="当涨幅、成交额占比、相关性和利好钝化同时过高时，降低追涨权重。",
            formula_hint="-crowding_score",
            data_required=["price", "volume", "returns", "theme_mapping"],
            expected_holding_period="1-20 trading days",
            expected_edge="避免在极致拥挤阶段追高。",
            where_it_works="主线后期、成交额高度集中、波动率升高时。",
            failure_modes=["强趋势中可能过早降权", "拥挤不一定马上反转"],
            risk_notes=["更适合作为风控扣分，不适合作为纯做空信号"],
            priority=91,
            tags=["crowding", "risk_control", "theme"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_LIQUIDITY_FILTER",
            name="流动性质量过滤",
            source="public_factor_template",
            category="执行",
            strategy_module="执行质量模块",
            description="优先选择成交量稳定、价差风险较低、历史数据更完整的股票。",
            formula_hint="liquidity_score",
            data_required=["price", "volume"],
            expected_holding_period="all",
            expected_edge="降低滑点和异常数据造成的假收益。",
            where_it_works="所有策略模块的基础过滤条件。",
            failure_modes=["可能排除部分小盘爆发机会"],
            risk_notes=["应作为过滤器而不是收益 Alpha"],
            priority=75,
            tags=["liquidity", "execution", "filter"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_BETA_ADJUSTED_MOMENTUM",
            name="Beta 调整后动量",
            source="public_factor_template",
            category="动量",
            strategy_module="趋势增强模块",
            description="扣除 SPY/QQQ 共同涨跌后，寻找仍然强势的股票。",
            formula_hint="return_20d - beta_to_spy * spy_return_20d",
            data_required=["price", "close", "returns"],
            expected_holding_period="5-30 trading days",
            expected_edge="区分真正个股强势和单纯 Beta 跟涨。",
            where_it_works="指数上涨但个股分化明显时。",
            failure_modes=["Beta 估计不稳定", "历史窗口太短时噪音较大"],
            risk_notes=["需要足够历史覆盖才能估计 Beta"],
            priority=93,
            tags=["beta_adjusted", "momentum", "cross_section"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_DEFENSIVE_STABILITY",
            name="防御稳定性 Alpha",
            source="public_factor_template",
            category="防御",
            strategy_module="防御现金模块",
            description="在市场风险升高时，优先选择低波、低回撤、相对抗跌的股票或保留现金。",
            formula_hint="rank(-drawdown_60d - volatility_60d + relative_return_in_down_days)",
            data_required=["price", "close", "returns", "volatility", "drawdown"],
            expected_holding_period="20-90 trading days",
            expected_edge="降低组合回撤，提高防御状态下的稳定性。",
            where_it_works="高波风险、市场风险偏好下降、防御模式。",
            failure_modes=["强牛市中跑输进攻资产"],
            risk_notes=["主要服务组合防守，不追求最高收益"],
            priority=90,
            tags=["defensive", "low_drawdown", "risk"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_GAP_FOLLOW_THROUGH",
            name="跳空延续确认",
            source="public_factor_template",
            category="量价",
            strategy_module="量价确认模块",
            description="重大消息后跳空上涨，若盘中承接和成交量确认，后续可能有延续。",
            formula_hint="gap_up * intraday_hold_strength * volume_ratio",
            data_required=["open", "close", "high", "low", "volume"],
            expected_holding_period="1-10 trading days",
            expected_edge="捕捉消息后资金继续买入。",
            where_it_works="财报、订单、政策、产业链催化后。",
            failure_modes=["高开低走", "消息兑现后卖出"],
            risk_notes=["必须结合盘中决策和风险控制"],
            priority=74,
            tags=["gap", "event", "volume"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_INTRADAY_STRENGTH",
            name="盘中强度 Alpha",
            source="public_factor_template",
            category="盘中",
            strategy_module="盘中执行模块",
            description="同一日内价格靠近高位、短周期动量强、成交量确认时，提高盘中确认分。",
            formula_hint="position_in_range + short_momentum + volume_ratio",
            data_required=["price", "high", "low", "close", "volume"],
            expected_holding_period="intraday to 5 days",
            expected_edge="辅助盘中决策叠加层判断是否增强或降级。",
            where_it_works="日级候选已经存在，盘中需要确认时。",
            failure_modes=["盘中噪音大", "尾盘反转"],
            risk_notes=["只能做仓位微调，不能替代日级决策"],
            priority=76,
            tags=["intraday", "execution", "confirmation"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_QUALITY_FUNDAMENTAL",
            name="基本面质量 Alpha",
            source="public_factor_template",
            category="基本面质量",
            strategy_module="低波质量模块",
            description="高盈利质量、低杠杆、现金流稳定的公司，长期风险调整收益可能更好。",
            formula_hint="roe + cash_flow_quality - leverage",
            data_required=["fundamentals", "roe", "debt", "cash_flow"],
            expected_holding_period="60-250 trading days",
            expected_edge="捕捉长期质量溢价。",
            where_it_works="中长期配置、防御与质量风格占优时。",
            failure_modes=["高成长牛市中短期跑输", "财务数据滞后"],
            risk_notes=["当前需要基本面数据源"],
            priority=83,
            tags=["fundamental", "quality", "long_term"],
            env=env,
        )
    )

    templates.append(
        make_alpha_idea(
            alpha_id="PUBLIC_VALUE_YIELD",
            name="价值 / 股息 Alpha",
            source="public_factor_template",
            category="价值",
            strategy_module="防御现金模块",
            description="低估值、高股息或高盈利收益率股票，在风险偏好下降时可能提供防御收益。",
            formula_hint="earnings_yield + dividend_yield",
            data_required=["fundamentals", "earnings", "cash_flow"],
            expected_holding_period="60-250 trading days",
            expected_edge="捕捉价值和股息风格溢价。",
            where_it_works="利率稳定、风险偏好下降、防御风格占优时。",
            failure_modes=["成长股主导市场时跑输", "价值陷阱"],
            risk_notes=["当前需要基本面和股息数据源"],
            priority=77,
            tags=["value", "yield", "fundamental"],
            env=env,
        )
    )

    return templates


def external_bridge_rows() -> List[Dict[str, Any]]:
    payload = read_json_file(ALPHA_RESEARCH_BRIDGE_FILE)

    rows = as_array(payload.get("rows"))
    if rows:
        return [row for row in rows if isinstance(row, dict)]

    rows = as_array(payload.get("alpha_research_rows"))
    if rows:
        return [row for row in rows if isinstance(row, dict)]

    return []


def external_internal_library_rows() -> List[Dict[str, Any]]:
    payload = read_json_file(INTERNAL_ALPHA_LIBRARY_FILE)

    library = payload.get("alpha_library")
    if isinstance(library, dict):
        candidates = [
            library.get("alpha_definitions"),
            library.get("definitions"),
            library.get("alphas"),
            library.get("rows"),
        ]

        for value in candidates:
            rows = as_array(value)
            if rows:
                return [row for row in rows if isinstance(row, dict)]

    candidates = [
        payload.get("alpha_definitions"),
        payload.get("definitions"),
        payload.get("alphas"),
        payload.get("rows"),
    ]

    for value in candidates:
        rows = as_array(value)
        if rows:
            return [row for row in rows if isinstance(row, dict)]

    return []


def external_worldquant_rows() -> List[Dict[str, Any]]:
    payload = read_json_file(WORLDQUANT_BRAIN_ALPHA_FILE)

    candidates = [
        payload.get("rows"),
        payload.get("alphas"),
        payload.get("submitted_alphas"),
    ]

    for value in candidates:
        rows = as_array(value)
        if rows:
            return [row for row in rows if isinstance(row, dict)]

    return []


def infer_external_category(row: Dict[str, Any]) -> str:
    value = clean_text(
        row.get("alpha_type")
        or row.get("category")
        or row.get("direction")
        or row.get("alpha_direction"),
        "未分类 Alpha",
    )

    return value


def infer_external_module(category: str, expression: str = "") -> str:
    text = f"{category} {expression}".lower()

    if any(keyword in text for keyword in ["momentum", "动量", "趋势", "trend", "relative_strength"]):
        return "趋势增强模块"

    if any(keyword in text for keyword in ["volume", "量价", "liquidity", "流动性"]):
        return "量价确认模块"

    if any(keyword in text for keyword in ["vol", "drawdown", "低波", "质量", "quality"]):
        return "低波质量模块"

    if any(keyword in text for keyword in ["event", "news", "事件"]):
        return "事件驱动模块"

    if any(keyword in text for keyword in ["value", "yield", "fundamental", "roe", "基本面", "估值", "股息"]):
        return "低波质量模块"

    return "外部 Alpha 研究模块"


def build_external_alpha_ideas(env: Dict[str, Any]) -> List[AlphaIdea]:
    ideas: List[AlphaIdea] = []

    rows = external_internal_library_rows()
    for row in rows:
        source = clean_text(row.get("source"), "yaoheng_internal")
        alpha_id = normalize_alpha_id(row.get("alpha_id") or row.get("id"), "INTERNAL_ALPHA")
        expression = row.get("expression")

        category = infer_external_category(row)
        strategy_module = clean_text(
            row.get("strategy_module")
            or row.get("module")
            or infer_external_module(category, expression or ""),
            "外部 Alpha 研究模块",
        )

        data_required = as_array(row.get("data_required"))
        if not data_required:
            if source.startswith("worldquant"):
                data_required = ["price", "volume", "fundamentals"]
            else:
                data_required = ["price", "close", "returns", "volume"]

        idea = make_alpha_idea(
            alpha_id=alpha_id,
            name=clean_text(row.get("name") or row.get("research_name"), alpha_id),
            source=source,
            category=category,
            strategy_module=strategy_module,
            description=clean_text(
                row.get("description")
                or row.get("factor_idea")
                or row.get("factor_logic"),
                "来自内部 Alpha 库的候选 Alpha。",
            ),
            formula_hint=clean_text(expression or row.get("formula_hint"), "--"),
            data_required=[clean_text(item) for item in data_required],
            expected_holding_period=clean_text(row.get("expected_holding_period"), "待评估"),
            expected_edge=clean_text(row.get("expected_edge") or row.get("portfolio_use"), "待通过曜衡数据验证"),
            where_it_works=clean_text(row.get("where_it_works") or row.get("market_fit"), "待评估"),
            failure_modes=as_array(row.get("failure_modes")) or [clean_text(row.get("risk_notes"), "待复盘")],
            risk_notes=as_array(row.get("risk_notes")) or ["需要通过曜衡自有数据回测和 forward test"],
            priority=70,
            tags=as_array(row.get("tags")) or ["imported"],
            migration_plan=as_array(row.get("migration_plan")) or as_array(row.get("yaoheng_migration_plan")),
            source_alpha_id=alpha_id,
            expression=expression,
            env=env,
        )

        ideas.append(idea)

    bridge_rows = external_bridge_rows()
    for row in bridge_rows:
        alpha_id = normalize_alpha_id(row.get("alpha_id") or row.get("id"), "BRIDGE_ALPHA")
        source = clean_text(row.get("source"), "alpha_research_bridge")
        expression = row.get("expression")
        category = infer_external_category(row)

        idea = make_alpha_idea(
            alpha_id=f"BRIDGE_{alpha_id}",
            name=clean_text(row.get("research_name") or row.get("name"), f"Bridge {alpha_id}"),
            source=source,
            category=category,
            strategy_module=infer_external_module(category, expression or ""),
            description=clean_text(row.get("factor_logic") or row.get("factor_idea"), "来自 Alpha bridge 的候选思路。"),
            formula_hint=clean_text(expression, "--"),
            data_required=["price", "volume", "fundamentals"] if "fundamental" in str(expression).lower() else ["price", "volume"],
            expected_holding_period="待评估",
            expected_edge=clean_text(row.get("portfolio_use"), "待通过曜衡数据验证"),
            where_it_works=clean_text(row.get("where_it_works") or row.get("market_regime_fit"), "待评估"),
            failure_modes=as_array(row.get("failure_modes")) or ["表达式迁移可能失真"],
            risk_notes=["外部 Alpha 需要迁移、回测和 forward test"],
            priority=65,
            tags=["bridge", "external_alpha"],
            migration_plan=as_array(row.get("yaoheng_migration_plan")) or ["拆解表达式", "判断数据可用性", "迁移到曜衡字段", "回测"],
            source_alpha_id=alpha_id,
            expression=expression,
            env=env,
        )

        ideas.append(idea)

    if not rows and not bridge_rows:
        for row in external_worldquant_rows():
            alpha_id = normalize_alpha_id(row.get("id") or row.get("alpha_id"), "WQ_ALPHA")
            expression = row.get("expression")

            idea = make_alpha_idea(
                alpha_id=f"WQ_{alpha_id}",
                name=f"WorldQuant Submitted Alpha {alpha_id}",
                source="worldquant_brain_submitted",
                category="外部 Alpha",
                strategy_module=infer_external_module("外部 Alpha", expression or ""),
                description="WorldQuant Brain submitted Alpha，仅作为外部高质量思路，不能直接作为曜衡买入信号。",
                formula_hint=clean_text(expression, "--"),
                data_required=["price", "volume", "fundamentals"],
                expected_holding_period="待迁移评估",
                expected_edge="在 WorldQuant 环境中曾通过 submitted/active 标准，但需迁移验证。",
                where_it_works="待通过曜衡自有数据验证",
                failure_modes=["字段不可用", "中性化环境不同", "Universe 不同", "过拟合风险"],
                risk_notes=["必须迁移、回测、forward test 后才可进入策略模块"],
                priority=60,
                tags=["worldquant", "external_alpha"],
                migration_plan=["读取 expression", "拆解字段", "判断数据需求", "迁移到曜衡数据", "回测"],
                source_alpha_id=alpha_id,
                expression=expression,
                env=env,
            )

            ideas.append(idea)

    return ideas


def deduplicate_ideas(ideas: List[AlphaIdea]) -> List[AlphaIdea]:
    seen = set()
    result: List[AlphaIdea] = []

    for idea in ideas:
        key = (
            idea.alpha_id,
            idea.source,
            idea.expression or idea.name,
        )

        if key in seen:
            continue

        seen.add(key)
        result.append(idea)

    return result


def build_summary(ideas: List[AlphaIdea], env: Dict[str, Any]) -> Dict[str, Any]:
    status_counts: Dict[str, int] = {}
    source_counts: Dict[str, int] = {}
    category_counts: Dict[str, int] = {}
    module_counts: Dict[str, int] = {}

    for idea in ideas:
        status_counts[idea.status] = status_counts.get(idea.status, 0) + 1
        source_counts[idea.source] = source_counts.get(idea.source, 0) + 1
        category_counts[idea.category] = category_counts.get(idea.category, 0) + 1
        module_counts[idea.strategy_module] = module_counts.get(idea.strategy_module, 0) + 1

    can_compute_count = sum(1 for idea in ideas if idea.can_compute_now)
    can_backtest_count = sum(1 for idea in ideas if idea.can_backtest_now)
    can_forward_test_count = sum(1 for idea in ideas if idea.can_forward_test_now)
    needs_external_data_count = sum(1 for idea in ideas if idea.needs_external_data)
    needs_more_history_count = sum(1 for idea in ideas if idea.needs_more_history)

    return {
        "alpha_idea_count": len(ideas),
        "can_compute_count": can_compute_count,
        "can_backtest_count": can_backtest_count,
        "can_forward_test_count": can_forward_test_count,
        "needs_external_data_count": needs_external_data_count,
        "needs_more_history_count": needs_more_history_count,
        "status_counts": status_counts,
        "source_counts": source_counts,
        "category_counts": category_counts,
        "strategy_module_counts": module_counts,
        "data_environment": env,
    }


def build_alpha_idea_library_snapshot(write_file: bool = True) -> Dict[str, Any]:
    env = infer_data_environment()

    ideas = []
    ideas.extend(build_public_alpha_templates(env))
    ideas.extend(build_external_alpha_ideas(env))

    ideas = deduplicate_ideas(ideas)

    ideas.sort(
        key=lambda item: (
            item.status not in {ALPHA_STATUS_DATA_READY, ALPHA_STATUS_NEEDS_MORE_HISTORY},
            -item.priority,
            item.strategy_module,
            item.name,
        )
    )

    summary = build_summary(ideas, env)

    snapshot = {
        "ok": True,
        "module": "alpha_idea_library",
        "module_version": MODULE_VERSION,
        "generated_at": utc_now().isoformat(),
        "message": "Alpha 候选思路库已生成",
        "summary": summary,
        "rows": [asdict(idea) for idea in ideas],
        "notes": [
            "本模块只管理 Alpha 思路，不直接影响仓位。",
            "Alpha 必须经过 data_quality、alpha_backtest、forward test 后才可进入策略模块。",
            "WorldQuant Brain Alpha 只作为外部思路，必须迁移到曜衡数据环境后再验证。",
        ],
    }

    if write_file:
        ensure_output_dir()
        LATEST_ALPHA_IDEA_FILE.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return snapshot


def get_alpha_idea_library_latest() -> Dict[str, Any]:
    if not LATEST_ALPHA_IDEA_FILE.exists():
        return {
            "ok": False,
            "module": "alpha_idea_library",
            "module_version": MODULE_VERSION,
            "message": "尚未生成 Alpha 候选思路库",
            "latest_file_exists": False,
            "latest_file": str(LATEST_ALPHA_IDEA_FILE),
        }

    try:
        payload = json.loads(LATEST_ALPHA_IDEA_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "module": "alpha_idea_library",
            "module_version": MODULE_VERSION,
            "message": "读取 Alpha 候选思路库失败",
            "detail": str(exc),
            "latest_file_exists": True,
            "latest_file": str(LATEST_ALPHA_IDEA_FILE),
        }

    payload["latest_file_exists"] = True
    payload["latest_file"] = str(LATEST_ALPHA_IDEA_FILE)

    return payload


def print_alpha_idea_library_report(snapshot: Dict[str, Any]) -> None:
    summary = snapshot.get("summary", {})
    rows = snapshot.get("rows", [])

    print(f"alpha_idea_library module: {snapshot.get('module_version', MODULE_VERSION)}")
    print(f"generated_at: {snapshot.get('generated_at', '--')}")
    print(f"alpha_idea_count: {summary.get('alpha_idea_count', 0)}")
    print(f"can_compute_count: {summary.get('can_compute_count', 0)}")
    print(f"can_backtest_count: {summary.get('can_backtest_count', 0)}")
    print(f"can_forward_test_count: {summary.get('can_forward_test_count', 0)}")
    print(f"needs_external_data_count: {summary.get('needs_external_data_count', 0)}")
    print(f"needs_more_history_count: {summary.get('needs_more_history_count', 0)}")
    print(f"status_counts: {summary.get('status_counts', {})}")
    print(f"strategy_module_counts: {summary.get('strategy_module_counts', {})}")

    print("\nTop Alpha ideas:")
    for row in rows[:25]:
        print(
            f"- {row.get('alpha_id', '--')}: "
            f"{row.get('name', '--')} | "
            f"module={row.get('strategy_module', '--')} | "
            f"status={row.get('status', '--')} | "
            f"compute={row.get('can_compute_now', False)} | "
            f"backtest={row.get('can_backtest_now', False)}"
        )


if __name__ == "__main__":
    result = build_alpha_idea_library_snapshot()
    print_alpha_idea_library_report(result)