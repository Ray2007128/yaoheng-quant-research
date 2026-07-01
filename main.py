from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from apscheduler.schedulers.background import BackgroundScheduler
from pydantic import BaseModel

import datetime
import json
import heapq
import hmac
import itertools
import os
import random
import threading
import time

from pathlib import Path

import requests

from dotenv import load_dotenv

from alpha_classifier import classify_alphas
from alpha_mutator import AlphaMutator

import history_backfill
import historical_research
import internal_alpha_library
import alpha_backtest
import data_quality
import alpha_idea_library
import alpha_forward_tracker
import alpha_selection_engine
import strategy_module_registry
import module_correlation
import decision_fusion_engine
import decision_engine
import event_scoring_engine
import market_data
import market_signal
import realtime_decision_overlay
import simulated_portfolio
import signal_store
import storage_manager
import theme_coverage_audit
import theme_strength_engine
import theme_universe
import universe_manager


# ============================================================
# 曜衡 AI 投研台
# 研究模拟用途：实盘交易禁用
#
# 本轮修改：
#
# [新增：管理 Token 保护]
# 1. 所有会改变系统状态的 POST 接口要求 X-Admin-Token。
# 2. ADMIN_TOKEN 只允许从 .env 或 Railway Variables 读取。
# 3. Token 未配置时写接口默认关闭，不允许静默放行。
#
# [新增：实时连接主备切换闭环]
# 1. 增加 /api/realtime-control/acquire
# 2. 增加 /api/realtime-control/heartbeat
# 3. 增加 /api/realtime-control/release
# 4. 增加 /api/realtime-control/status
# 5. Railway 与本地 VS Code 可安全交接 Alpaca WebSocket。
#
# [保留]
# - 行情观察
# - 动态股票池
# - 市场信号
# - 信号快照存储
# - 历史分钟线补漏
# - Alpha 工厂
# - 候选扫描器
# - Alpha 变异器
# - simulation Dispatcher
# - 演示 Research Stream
# ============================================================


SYSTEM_NAME = "曜衡 AI 投研台"


# ============================================================
# 项目目录
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

STATIC_DIR = (
    BASE_DIR
    / "static"
)

TEMPLATES_DIR = (
    BASE_DIR
    / "templates"
)

ENV_FILE = (
    BASE_DIR
    / ".env"
)


# ============================================================
# 环境变量
# ============================================================

load_dotenv(
    dotenv_path=
        ENV_FILE
)


# ============================================================
# Brain 凭证
# ============================================================

BRAIN_USERNAME = os.getenv(
    "BRAIN_USERNAME",
    ""
).strip()

BRAIN_PASSWORD = os.getenv(
    "BRAIN_PASSWORD",
    ""
).strip()


# ============================================================
# 管理权限
#
# ADMIN_TOKEN：
# - 用于保护 Dashboard 中所有写操作接口。
# - 前端会在第一次执行写操作时要求输入。
# - Token 只保存在浏览器当前标签页的 sessionStorage。
#
# REALTIME_CONTROL_TOKEN：
# - 用于本地 VS Code 与 Railway 之间交接实时 WebSocket。
# - 与 ADMIN_TOKEN 分开管理。
# ============================================================

ADMIN_TOKEN = os.getenv(
    "ADMIN_TOKEN",
    ""
).strip()

REALTIME_CONTROL_TOKEN = os.getenv(
    "REALTIME_CONTROL_TOKEN",
    ""
).strip()


# ============================================================
# 后台运行参数
# ============================================================

ALPHA_FACTORY_INTERVAL_SECONDS = 180

ALPHA_FACTORY_BATCH_SIZE = 2

AUTO_MUTATOR_INTERVAL_SECONDS = 180

AUTO_MUTATOR_BATCH_SIZE = 10

AUTO_MUTATOR_RECOMMEND_LIMIT = 2

CANDIDATE_SCANNER_INTERVAL_SECONDS = 300

DISPATCH_INTERVAL_SECONDS = 90

MAX_DISPATCH_RETRIES = 4

INITIAL_BACKFILL_DELAY_SECONDS = 12

HISTORY_BACKFILL_INTERVAL_SECONDS = (
    6
    * 60
    * 60
)

REALTIME_OVERLAY_REFRESH_SECONDS = 15

EVENT_SCORING_INITIAL_DELAY_SECONDS = 30

EVENT_SCORING_REFRESH_INTERVAL_SECONDS = (
    6
    * 60
    * 60
)

MAX_DISPATCH_RESULTS = 50

MAX_FACTORY_RESULTS = 30

MAX_MUTATOR_RESULTS = 30

MAX_MUTATION_ROUNDS = 20

MAX_CANDIDATES = 100

PROGRAM_STARTED_AT = (
    datetime.datetime.now()
)


# ============================================================
# 时间工具
# ============================================================

def now_text():
    return (
        datetime.datetime.now()
        .strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    )


def short_time():
    return (
        datetime.datetime.now()
        .strftime(
            "%H:%M:%S"
        )
    )


def uptime_seconds():
    return int(
        (
            datetime.datetime.now()
            -
            PROGRAM_STARTED_AT
        ).total_seconds()
    )


def utc_iso_text(
    value
):
    if value is None:
        return "--"

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=
                datetime.timezone.utc
        )

    return (
        value
        .astimezone(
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

def trimmed_list(
    items,
    max_size
):
    while len(
        items
    ) > max_size:
        items.pop()


def safe_float(
    value,
    default=None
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


def trigger_background(
    target,
    delay_seconds=0
):
    def wrapped():
        if delay_seconds > 0:
            time.sleep(
                delay_seconds
            )

        try:
            target()

        except Exception as exc:
            print(
                ">>> 后台任务异常：",
                repr(
                    exc
                )
            )

    thread = threading.Thread(
        target=
            wrapped,

        daemon=
            True
    )

    thread.start()

    return thread


# ============================================================
# 管理权限工具
# ============================================================

def admin_token_configured():
    return bool(
        ADMIN_TOKEN
    )


def realtime_control_token_configured():
    return bool(
        REALTIME_CONTROL_TOKEN
    )


def secure_token_match(
    provided_token,
    expected_token
):
    provided = str(
        provided_token
        or
        ""
    ).strip()

    expected = str(
        expected_token
        or
        ""
    ).strip()

    if not provided:
        return False

    if not expected:
        return False

    return hmac.compare_digest(
        provided,
        expected
    )


def extract_admin_token(
    request: Request
):
    direct_token = (
        request
        .headers
        .get(
            "X-Admin-Token",
            ""
        )
        .strip()
    )

    if direct_token:
        return direct_token

    authorization = (
        request
        .headers
        .get(
            "Authorization",
            ""
        )
        .strip()
    )

    if authorization.lower().startswith(
        "bearer "
    ):
        return authorization[
            7:
        ].strip()

    return ""


def require_admin_token(
    request: Request
):
    if not admin_token_configured():
        return JSONResponse(
            {
                "ok":
                    False,

                "message":
                    "管理写接口尚未启用",

                "detail": (
                    "Railway Variables 或本地 .env 中 "
                    "缺少 ADMIN_TOKEN。"
                )
            },

            status_code=
                503
        )

    provided_token = (
        extract_admin_token(
            request
        )
    )

    if not secure_token_match(
        provided_token,
        ADMIN_TOKEN
    ):
        return JSONResponse(
            {
                "ok":
                    False,

                "message":
                    "管理 Token 无效或尚未提供",

                "detail": (
                    "写操作已被拒绝。"
                    "请重新输入正确的 ADMIN_TOKEN。"
                )
            },

            status_code=
                401
        )

    return None


def require_realtime_control_token(
    provided_token
):
    if not realtime_control_token_configured():
        return JSONResponse(
            {
                "ok":
                    False,

                "message":
                    "实时连接控制接口尚未启用",

                "detail": (
                    "Railway Variables 中缺少 "
                    "REALTIME_CONTROL_TOKEN。"
                )
            },

            status_code=
                503
        )

    if not secure_token_match(
        provided_token,
        REALTIME_CONTROL_TOKEN
    ):
        return JSONResponse(
            {
                "ok":
                    False,

                "message":
                    "实时连接控制 Token 无效"
            },

            status_code=
                403
        )

    return None


# ============================================================
# 对外展示的安全状态
#
# 不返回真实 Token。
# 不公开本地客户端 ID 和云端租约持有者的完整标识。
# ============================================================

def public_realtime_control_status():
    raw_status = (
        market_data
        .get_realtime_control_status()
    )

    return {
        "runtime_mode":
            raw_status.get(
                "runtime_mode",
                "--"
            ),

        "is_cloud_runtime":
            raw_status.get(
                "is_cloud_runtime",
                False
            ),

        "is_local_runtime":
            raw_status.get(
                "is_local_runtime",
                False
            ),

        "control_configured":
            raw_status.get(
                "control_configured",
                False
            ),

        "cloud_lease_active":
            raw_status.get(
                "cloud_lease_active",
                False
            ),

        "cloud_lease_expires_at":
            raw_status.get(
                "cloud_lease_expires_at",
                "--"
            ),

        "cloud_lease_last_message":
            raw_status.get(
                "cloud_lease_last_message",
                "--"
            ),

        "local_lease_active":
            raw_status.get(
                "local_lease_active",
                False
            ),

        "local_lease_last_message":
            raw_status.get(
                "local_lease_last_message",
                "--"
            ),

        "stream_allowed":
            raw_status.get(
                "stream_allowed",
                False
            ),

        "lease_timeout_seconds":
            raw_status.get(
                "lease_timeout_seconds",
                0
            ),

        "heartbeat_interval_seconds":
            raw_status.get(
                "heartbeat_interval_seconds",
                0
            )
    }


def public_market_stream_status():
    status = (
        market_data
        .get_stream_status()
    )

    clean_status = dict(
        status
    )

    clean_status[
        "realtime_control"
    ] = (
        public_realtime_control_status()
    )

    return clean_status


# ============================================================
# 实时控制请求体
# ============================================================

class RealtimeControlRequest(
    BaseModel
):
    client_id: str = ""

    token: str = ""


class EventManualRequest(
    BaseModel
):
    title: str = ""

    summary: str = ""

    content: str = ""

    source: str = "manual"

    url: str = ""

    published_at: str = ""

    symbols: list[str] = []

    major_theme_id: str = ""

    subtheme_id: str = ""

    force_direction: str = ""

    force_intensity: float | None = None


# ============================================================
# 事件评分请求体
#
# 仅用于研究模拟：
# - 手动录入一条资讯 / 事件文本
# - 后端调用 event_scoring_engine 做方向、持续时间、衰减和主题聚合
# - 不执行真实交易
# ============================================================


# ============================================================
# Brain Client
# ============================================================

class BrainClient:
    def __init__(self):
        self.username = (
            BRAIN_USERNAME
        )

        self.password = (
            BRAIN_PASSWORD
        )

        self.base_url = (
            "https://api.worldquantbrain.com"
        )

        self.session = (
            requests.Session()
        )

        self.connected = False

        self.last_message = (
            "尚未连接"
        )

        self.last_detail = ""

        self.session_lock = (
            threading.Lock()
        )

    def credentials_ready(self):
        invalid_values = {
            "",
            "YOUR_BRAIN_USERNAME",
            "YOUR_BRAIN_PASSWORD",
            "在这里填写你的 Brain 邮箱",
            "在这里填写你的 Brain 密码"
        }

        return (
            self.username
            not in invalid_values

            and

            self.password
            not in invalid_values
        )

    def status(self):
        return {
            "connected":
                self.connected,

            "credentials_ready":
                self.credentials_ready(),

            "message":
                self.last_message,

            "detail":
                self.last_detail
        }

    def login(self):
        if not self.credentials_ready():
            self.connected = False

            self.last_message = (
                "尚未设置 Brain 邮箱和密码"
            )

            self.last_detail = (
                "请在本地 .env 或 Railway Variables 中填写 "
                "BRAIN_USERNAME 和 BRAIN_PASSWORD。"
            )

            return {
                "ok":
                    False,

                "connected":
                    False,

                "message":
                    self.last_message,

                "detail":
                    self.last_detail
            }

        try:
            with self.session_lock:
                self.session = (
                    requests.Session()
                )

                self.session.auth = (
                    self.username,
                    self.password
                )

                response = (
                    self.session.post(
                        f"{self.base_url}/authentication",
                        timeout=
                            30
                    )
                )

            self.last_detail = (
                response.text[:800]
            )

            self.connected = (
                response.status_code
                in [
                    200,
                    201,
                    204
                ]
            )

            if self.connected:
                self.last_message = (
                    f"Brain 登录成功，"
                    f"状态码 {response.status_code}"
                )

            else:
                self.last_message = (
                    f"Brain 登录失败，"
                    f"状态码 {response.status_code}"
                )

            return {
                "ok":
                    self.connected,

                "connected":
                    self.connected,

                "message":
                    self.last_message,

                "detail":
                    self.last_detail
            }

        except Exception as exc:
            self.connected = False

            self.last_message = (
                "Brain 连接异常"
            )

            self.last_detail = (
                repr(
                    exc
                )
            )

            return {
                "ok":
                    False,

                "connected":
                    False,

                "message":
                    self.last_message,

                "detail":
                    self.last_detail
            }

    def ensure_login(self):
        if self.connected:
            return {
                "ok":
                    True,

                "connected":
                    True,

                "message":
                    self.last_message
            }

        return self.login()

    def submit_simulation(
        self,
        expression
    ):
        login_result = (
            self.ensure_login()
        )

        if not login_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "retryable":
                    True,

                "status_code":
                    None,

                "message":
                    "Brain 登录失败",

                "detail":
                    login_result
            }

        payload = {
            "type":
                "REGULAR",

            "settings": {
                "instrumentType":
                    "EQUITY",

                "region":
                    "USA",

                "universe":
                    "TOP3000",

                "delay":
                    1,

                "decay":
                    0,

                "neutralization":
                    "SUBINDUSTRY",

                "truncation":
                    0.08,

                "pasteurization":
                    "ON",

                "unitHandling":
                    "VERIFY",

                "nanHandling":
                    "ON",

                "language":
                    "FASTEXPR",

                "visualization":
                    False
            },

            "regular":
                expression
        }

        try:
            with self.session_lock:
                response = (
                    self.session.post(
                        f"{self.base_url}/simulations",
                        json=
                            payload,
                        timeout=
                            30
                    )
                )

            if response.status_code == 401:
                self.connected = False

                login_result = (
                    self.login()
                )

                if not login_result.get(
                    "ok"
                ):
                    return {
                        "ok":
                            False,

                        "retryable":
                            True,

                        "status_code":
                            401,

                        "message": (
                            "Brain session 失效，"
                            "重新登录失败"
                        ),

                        "detail":
                            login_result
                    }

                with self.session_lock:
                    response = (
                        self.session.post(
                            f"{self.base_url}/simulations",
                            json=
                                payload,
                            timeout=
                                30
                        )
                    )

            print(
                ">>> simulation status:",
                response.status_code
            )

            print(
                ">>> expression:",
                expression
            )

            print(
                ">>> response:",
                response.text[:300]
            )

            if response.status_code == 201:
                return {
                    "ok":
                        True,

                    "retryable":
                        False,

                    "status_code":
                        201,

                    "message":
                        "已送入 Brain simulation",

                    "location":
                        response.headers.get(
                            "Location"
                        ),

                    "detail":
                        response.text[:500]
                }

            if response.status_code == 429:
                return {
                    "ok":
                        False,

                    "retryable":
                        True,

                    "status_code":
                        429,

                    "message": (
                        "Brain 当前繁忙，"
                        "已进入退避重试队列"
                    ),

                    "detail":
                        response.text[:500]
                }

            if response.status_code >= 500:
                return {
                    "ok":
                        False,

                    "retryable":
                        True,

                    "status_code":
                        response.status_code,

                    "message": (
                        "Brain 服务暂时异常，"
                        "已进入重试队列"
                    ),

                    "detail":
                        response.text[:500]
                }

            return {
                "ok":
                    False,

                "retryable":
                    False,

                "status_code":
                    response.status_code,

                "message": (
                    f"送入 Brain simulation 失败，"
                    f"状态码 {response.status_code}"
                ),

                "detail":
                    response.text[:500]
            }

        except Exception as exc:
            return {
                "ok":
                    False,

                "retryable":
                    True,

                "status_code":
                    None,

                "message": (
                    "送入 Brain simulation 异常，"
                    "已进入重试队列"
                ),

                "detail":
                    repr(
                        exc
                    )
            }

    def get_alphas(
        self,
        limit=100
    ):
        login_result = (
            self.ensure_login()
        )

        if not login_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    "Brain 登录失败",

                "detail":
                    login_result,

                "alphas":
                    []
            }

        url = (
            f"{self.base_url}/users/self/alphas"
            f"?limit={limit}&offset=0"
        )

        try:
            with self.session_lock:
                response = (
                    self.session.get(
                        url,
                        timeout=
                            30
                    )
                )

            if response.status_code == 401:
                self.connected = False

                login_result = (
                    self.login()
                )

                if not login_result.get(
                    "ok"
                ):
                    return {
                        "ok":
                            False,

                        "message": (
                            "Brain session 失效，"
                            "重新登录失败"
                        ),

                        "detail":
                            login_result,

                        "alphas":
                            []
                    }

                with self.session_lock:
                    response = (
                        self.session.get(
                            url,
                            timeout=
                                30
                        )
                    )

            if response.status_code != 200:
                return {
                    "ok":
                        False,

                    "message": (
                        f"读取 Alpha 失败，"
                        f"状态码 {response.status_code}"
                    ),

                    "detail":
                        response.text[:800],

                    "alphas":
                        []
                }

            raw_alphas = (
                response
                .json()
                .get(
                    "results",
                    []
                )
            )

            alphas = []

            for item in raw_alphas:
                stats = (
                    item.get(
                        "is",
                        {}
                    )
                )

                regular = (
                    item.get(
                        "regular",
                        {}
                    )
                )

                expression = ""

                if isinstance(
                    regular,
                    dict
                ):
                    expression = (
                        regular.get(
                            "expression"
                        )

                        or

                        regular.get(
                            "code"
                        )

                        or

                        ""
                    )

                elif isinstance(
                    regular,
                    str
                ):
                    expression = (
                        regular
                    )

                alphas.append({
                    "id":
                        item.get(
                            "id",
                            "--"
                        ),

                    "sharpe":
                        stats.get(
                            "sharpe",

                            item.get(
                                "sharpe",
                                "--"
                            )
                        ),

                    "fitness":
                        stats.get(
                            "fitness",

                            item.get(
                                "fitness",
                                "--"
                            )
                        ),

                    "turnover":
                        stats.get(
                            "turnover",

                            item.get(
                                "turnover",
                                "--"
                            )
                        ),

                    "status":
                        item.get(
                            "status",

                            item.get(
                                "stage",
                                "--"
                            )
                        ),

                    "expression":
                        expression
                })

            return {
                "ok":
                    True,

                "message":
                    "Alpha 读取成功",

                "alphas":
                    alphas
            }

        except Exception as exc:
            return {
                "ok":
                    False,

                "message":
                    "读取 Alpha 异常",

                "detail":
                    repr(
                        exc
                    ),

                "alphas":
                    []
            }


# ============================================================
# FastAPI App、静态文件与模板
# ============================================================

app = FastAPI(
    title=
        SYSTEM_NAME
)

app.mount(
    "/static",

    StaticFiles(
        directory=
            str(
                STATIC_DIR
            )
    ),

    name=
        "static"
)

templates = Jinja2Templates(
    directory=
        str(
            TEMPLATES_DIR
        )
)

brain = (
    BrainClient()
)

mutator = (
    AlphaMutator()
)


# ============================================================
# 模块开关
# ============================================================

engine_enabled = True

pipeline_enabled = False

alpha_factory_enabled = False

candidate_scanner_enabled = False

auto_mutator_enabled = False


# ============================================================
# 锁与系统状态
# ============================================================

factory_run_lock = (
    threading.Lock()
)

scanner_run_lock = (
    threading.Lock()
)

mutator_run_lock = (
    threading.Lock()
)

stats_lock = (
    threading.Lock()
)

market_start_lock = (
    threading.Lock()
)

startup_lock = (
    threading.Lock()
)

market_thread_started = False

system_startup_completed = False


# ============================================================
# 页面数据
# ============================================================

research_stream = []

alpha_factory_results = []

auto_mutator_results = []

mutation_results = []

latest_mutations = []

submit_candidates = []


# ============================================================
# 本次启动统计
# ============================================================

runtime_stats = {
    "started_at":
        PROGRAM_STARTED_AT.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),

    "pipeline_start_count":
        0,

    "pipeline_stop_count":
        0,

    "factory_rounds":
        0,

    "factory_generated":
        0,

    "factory_enqueued":
        0,

    "last_factory_run":
        "--",

    "scanner_rounds":
        0,

    "scanner_candidates_latest":
        0,

    "last_scanner_run":
        "--",

    "mutator_rounds":
        0,

    "mutator_generated":
        0,

    "mutator_recommended":
        0,

    "mutator_enqueued":
        0,

    "last_mutator_run":
        "--",

    "dispatcher_enqueued":
        0,

    "dispatcher_submit_attempts":
        0,

    "dispatcher_success":
        0,

    "dispatcher_retry_events":
        0,

    "dispatcher_permanent_failed":
        0,

    "last_dispatch_run":
        "--"
}


# ============================================================
# 模拟引擎展示数据
#
# 注意：
# 当前为随机演示数据，不代表真实策略收益。
# ============================================================

portfolio = {
    "今日收益":
        0,

    "累计收益":
        0,

    "最大回撤":
        0,

    "运行状态":
        "运行中",

    "风险等级":
        "中"
}

market_states = [
    "资金聚集",
    "波动扩散",
    "趋势强化",
    "高频异动",
    "流动性回暖",
    "风险释放",
    "主线切换",
    "结构轮动"
]

signals = [
    "检测到异常成交量",
    "机构资金流入增强",
    "短周期动量强化",
    "趋势延续概率提高",
    "市场情绪修复"
]

actions = [
    "提高模拟仓位",
    "降低风险暴露",
    "进入观察名单",
    "维持当前结构",
    "执行模拟调仓"
]

tickers = [
    "NVDA",
    "META",
    "AMD",
    "MSFT",
    "AAPL",
    "AMZN",
    "TSLA",
    "GOOGL"
]


# ============================================================
# 统一 simulation Dispatcher
# ============================================================

class SimulationDispatcher:
    def __init__(self):
        self.condition = (
            threading.Condition()
        )

        self.heap = []

        self.sequence = (
            itertools.count()
        )

        self.results = []

        self.next_allowed_at = (
            0.0
        )

        worker_thread = (
            threading.Thread(
                target=
                    self.worker,

                daemon=
                    True
            )
        )

        worker_thread.start()

    def enqueue(
        self,
        expression,
        source,
        meta=None,
        attempt=0,
        delay_seconds=0
    ):
        if not expression:
            return

        item = {
            "expression":
                expression,

            "source":
                source,

            "meta":
                meta or {},

            "attempt":
                attempt,

            "enqueued_at":
                now_text()
        }

        due_at = (
            time.time()
            +
            delay_seconds
        )

        with self.condition:
            heapq.heappush(
                self.heap,

                (
                    due_at,

                    next(
                        self.sequence
                    ),

                    item
                )
            )

            self.condition.notify()

        with stats_lock:
            runtime_stats[
                "dispatcher_enqueued"
            ] += 1

    def pending_count(self):
        with self.condition:
            return len(
                self.heap
            )

    def retry_waiting_count(self):
        with self.condition:
            return sum(
                1

                for _, _, item
                in self.heap

                if item.get(
                    "attempt",
                    0
                ) > 0
            )

    def add_result(
        self,
        record
    ):
        self.results.insert(
            0,
            record
        )

        trimmed_list(
            self.results,
            MAX_DISPATCH_RESULTS
        )

    def worker(self):
        while True:
            with self.condition:
                while not self.heap:
                    self.condition.wait()

                due_at, _, item = (
                    self.heap[0]
                )

                wait_seconds = (
                    due_at
                    -
                    time.time()
                )

                if wait_seconds > 0:
                    self.condition.wait(
                        timeout=
                            wait_seconds
                    )

                    continue

                heapq.heappop(
                    self.heap
                )

            gap_wait = max(
                0,

                self.next_allowed_at
                -
                time.time()
            )

            if gap_wait > 0:
                time.sleep(
                    gap_wait
                )

            expression = (
                item.get(
                    "expression",
                    ""
                )
            )

            source = (
                item.get(
                    "source",
                    "unknown"
                )
            )

            attempt = (
                item.get(
                    "attempt",
                    0
                )
            )

            with stats_lock:
                runtime_stats[
                    "dispatcher_submit_attempts"
                ] += 1

                runtime_stats[
                    "last_dispatch_run"
                ] = now_text()

            result = (
                brain.submit_simulation(
                    expression
                )
            )

            self.next_allowed_at = (
                time.time()
                +
                DISPATCH_INTERVAL_SECONDS
            )

            record = {
                "time":
                    short_time(),

                "source":
                    source,

                "expression":
                    expression,

                "attempt":
                    attempt + 1,

                "ok":
                    result.get(
                        "ok",
                        False
                    ),

                "message":
                    result.get(
                        "message",
                        "--"
                    ),

                "status_code":
                    result.get(
                        "status_code"
                    ),

                "meta":
                    item.get(
                        "meta",
                        {}
                    )
            }

            if result.get(
                "ok"
            ):
                with stats_lock:
                    runtime_stats[
                        "dispatcher_success"
                    ] += 1

                self.add_result(
                    record
                )

                continue

            retryable = (
                result.get(
                    "retryable",
                    False
                )
            )

            if (
                retryable

                and

                attempt < MAX_DISPATCH_RETRIES
            ):
                retry_delay = min(
                    900,

                    DISPATCH_INTERVAL_SECONDS
                    *
                    (
                        2
                        **
                        attempt
                    )
                )

                with stats_lock:
                    runtime_stats[
                        "dispatcher_retry_events"
                    ] += 1

                record[
                    "message"
                ] = (
                    f"{record['message']}，"
                    f"{retry_delay} 秒后重试"
                )

                self.add_result(
                    record
                )

                self.enqueue(
                    expression=
                        expression,

                    source=
                        source,

                    meta=
                        item.get(
                            "meta",
                            {}
                        ),

                    attempt=
                        attempt + 1,

                    delay_seconds=
                        retry_delay
                )

                continue

            with stats_lock:
                runtime_stats[
                    "dispatcher_permanent_failed"
                ] += 1

            record[
                "message"
            ] = (
                f"{record['message']}，"
                f"已记为永久失败"
            )

            self.add_result(
                record
            )


dispatcher = (
    SimulationDispatcher()
)


# ============================================================
# Alpaca 行情线程
# ============================================================

def start_market_data_background():
    global market_thread_started

    with market_start_lock:
        if market_thread_started:
            return {
                "ok":
                    True,

                "message":
                    "Alpaca 行情线程已经在运行"
            }

        market_thread_started = (
            True
        )

    def worker():
        try:
            market_data.initialize_cache_from_history()

        except Exception as exc:
            print(
                ">>> 市场历史行情初始化异常：",
                repr(
                    exc
                )
            )

        try:
            market_data.run_stream(
                test_mode=
                    False
            )

        except Exception as exc:
            print(
                ">>> 市场实时行情线程异常：",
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

    return {
        "ok":
            True,

        "message":
            "Alpaca 行情线程已启动"
    }


# ============================================================
# 返回市场行情表格
# ============================================================

def market_snapshot_rows():
    snapshot = (
        market_data
        .get_market_snapshot()
    )

    symbols = (
        universe_manager
        .get_scan_universe()
    )

    if not symbols:
        symbols = list(
            market_data.WATCHLIST
        )

    rows = []

    for symbol in symbols:
        item = snapshot.get(
            symbol,
            {}
        )

        rows.append({
            "symbol":
                symbol,

            "price":
                item.get(
                    "price",
                    0.0
                ),

            "previous_close":
                item.get(
                    "previous_close",
                    0.0
                ),

            "change_pct":
                item.get(
                    "change_pct",
                    0.0
                ),

            "open":
                item.get(
                    "open",
                    0.0
                ),

            "high":
                item.get(
                    "high",
                    0.0
                ),

            "low":
                item.get(
                    "low",
                    0.0
                ),

            "close":
                item.get(
                    "close",
                    0.0
                ),

            "volume":
                item.get(
                    "volume",
                    0
                ),

            "timestamp":
                item.get(
                    "timestamp",
                    "--"
                ),

            "updated_at":
                item.get(
                    "updated_at",
                    "--"
                ),

            "source":
                item.get(
                    "source",
                    "尚未更新"
                )
        })

    return rows


# ============================================================
# 模拟演示引擎
# ============================================================

def run_engine():
    if not engine_enabled:
        portfolio[
            "运行状态"
        ] = "已暂停"

        return

    portfolio[
        "运行状态"
    ] = "运行中"

    pnl = round(
        random.uniform(
            -2.5,
            4.8
        ),
        2
    )

    research_stream.insert(
        0,

        {
            "time":
                short_time(),

            "state":
                random.choice(
                    market_states
                ),

            "signal":
                random.choice(
                    signals
                ),

            "ticker":
                random.choice(
                    tickers
                ),

            "action":
                random.choice(
                    actions
                ),

            "pnl":
                pnl
        }
    )

    trimmed_list(
        research_stream,
        30
    )

    portfolio[
        "今日收益"
    ] = round(
        portfolio[
            "今日收益"
        ]
        +
        pnl
        *
        0.08,
        2
    )

    portfolio[
        "累计收益"
    ] = round(
        portfolio[
            "累计收益"
        ]
        +
        pnl
        *
        0.03,
        2
    )

    portfolio[
        "最大回撤"
    ] = round(
        random.uniform(
            1.2,
            7.2
        ),
        2
    )


# ============================================================
# Alpha 工厂
# ============================================================

def generate_expression_batch(
    batch_size=
        ALPHA_FACTORY_BATCH_SIZE
):
    fields = [
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20"
    ]

    windows = [
        5,
        10,
        20,
        40
    ]

    expressions = []

    seen = set()

    for _ in range(
        batch_size
        *
        10
    ):
        field = random.choice(
            fields
        )

        window = random.choice(
            windows
        )

        expression = random.choice([
            f"group_rank({field}/cap, subindustry)",

            f"rank(ts_delta({field}, {window}))",

            f"rank(ts_rank({field}, {window}))",

            f"rank({field}/adv20)",

            f"ts_zscore({field}, {window})"
        ])

        if expression not in seen:
            seen.add(
                expression
            )

            expressions.append(
                expression
            )

        if len(
            expressions
        ) >= batch_size:
            break

    return expressions


def run_alpha_factory():
    if not alpha_factory_enabled:
        return

    acquired = (
        factory_run_lock
        .acquire(
            blocking=
                False
        )
    )

    if not acquired:
        return

    try:
        with stats_lock:
            runtime_stats[
                "factory_rounds"
            ] += 1

            runtime_stats[
                "last_factory_run"
            ] = now_text()

        batch = (
            generate_expression_batch()
        )

        with stats_lock:
            runtime_stats[
                "factory_generated"
            ] += len(
                batch
            )

        for expression in batch:
            dispatcher.enqueue(
                expression=
                    expression,

                source=
                    "factory",

                meta={
                    "module":
                        "Alpha 工厂"
                }
            )

            with stats_lock:
                runtime_stats[
                    "factory_enqueued"
                ] += 1

            alpha_factory_results.insert(
                0,

                {
                    "time":
                        short_time(),

                    "expression":
                        expression,

                    "message":
                        "已进入统一 simulation 队列"
                }
            )

            trimmed_list(
                alpha_factory_results,
                MAX_FACTORY_RESULTS
            )

    finally:
        factory_run_lock.release()


# ============================================================
# 候选扫描器
# ============================================================

def scan_submit_candidates():
    global submit_candidates

    with stats_lock:
        runtime_stats[
            "scanner_rounds"
        ] += 1

        runtime_stats[
            "last_scanner_run"
        ] = now_text()

    result = (
        brain.get_alphas(
            limit=
                100
        )
    )

    if not result.get(
        "ok"
    ):
        return {
            "ok":
                False,

            "message":
                "候选扫描失败",

            "detail":
                result,

            "candidates":
                []
        }

    candidates = []

    for alpha in result.get(
        "alphas",
        []
    ):
        sharpe = safe_float(
            alpha.get(
                "sharpe"
            )
        )

        fitness = safe_float(
            alpha.get(
                "fitness"
            )
        )

        turnover = safe_float(
            alpha.get(
                "turnover"
            )
        )

        status = str(
            alpha.get(
                "status",
                ""
            )
        ).upper()

        if (
            status
            not in [
                "SUBMITTED",
                "PROD",
                "LIVE",
                "OS"
            ]

            and

            sharpe is not None

            and

            fitness is not None

            and

            turnover is not None

            and

            sharpe >= 1.25

            and

            fitness >= 1.0

            and

            turnover <= 0.7
        ):
            candidate = dict(
                alpha
            )

            candidate[
                "reason"
            ] = (
                f"Sharpe={sharpe}, "
                f"Fitness={fitness}, "
                f"Turnover={turnover}"
            )

            candidates.append(
                candidate
            )

    submit_candidates = (
        candidates[
            :MAX_CANDIDATES
        ]
    )

    with stats_lock:
        runtime_stats[
            "scanner_candidates_latest"
        ] = len(
            submit_candidates
        )

    return {
        "ok":
            True,

        "message": (
            f"候选扫描完成，"
            f"找到 {len(submit_candidates)} 个候选"
        ),

        "candidates":
            submit_candidates
    }


def run_candidate_scanner():
    if not candidate_scanner_enabled:
        return

    acquired = (
        scanner_run_lock
        .acquire(
            blocking=
                False
        )
    )

    if not acquired:
        return

    try:
        scan_submit_candidates()

    finally:
        scanner_run_lock.release()


# ============================================================
# 自动变异器
# ============================================================

def generate_mutation_round():
    global latest_mutations

    base_expression = random.choice([
        "rank(ts_delta(close, 5))",

        "rank(ts_rank(volume, 20))",

        "group_rank(close/cap, subindustry)",

        "rank(returns/adv20)"
    ])

    result = (
        mutator
        .generate_mutation_batch(
            base_expression,

            max_count=
                AUTO_MUTATOR_BATCH_SIZE
        )
    )

    latest_mutations = (
        result.get(
            "mutations",
            []
        )
    )

    mutation_results.insert(
        0,
        result
    )

    trimmed_list(
        mutation_results,
        MAX_MUTATION_ROUNDS
    )

    return {
        "base_expression":
            base_expression,

        "mutations":
            latest_mutations
    }


def run_auto_mutator():
    if not auto_mutator_enabled:
        return

    acquired = (
        mutator_run_lock
        .acquire(
            blocking=
                False
        )
    )

    if not acquired:
        return

    try:
        with stats_lock:
            runtime_stats[
                "mutator_rounds"
            ] += 1

            runtime_stats[
                "last_mutator_run"
            ] = now_text()

        round_data = (
            generate_mutation_round()
        )

        mutations = (
            round_data.get(
                "mutations",
                []
            )
        )

        with stats_lock:
            runtime_stats[
                "mutator_generated"
            ] += len(
                mutations
            )

        recommendations = (
            mutator
            .get_submit_recommendations(
                mutations,

                limit=
                    AUTO_MUTATOR_RECOMMEND_LIMIT
            )
        )

        with stats_lock:
            runtime_stats[
                "mutator_recommended"
            ] += len(
                recommendations
            )

        enqueued = []

        for item in recommendations:
            if isinstance(
                item,
                dict
            ):
                expression = (
                    item.get(
                        "expression",
                        ""
                    )
                )

            else:
                expression = (
                    str(
                        item
                    )
                )

            if not expression:
                continue

            dispatcher.enqueue(
                expression=
                    expression,

                source=
                    "mutator",

                meta={
                    "module":
                        "自动变异器",

                    "score":
                        (
                            item.get(
                                "score"
                            )

                            if isinstance(
                                item,
                                dict
                            )

                            else None
                        ),

                    "type":
                        (
                            item.get(
                                "type"
                            )

                            if isinstance(
                                item,
                                dict
                            )

                            else None
                        ),

                    "risk":
                        (
                            item.get(
                                "risk"
                            )

                            if isinstance(
                                item,
                                dict
                            )

                            else None
                        )
                }
            )

            enqueued.append(
                item
            )

            with stats_lock:
                runtime_stats[
                    "mutator_enqueued"
                ] += 1

        auto_mutator_results.insert(
            0,

            {
                "time":
                    short_time(),

                "base_expression":
                    round_data.get(
                        "base_expression",
                        "--"
                    ),

                "generated_count":
                    len(
                        mutations
                    ),

                "recommended_count":
                    len(
                        recommendations
                    ),

                "enqueued_count":
                    len(
                        enqueued
                    )
            }
        )

        trimmed_list(
            auto_mutator_results,
            MAX_MUTATOR_RESULTS
        )

    finally:
        mutator_run_lock.release()


# ============================================================
# signal_store 接入
# ============================================================

def configure_signal_store():
    signal_store.configure_providers(
        get_snapshot=
            market_signal.get_signal_snapshot,

        get_summary=
            market_signal.get_signal_summary,

        get_status=
            market_signal.get_signal_engine_status
    )

    return {
        "ok":
            True,

        "message":
            "signal_store provider 已绑定"
    }


def start_signal_store_engine():
    try:
        configure_signal_store()

        return (
            signal_store
            .start_signal_store()
        )

    except Exception as exc:
        print(
            ">>> 市场信号历史存储启动异常：",
            repr(
                exc
            )
        )

        return {
            "ok":
                False,

            "message":
                "市场信号历史存储启动异常",

            "detail":
                repr(
                    exc
                )
        }


def stop_signal_store_engine():
    try:
        return (
            signal_store
            .stop_signal_store()
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "市场信号历史存储暂停异常",

            "detail":
                repr(
                    exc
                )
        }


def save_signal_store_snapshot():
    try:
        configure_signal_store()

        return (
            signal_store
            .save_signal_snapshot()
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "保存市场信号历史快照失败",

            "detail":
                repr(
                    exc
                )
        }


def get_signal_store_status():
    try:
        return (
            signal_store
            .get_store_status()
        )

    except Exception as exc:
        return {
            "started":
                False,

            "providers_ready":
                False,

            "last_message":
                "读取 signal_store 状态失败",

            "last_error":
                repr(
                    exc
                )
        }


# ============================================================
# 历史分钟线自动补漏
# ============================================================

def run_history_backfill():
    try:
        result = (
            history_backfill
            .backfill_missing_history()
        )

        print(
            ">>> 历史分钟线补漏：",
            result.get(
                "message",
                "--"
            )
        )

        return result

    except Exception as exc:
        print(
            ">>> 历史分钟线补漏异常：",
            repr(
                exc
            )
        )

        return {
            "ok":
                False,

            "message":
                "历史分钟线补漏异常",

            "detail":
                repr(
                    exc
                )
        }


def start_initial_history_backfill():
    trigger_background(
        run_history_backfill,

        delay_seconds=
            INITIAL_BACKFILL_DELAY_SECONDS
    )

    return {
        "ok":
            True,

        "message": (
            f"历史分钟线首次补漏任务已安排，"
            f"{INITIAL_BACKFILL_DELAY_SECONDS} 秒后开始"
        )
    }


# ============================================================
# 资讯事件评分自动刷新
#
# 目标：
# - Railway 启动后自动读取一次 Alpaca News。
# - 之后按固定间隔刷新事件分。
# - 失败只记录日志，不影响主站启动。
# ============================================================

def run_event_score_refresh():
    try:
        result = (
            event_scoring_engine
            .build_event_score_snapshot(
                max_age_hours=
                    168,

                include_decayed=
                    True,

                persist=
                    True,

                refresh_news=
                    True,

                force_news_refresh=
                    False
            )
        )

        summary = (
            result.get(
                "summary",
                {}
            )
        )

        news_refresh = (
            result.get(
                "news_refresh",
                {}
            )
        )

        print(
            ">>> 资讯事件评分刷新：",
            news_refresh.get(
                "message",
                "--"
            ),
            "total_event_count=",
            summary.get(
                "total_event_count",
                0
            ),
            "theme_event_score_count=",
            summary.get(
                "theme_event_score_count",
                0
            )
        )

        return result

    except Exception as exc:
        print(
            ">>> 资讯事件评分刷新异常：",
            repr(
                exc
            )
        )

        return {
            "ok":
                False,

            "message":
                "资讯事件评分刷新异常",

            "detail":
                repr(
                    exc
                )
        }


def start_initial_event_score_refresh():
    trigger_background(
        run_event_score_refresh,

        delay_seconds=
            EVENT_SCORING_INITIAL_DELAY_SECONDS
    )

    return {
        "ok":
            True,

        "message": (
            f"资讯事件评分首次刷新任务已安排，"
            f"{EVENT_SCORING_INITIAL_DELAY_SECONDS} 秒后开始"
        )
    }


def get_event_scoring_automation_status():
    next_run_at = "--"

    job_exists = False

    try:
        job = (
            scheduler
            .get_job(
                "event_score_refresh_job"
            )
        )

        job_exists = (
            job is not None
        )

        if (
            job is not None

            and

            job.next_run_time is not None
        ):
            next_run_at = (
                utc_iso_text(
                    job.next_run_time
                )
            )

    except Exception:
        next_run_at = "--"

    return {
        "enabled":
            job_exists,

        "scheduler_running":
            scheduler.running,

        "initial_delay_seconds":
            EVENT_SCORING_INITIAL_DELAY_SECONDS,

        "interval_seconds":
            EVENT_SCORING_REFRESH_INTERVAL_SECONDS,

        "interval_hours":
            round(
                EVENT_SCORING_REFRESH_INTERVAL_SECONDS
                /
                3600,
                2
            ),

        "next_run_at":
            next_run_at
    }


# ============================================================
# 盘中实时决策叠加层
#
# 将日级研究模拟决策单与盘中市场信号合并。
# 只用于研究模拟，不执行真实交易。
# ============================================================

def start_realtime_overlay_engine():
    try:
        return (
            realtime_decision_overlay
            .start_realtime_overlay_worker(
                refresh_seconds=
                    REALTIME_OVERLAY_REFRESH_SECONDS,

                persist_history=
                    True
            )
        )

    except Exception as exc:
        print(
            ">>> 盘中实时决策叠加层启动异常：",
            repr(
                exc
            )
        )

        return {
            "ok":
                False,

            "message":
                "盘中实时决策叠加层启动异常",

            "detail":
                repr(
                    exc
                )
        }


def stop_realtime_overlay_engine():
    try:
        return (
            realtime_decision_overlay
            .stop_realtime_overlay_worker()
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "盘中实时决策叠加层暂停异常",

            "detail":
                repr(
                    exc
                )
        }


def refresh_realtime_overlay_once():
    try:
        return (
            realtime_decision_overlay
            .run_once()
        )

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "盘中实时决策叠加层刷新失败",

            "detail":
                repr(
                    exc
                )
        }


def get_realtime_overlay_status():
    try:
        return (
            realtime_decision_overlay
            .get_realtime_overlay_status()
        )

    except Exception as exc:
        return {
            "running":
                False,

            "last_error":
                repr(
                    exc
                )
        }


# ============================================================
# Scheduler
# ============================================================

scheduler = (
    BackgroundScheduler()
)

scheduler.add_job(
    run_engine,
    "interval",
    seconds=
        4,
    max_instances=
        1,
    coalesce=
        True
)

scheduler.add_job(
    run_alpha_factory,
    "interval",
    seconds=
        ALPHA_FACTORY_INTERVAL_SECONDS,
    max_instances=
        1,
    coalesce=
        True
)

scheduler.add_job(
    run_candidate_scanner,
    "interval",
    seconds=
        CANDIDATE_SCANNER_INTERVAL_SECONDS,
    max_instances=
        1,
    coalesce=
        True
)

scheduler.add_job(
    run_auto_mutator,
    "interval",
    seconds=
        AUTO_MUTATOR_INTERVAL_SECONDS,
    max_instances=
        1,
    coalesce=
        True
)

scheduler.add_job(
    run_history_backfill,
    "interval",
    id=
        "history_backfill_job",
    seconds=
        HISTORY_BACKFILL_INTERVAL_SECONDS,
    max_instances=
        1,
    coalesce=
        True
)

scheduler.add_job(
    run_event_score_refresh,
    "interval",
    id=
        "event_score_refresh_job",
    seconds=
        EVENT_SCORING_REFRESH_INTERVAL_SECONDS,
    max_instances=
        1,
    coalesce=
        True
)


# ============================================================
# 自动补漏展示
# ============================================================

def get_history_backfill_automation_status():
    next_run_at = "--"

    job_exists = False

    try:
        job = (
            scheduler
            .get_job(
                "history_backfill_job"
            )
        )

        job_exists = (
            job is not None
        )

        if (
            job is not None

            and

            job.next_run_time is not None
        ):
            next_run_at = (
                utc_iso_text(
                    job.next_run_time
                )
            )

    except Exception:
        next_run_at = "--"

    return {
        "enabled":
            job_exists,

        "scheduler_running":
            scheduler.running,

        "initial_delay_seconds":
            INITIAL_BACKFILL_DELAY_SECONDS,

        "interval_seconds":
            HISTORY_BACKFILL_INTERVAL_SECONDS,

        "interval_hours":
            round(
                HISTORY_BACKFILL_INTERVAL_SECONDS
                /
                3600,
                2
            ),

        "next_run_at":
            next_run_at
    }


# ============================================================
# 系统统一启动
# ============================================================

def start_system_components():
    global system_startup_completed

    with startup_lock:
        if system_startup_completed:
            return {
                "ok":
                    True,

                "message":
                    "系统组件已经启动"
            }

        system_startup_completed = (
            True
        )

    print("=" * 76)

    print(
        "曜衡 AI 投研台：正在启动系统组件"
    )

    print("=" * 76)

    scheduler.start()

    run_engine()

    universe_manager.start_universe_engine()

    start_market_data_background()

    market_data.start_dynamic_snapshot_engine()

    market_signal.start_signal_engine()

    start_signal_store_engine()

    start_realtime_overlay_engine()

    simulated_portfolio.start_simulated_portfolio_worker()

    start_initial_history_backfill()

    print(
        ">>> 系统组件启动完成"
    )

    print(
        ">>> 历史分钟线补漏将在后台自动执行"
    )

    print(
        ">>> 盘中实时决策叠加层已启动"
    )

    print(
        ">>> 模拟持仓账本已启动"
    )

    print(
        ">>> 资讯事件评分自动刷新已启动"
    )

    print(
        ">>> 管理写接口保护：",
        (
            "已启用"

            if admin_token_configured()

            else "未配置 ADMIN_TOKEN，写接口默认关闭"
        )
    )

    print(
        ">>> 实时连接控制接口：",
        (
            "已启用"

            if realtime_control_token_configured()

            else "未配置 REALTIME_CONTROL_TOKEN"
        )
    )

    print("=" * 76)

    return {
        "ok":
            True,

        "message":
            "曜衡 AI 投研台已启动"
    }


@app.on_event(
    "startup"
)
def app_startup():
    start_system_components()


@app.on_event(
    "shutdown"
)
def app_shutdown():
    stop_realtime_overlay_engine()


# ============================================================
# Dashboard 页面
# ============================================================

@app.get(
    "/"
)
def dashboard(
    request: Request
):
    return templates.TemplateResponse(
        request=
            request,

        name=
            "dashboard.html",

        context={
            "system_name":
                SYSTEM_NAME
        }
    )


# ============================================================
# API：Railway Volume / data 存储管理
#
# 当前阶段只开放：
# - 存储状态扫描
# - 清理计划
# - 写入 storage_status.json
# - dry-run 清理预演
#
# 暂不开放真实删除接口，避免误删关键研究数据。
# ============================================================

@app.get(
    "/api/storage/status"
)
def storage_status(
    max_candidates: int = 80
):
    clean_limit = max(
        1,

        min(
            safe_int(
                max_candidates,
                80
            ),

            300
        )
    )

    return JSONResponse(
        storage_manager
        .get_storage_status(
            max_candidates=
                clean_limit
        )
    )


@app.get(
    "/api/storage/cleanup-plan"
)
def storage_cleanup_plan(
    max_candidates: int = 200
):
    clean_limit = max(
        1,

        min(
            safe_int(
                max_candidates,
                200
            ),

            1000
        )
    )

    return JSONResponse(
        storage_manager
        .get_cleanup_plan(
            max_candidates=
                clean_limit
        )
    )


@app.post(
    "/api/storage/write-status"
)
def storage_write_status(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            storage_manager
            .write_storage_status_file()
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "写入 storage_status.json 失败",

            "detail":
                repr(
                    exc
                )
        })


@app.post(
    "/api/storage/cleanup-dry-run"
)
def storage_cleanup_dry_run(
    request: Request,
    limit: int = 200
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                200
            ),

            1000
        )
    )

    try:
        return JSONResponse(
            storage_manager
            .run_cleanup(
                dry_run=
                    True,

                limit=
                    clean_limit
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "存储清理 dry-run 失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# API：行业 / 主题地图与主题强度评分
#
# 当前阶段：
# - 只读接口
# - 不接东方财富
# - 不接 AI
# - 基于 theme_universe.py 的多层行业地图
# - 基于现有 market_snapshot 与 market_signal 计算行情确认分
# ============================================================

@app.get(
    "/api/themes/universe"
)
def themes_universe():
    try:
        return JSONResponse(
            theme_universe
            .get_theme_universe_snapshot()
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取行业主题地图失败",

            "detail":
                repr(
                    exc
                ),

            "major_themes":
                [],

            "subthemes":
                []
        })


@app.get(
    "/api/themes/tree"
)
def themes_tree():
    try:
        return JSONResponse({
            "ok":
                True,

            "module":
                "theme_universe",

            "module_version":
                theme_universe.MODULE_VERSION,

            "research_mode":
                "simulation_only",

            "theme_tree":
                theme_universe
                .get_theme_tree()
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取行业主题树失败",

            "detail":
                repr(
                    exc
                ),

            "theme_tree":
                {}
        })


@app.get(
    "/api/themes/strength"
)
def themes_strength(
    persist: bool = False
):
    try:
        market_rows = (
            market_snapshot_rows()
        )

        signal_rows = (
            market_signal
            .get_signal_snapshot()
        )

        try:
            event_scores = (
                event_scoring_engine
                .get_active_theme_event_scores(
                    max_age_hours=
                        168,

                    include_decayed=
                        True
                )
            )

        except Exception as event_exc:
            print(
                ">>> 事件评分读取失败，已降级为空事件分：",
                repr(
                    event_exc
                )
            )

            event_scores = []

        snapshot = (
            theme_strength_engine
            .build_theme_strength_snapshot(
                market_rows=
                    market_rows,

                signal_rows=
                    signal_rows,

                event_scores=
                    event_scores,

                persist=
                    persist
            )
        )

        snapshot[
            "event_score_count"
        ] = len(
            event_scores
        )

        snapshot[
            "message"
        ] = (
            "主题强度评分读取成功。当前版本已接入事件评分；"
            "若 event_score_count 为 0，说明资讯事件分尚未生成或已衰减失效。"
        )

        return JSONResponse(
            snapshot
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "计算主题强度评分失败",

            "detail":
                repr(
                    exc
                ),

            "major_themes":
                [],

            "subthemes":
                []
        })


@app.get(
    "/api/themes/coverage-audit"
)
def themes_coverage_audit(
    persist: bool = False
):
    try:
        market_rows = (
            market_snapshot_rows()
        )

        audit = (
            theme_coverage_audit
            .build_theme_coverage_audit(
                market_rows=
                    market_rows,

                persist=
                    persist
            )
        )

        audit[
            "message"
        ] = (
            "主题覆盖审计读取成功。该接口用于检查行情池股票是否被主题体系正确归类，"
            "避免漏掉代表性股票导致热力图失真。"
        )

        return JSONResponse(
            audit
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "主题覆盖审计失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "unmapped_symbols":
                [],

            "representative_findings":
                [],

            "recommendations":
                []
        })


@app.get(
    "/api/themes/symbol/{symbol}"
)
def themes_symbol_lookup(
    symbol: str
):
    clean_symbol = (
        str(
            symbol
        )
        .strip()
        .upper()
    )

    try:
        return JSONResponse({
            "ok":
                True,

            "symbol":
                clean_symbol,

            "themes":
                theme_universe
                .find_symbol_themes(
                    clean_symbol
                )
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "股票主题反查失败",

            "detail":
                repr(
                    exc
                ),

            "symbol":
                clean_symbol,

            "themes":
                []
        })


# ============================================================
# API：资讯事件评分
#
# 目的：
# - 把新闻 / 事件转换为可衰减、可解释、可聚合的主题事件分。
# - 当前仅用于研究模拟，不构成任何真实交易建议。
# ============================================================

@app.get(
    "/api/events/scores"
)
def events_scores(
    max_age_hours: int = 168,
    persist: bool = False
):
    clean_max_age_hours = max(
        1,

        min(
            safe_int(
                max_age_hours,
                168
            ),

            720
        )
    )

    try:
        return JSONResponse(
            event_scoring_engine
            .build_event_score_snapshot(
                max_age_hours=
                    clean_max_age_hours,

                include_decayed=
                    True,

                persist=
                    persist
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "事件评分读取失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "event_scores":
                [],

            "active_events":
                [],

            "decayed_events":
                []
        })


@app.get(
    "/api/events/latest"
)
def events_latest():
    try:
        return JSONResponse(
            event_scoring_engine
            .build_event_score_snapshot(
                max_age_hours=
                    168,

                include_decayed=
                    True,

                persist=
                    False
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "最新事件评分读取失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "event_scores":
                []
        })


@app.post(
    "/api/events/manual"
)
def events_manual(
    payload: EventManualRequest,
    request: Request,
    persist: bool = True
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        if hasattr(
            payload,
            "model_dump"
        ):
            event_payload = (
                payload
                .model_dump()
            )

        else:
            event_payload = (
                payload
                .dict()
            )

        if (
            not event_payload.get(
                "summary"
            )
            and
            event_payload.get(
                "content"
            )
        ):
            event_payload[
                "summary"
            ] = event_payload.get(
                "content",
                ""
            )

        return JSONResponse(
            event_scoring_engine
            .score_manual_event(
                event=
                    event_payload,

                persist=
                    persist
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "手动事件评分失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# 内部 Alpha 库公开状态
#
# 只读取快照状态，不暴露敏感信息。
# ============================================================

def get_internal_alpha_library_public_status():
    latest_file = getattr(
        internal_alpha_library,
        "LATEST_INTERNAL_ALPHA_FILE",
        None
    )

    file_exists = (
        latest_file is not None
        and
        latest_file.exists()
    )

    latest_generated_at = "--"
    latest_ok = False
    latest_message = "尚未生成内部 Alpha 库快照"
    alpha_definition_count = 0
    internal_alpha_count = 0
    worldquant_brain_count = 0
    bridge_candidate_count = 0
    symbol_alpha_score_count = 0

    if file_exists:
        try:
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            summary = payload.get(
                "summary",
                {}
            )

            latest_generated_at = payload.get(
                "generated_at",
                "--"
            )

            latest_ok = bool(
                payload.get(
                    "ok"
                )
            )

            latest_message = payload.get(
                "message",
                "已有最近一次内部 Alpha 库快照"
            )

            alpha_definition_count = summary.get(
                "alpha_definition_count",
                0
            )

            internal_alpha_count = summary.get(
                "internal_alpha_count",
                0
            )

            worldquant_brain_count = summary.get(
                "worldquant_brain_count",
                0
            )

            bridge_candidate_count = summary.get(
                "bridge_candidate_count",
                0
            )

            symbol_alpha_score_count = summary.get(
                "symbol_alpha_score_count",
                0
            )

        except Exception as exc:
            latest_message = (
                "最近一次内部 Alpha 库快照读取失败："
                +
                repr(
                    exc
                )
            )

    return {
        "module_version":
            getattr(
                internal_alpha_library,
                "MODULE_VERSION",
                "--"
            ),

        "research_mode":
            getattr(
                internal_alpha_library,
                "RESEARCH_MODE",
                "simulation_only"
            ),

        "latest_file_exists":
            file_exists,

        "latest_file_path":
            str(
                latest_file
            )
            if latest_file is not None
            else "--",

        "latest_ok":
            latest_ok,

        "latest_generated_at":
            latest_generated_at,

        "latest_message":
            latest_message,

        "alpha_definition_count":
            alpha_definition_count,

        "internal_alpha_count":
            internal_alpha_count,

        "worldquant_brain_count":
            worldquant_brain_count,

        "bridge_candidate_count":
            bridge_candidate_count,

        "symbol_alpha_score_count":
            symbol_alpha_score_count
    }



# ============================================================
# 内部 Alpha 回测公开状态
#
# 只展示回测报告状态，不执行真实交易。
# ============================================================

def get_internal_alpha_backtest_public_status():
    latest_file = getattr(
        alpha_backtest,
        "LATEST_REPORT_FILE",
        None
    )

    file_exists = (
        latest_file is not None
        and
        latest_file.exists()
    )

    latest_generated_at = "--"
    latest_ok = False
    latest_message = "尚未生成内部 Alpha 回测报告"
    overall_status = "not_ready"
    ready_horizon_count = 0
    ready_horizons = []
    best_horizon = "--"

    if file_exists:
        try:
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            summary = payload.get(
                "summary",
                {}
            )

            latest_generated_at = payload.get(
                "generated_at",
                "--"
            )

            latest_ok = bool(
                payload.get(
                    "ok"
                )
            )

            latest_message = payload.get(
                "message",
                "已有最近一次内部 Alpha 回测报告"
            )

            overall_status = summary.get(
                "overall_status",
                "not_ready"
            )

            ready_horizon_count = summary.get(
                "ready_horizon_count",
                0
            )

            ready_horizons = summary.get(
                "ready_horizons",
                []
            )

            best_horizon = summary.get(
                "best_horizon",
                "--"
            )

        except Exception as exc:
            latest_message = (
                "最近一次内部 Alpha 回测报告读取失败："
                +
                repr(
                    exc
                )
            )

    return {
        "module_version":
            getattr(
                alpha_backtest,
                "MODULE_VERSION",
                "--"
            ),

        "latest_file_exists":
            file_exists,

        "latest_file_path":
            str(
                latest_file
            )
            if latest_file is not None
            else "--",

        "latest_ok":
            latest_ok,

        "latest_generated_at":
            latest_generated_at,

        "latest_message":
            latest_message,

        "overall_status":
            overall_status,

        "ready_horizon_count":
            ready_horizon_count,

        "ready_horizons":
            ready_horizons,

        "best_horizon":
            best_horizon
    }


# ============================================================
# API：基础状态
# ============================================================

@app.get(
    "/api/runtime"
)
def runtime():
    return JSONResponse({
        "portfolio":
            portfolio,

        "stream":
            research_stream,

        "engine_enabled":
            engine_enabled,

        "demo_mode":
            True,

        "demo_message":
            "当前 Research Stream 为随机演示数据，不代表真实策略输出"
    })


@app.get(
    "/api/security/status"
)
def security_status():
    return JSONResponse({
        "ok":
            True,

        "admin_token_configured":
            admin_token_configured(),

        "realtime_control_token_configured":
            realtime_control_token_configured(),

        "write_api_protected":
            True
    })


@app.get(
    "/api/system/status"
)
def system_status():
    return JSONResponse({
        "ok":
            True,

        "system_name":
            SYSTEM_NAME,

        "uptime_seconds":
            uptime_seconds(),

        "pipeline_enabled":
            pipeline_enabled,

        "engine_enabled":
            engine_enabled,

        "alpha_factory_enabled":
            alpha_factory_enabled,

        "candidate_scanner_enabled":
            candidate_scanner_enabled,

        "auto_mutator_enabled":
            auto_mutator_enabled,

        "security": {
            "admin_token_configured":
                admin_token_configured(),

            "realtime_control_token_configured":
                realtime_control_token_configured(),

            "write_api_protected":
                True
        },

        "dispatcher": {
            "interval_seconds":
                DISPATCH_INTERVAL_SECONDS,

            "pending_count":
                dispatcher.pending_count(),

            "retry_waiting_count":
                dispatcher.retry_waiting_count(),

            "results":
                dispatcher.results
        },

        "universe":
            universe_manager
            .get_universe_status(),

        "signal_store":
            get_signal_store_status(),

        "history_backfill":
            history_backfill
            .get_backfill_status(),

        "history_backfill_automation":
            get_history_backfill_automation_status(),

        "event_scoring_automation":
            get_event_scoring_automation_status(),

        "realtime_control":
            public_realtime_control_status(),

        "realtime_decision_overlay":
            get_realtime_overlay_status(),

        "simulated_portfolio":
            simulated_portfolio
            .get_simulated_portfolio_status(),

        "storage_manager": {
            "enabled":
                True,

            "module_version":
                storage_manager.MODULE_VERSION,

            "message":
                "存储管理模块已接入；完整扫描请调用 /api/storage/status"
        },

        "theme_engine": {
            "enabled":
                True,

            "theme_universe_version":
                theme_universe.MODULE_VERSION,

            "theme_strength_engine_version":
                theme_strength_engine.MODULE_VERSION,

            "theme_coverage_audit_version":
                theme_coverage_audit.MODULE_VERSION,

            "event_scoring_engine_version":
                getattr(
                    event_scoring_engine,
                    "MODULE_VERSION",
                    "--"
                ),


            "message":
                "行业主题分层、主题强度评分与主题覆盖审计模块已接入；完整数据请调用 /api/themes/universe、/api/themes/strength 和 /api/themes/coverage-audit"
        },

        "event_scoring_engine": {
            "enabled":
                True,

            "module_version":
                getattr(
                    event_scoring_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    event_scoring_engine,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "message":
                "事件评分引擎已接入；完整事件分请调用 /api/events/scores"
        },


        "internal_alpha_library": {
            "enabled":
                True,

            "module_version":
                getattr(
                    internal_alpha_library,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    internal_alpha_library,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "status":
                get_internal_alpha_library_public_status(),

            "message":
                "曜衡内部 Alpha 库已接入；完整数据请调用 /api/internal-alpha-library/latest 或 /api/internal-alpha-library/refresh"
        },


        "data_quality": {
            "enabled":
                True,

            "module_version":
                getattr(
                    data_quality,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "数据质量检查模块已接入；完整数据请调用 /api/data-quality/latest 或 /api/data-quality/refresh"
        },


        "alpha_idea_library": {
            "enabled":
                True,

            "module_version":
                getattr(
                    alpha_idea_library,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "Alpha 候选思路库已接入；完整数据请调用 /api/alpha-idea-library/latest 或 /api/alpha-idea-library/refresh"
        },


        "alpha_forward_tracker": {
            "enabled":
                True,

            "module_version":
                getattr(
                    alpha_forward_tracker,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "Alpha forward test 台账已接入；完整数据请调用 /api/alpha-forward-tracker/latest、/api/alpha-forward-tracker/refresh 或 /api/alpha-forward-tracker/due"
        },


        "alpha_selection_engine": {
            "enabled":
                True,

            "module_version":
                getattr(
                    alpha_selection_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    alpha_selection_engine,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "message":
                "Alpha 候选筛选引擎已接入；完整数据请调用 /api/alpha-selection/latest 或 /api/alpha-selection/refresh"
        },




        "strategy_module_registry": {
            "enabled":
                True,

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    strategy_module_registry,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "message":
                "策略模块注册表已接入；完整数据请调用 /api/strategy-modules/latest、/api/strategy-modules/refresh 或 /api/strategy-modules/portfolio-ready"
        },


        "module_correlation": {
            "enabled":
                True,

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    module_correlation,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "status":
                module_correlation
                .get_module_correlation_status(),

            "message":
                "策略模块相关性评估已接入；完整数据请调用 /api/module-correlation/latest、/api/module-correlation/refresh、/api/module-correlation/pairs、/api/module-correlation/portfolio-ready 或 /api/module-correlation/weight-caps"
        },


        "internal_alpha_backtest": {
            "enabled":
                True,

            "module_version":
                getattr(
                    alpha_backtest,
                    "MODULE_VERSION",
                    "--"
                ),

            "status":
                get_internal_alpha_backtest_public_status(),

            "message":
                "内部 Alpha 回测引擎已接入；完整数据请调用 /api/internal-alpha-backtest/latest、/api/internal-alpha-backtest/status 或 /api/internal-alpha-backtest/refresh"
        },


        "decision_fusion_engine": {
            "enabled":
                True,

            "module_version":
                getattr(
                    decision_fusion_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    decision_fusion_engine,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "status":
                get_decision_fusion_public_status(),

            "message":
                "融合决策层已接入；完整数据请调用 /api/decision-fusion/latest、/api/decision-fusion/status 或 /api/decision-fusion/refresh"
        },


        "decision_engine": {
            "enabled":
                True,

            "module_version":
                getattr(
                    decision_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    decision_engine,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "status":
                get_decision_engine_public_status(),

            "message":
                "每日研究模拟决策单引擎已接入；完整数据请调用 /api/decision/daily、/api/decision/latest 或 /api/decision/refresh"
        },


        "stats":
            runtime_stats
    })


# ============================================================
# API：动态股票池
# ============================================================

@app.get(
    "/api/universe/status"
)
def universe_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            universe_manager
            .get_universe_status(),

        "groups":
            universe_manager
            .get_universe_groups(),

        "symbols":
            universe_manager
            .get_scan_universe()
    })


@app.post(
    "/api/universe/refresh"
)
def universe_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        result = (
            universe_manager
            .refresh_universe()
        )

        snapshot_result = (
            market_data
            .refresh_dynamic_snapshots()
        )

        market_signal.refresh_signals()

        save_signal_store_snapshot()

        refresh_realtime_overlay_once()

        return JSONResponse({
            "ok":
                result.get(
                    "ok",
                    False
                ),

            "message":
                result.get(
                    "message",
                    "动态股票池刷新完成"
                ),

            "universe":
                result,

            "dynamic_snapshot":
                snapshot_result
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "动态股票池刷新失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# API：Alpaca 市场行情
# ============================================================

@app.get(
    "/api/market/status"
)
def market_status():
    return JSONResponse({
        "ok":
            True,

        "thread_started":
            market_thread_started,

        "credentials_ready":
            market_data
            .credentials_ready(),

        "status":
            public_market_stream_status(),

        "universe":
            universe_manager
            .get_universe_status()
    })


@app.get(
    "/api/market/snapshot"
)
def market_snapshot():
    rows = (
        market_snapshot_rows()
    )

    ready_count = sum(
        1

        for item in rows

        if (
            item.get(
                "updated_at"
            )
            not in [
                None,
                "",
                "--"
            ]

            and

            safe_float(
                item.get(
                    "price"
                ),
                0.0
            ) > 0
        )
    )

    return JSONResponse({
        "ok":
            True,

        "status":
            public_market_stream_status(),

        "watchlist_count":
            len(
                rows
            ),

        "core_watchlist_count":
            len(
                market_data.WATCHLIST
            ),

        "ready_count":
            ready_count,

        "rows":
            rows
    })


@app.post(
    "/api/market/refresh"
)
def refresh_market(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        universe_result = (
            universe_manager
            .refresh_universe()
        )

        market_result = (
            market_data
            .refresh_market_data()
        )

        market_signal.refresh_signals()

        save_signal_store_snapshot()

        refresh_realtime_overlay_once()

        return JSONResponse({
            "ok":
                market_result.get(
                    "ok",
                    False
                ),

            "message":
                market_result.get(
                    "message",
                    "市场行情刷新完成"
                ),

            "universe":
                universe_result,

            "market":
                market_result
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新市场行情失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# API：市场信号引擎
# ============================================================

@app.get(
    "/api/signals/status"
)
def signal_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            market_signal
            .get_signal_engine_status(),

        "summary":
            market_signal
            .get_signal_summary(),

        "store":
            get_signal_store_status()
    })


@app.get(
    "/api/signals/snapshot"
)
def signal_snapshot():
    rows = (
        market_signal
        .get_signal_snapshot()
    )

    valid_rows = [
        item

        for item in rows

        if safe_float(
            item.get(
                "price"
            ),
            0.0
        ) > 0
    ]

    waiting_for_market_data = (
        len(
            valid_rows
        )
        ==
        0
    )

    return JSONResponse({
        "ok":
            True,

        "waiting_for_market_data":
            waiting_for_market_data,

        "message":
            (
                "等待行情初始化"

                if waiting_for_market_data

                else "市场信号读取成功"
            ),

        "status":
            market_signal
            .get_signal_engine_status(),

        "summary":
            market_signal
            .get_signal_summary(),

        "rows":
            valid_rows
    })


@app.post(
    "/api/signals/refresh"
)
def refresh_signal_snapshot(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        result = (
            market_signal
            .refresh_signals()
        )

        valid_rows = [
            item

            for item in result.get(
                "rows",
                []
            )

            if safe_float(
                item.get(
                    "price"
                ),
                0.0
            ) > 0
        ]

        if not valid_rows:
            return JSONResponse({
                "ok":
                    False,

                "message":
                    "行情缓存尚未准备完成，请稍后再试",

                "rows":
                    [],

                "summary":
                    result.get(
                        "summary",
                        {}
                    )
            })

        store_result = (
            save_signal_store_snapshot()
        )

        overlay_result = (
            refresh_realtime_overlay_once()
        )

        return JSONResponse({
            "ok":
                True,

            "message":
                result.get(
                    "message",
                    "市场信号刷新成功"
                ),

            "rows":
                valid_rows,

            "summary":
                result.get(
                    "summary",
                    {}
                ),

            "store":
                store_result,

            "realtime_decision_overlay":
                overlay_result
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新市场信号失败",

            "detail":
                repr(
                    exc
                )
        })


@app.post(
    "/api/signals/start"
)
def start_signal_engine(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    signal_result = (
        market_signal
        .start_signal_engine()
    )

    store_result = (
        start_signal_store_engine()
    )

    overlay_result = (
        start_realtime_overlay_engine()
    )

    return JSONResponse({
        "ok":
            signal_result.get(
                "ok",
                False
            ),

        "message":
            signal_result.get(
                "message",
                "市场信号引擎已启动"
            ),

        "signal":
            signal_result,

        "store":
            store_result,

        "realtime_decision_overlay":
            overlay_result
    })


@app.post(
    "/api/signals/stop"
)
def stop_signal_engine(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        market_signal
        .stop_signal_engine()
    )


# ============================================================
# API：市场信号历史存储
# ============================================================

@app.get(
    "/api/signal-store/status"
)
def signal_store_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_signal_store_status()
    })


@app.post(
    "/api/signal-store/start"
)
def signal_store_start(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        start_signal_store_engine()
    )


@app.post(
    "/api/signal-store/stop"
)
def signal_store_stop(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        stop_signal_store_engine()
    )


@app.post(
    "/api/signal-store/save-now"
)
def signal_store_save_now(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        save_signal_store_snapshot()
    )


@app.get(
    "/api/signal-store/recent"
)
def signal_store_recent(
    limit: int = 50
):
    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                50
            ),

            2000
        )
    )

    return JSONResponse(
        signal_store
        .load_history(
            limit=
                clean_limit
        )
    )


@app.get(
    "/api/signal-store/symbol/{symbol}"
)
def signal_store_symbol_history(
    symbol: str,
    limit: int = 200
):
    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                200
            ),

            5000
        )
    )

    return JSONResponse(
        signal_store
        .get_symbol_history(
            symbol=
                str(
                    symbol
                )
                .strip()
                .upper(),

            limit=
                clean_limit
        )
    )


# ============================================================
# API：历史分钟线自动补漏
# ============================================================

@app.get(
    "/api/history-backfill/status"
)
def history_backfill_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            history_backfill
            .get_backfill_status(),

        "automation":
            get_history_backfill_automation_status()
    })


@app.post(
    "/api/history-backfill/run-now"
)
def history_backfill_run_now(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    if history_backfill.get_backfill_status().get(
        "running"
    ):
        return JSONResponse({
            "ok":
                False,

            "message":
                "历史分钟线补漏任务正在运行，请稍后再试"
        })

    trigger_background(
        run_history_backfill
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "历史分钟线补漏任务已经在后台启动"
    })

# ============================================================
# API：历史研究指标
#
# 只读取 data/raw_bars 中已经保存的分钟线。
# 不修改 WebSocket，不主动触发补漏。
# ============================================================

@app.get(
    "/api/historical-research/status"
)
def historical_research_status():
    return JSONResponse(
        historical_research
        .get_research_status()
    )


@app.get(
    "/api/historical-research/snapshot"
)
def historical_research_snapshot(
    window_days: int = 90,
    limit: int = 100
):
    return JSONResponse(
        historical_research
        .get_historical_research_snapshot(
            window_days=
                window_days,

            limit=
                limit
        )
    )


# ============================================================
# API：曜衡内部 Alpha 库
#
# 只用于研究模拟，不执行真实交易。
# ============================================================

def load_latest_internal_alpha_library():
    try:
        latest_file = getattr(
            internal_alpha_library,
            "LATEST_INTERNAL_ALPHA_FILE",
            None
        )

        if (
            latest_file is not None
            and
            latest_file.exists()
        ):
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            return {
                "ok":
                    True,

                "message":
                    "最近一次内部 Alpha 库快照读取成功",

                "from_cache":
                    True,

                "alpha_library":
                    payload,

                "status":
                    get_internal_alpha_library_public_status()
            }

        report = (
            internal_alpha_library
            .build_internal_alpha_library_snapshot(
                persist=
                    True
            )
        )

        return {
            "ok":
                bool(
                    report.get(
                        "ok",
                        True
                    )
                ),

            "message":
                "内部 Alpha 库快照不存在，已自动生成",

            "from_cache":
                False,

            "alpha_library":
                report,

            "status":
                get_internal_alpha_library_public_status()
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "读取内部 Alpha 库失败",

            "detail":
                repr(
                    exc
                ),

            "alpha_library":
                None,

            "status":
                get_internal_alpha_library_public_status()
        }


def refresh_internal_alpha_library_snapshot(
    window_days: int = 30,
    limit: int = 100
):
    clean_window_days = max(
        5,

        min(
            safe_int(
                window_days,
                30
            ),

            365
        )
    )

    clean_limit = max(
        10,

        min(
            safe_int(
                limit,
                100
            ),

            500
        )
    )

    try:
        report = (
            internal_alpha_library
            .build_internal_alpha_library_snapshot(
                window_days=
                    clean_window_days,

                limit=
                    clean_limit,

                persist=
                    True
            )
        )

        return {
            "ok":
                bool(
                    report.get(
                        "ok",
                        True
                    )
                ),

            "message":
                report.get(
                    "message",
                    "内部 Alpha 库快照已刷新"
                ),

            "from_cache":
                False,

            "alpha_library":
                report,

            "status":
                get_internal_alpha_library_public_status()
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "刷新内部 Alpha 库失败",

            "detail":
                repr(
                    exc
                ),

            "alpha_library":
                None,

            "status":
                get_internal_alpha_library_public_status()
        }


@app.get(
    "/api/internal-alpha-library/status"
)
def internal_alpha_library_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_internal_alpha_library_public_status()
    })


@app.get(
    "/api/internal-alpha-library/latest"
)
def internal_alpha_library_latest():
    return JSONResponse(
        load_latest_internal_alpha_library()
    )


@app.post(
    "/api/internal-alpha-library/refresh"
)
def internal_alpha_library_refresh(
    request: Request,
    window_days: int = 30,
    limit: int = 100
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        refresh_internal_alpha_library_snapshot(
            window_days=
                window_days,

            limit=
                limit
        )
    )




# ============================================================
# API：数据质量 / Alpha 候选池 / Alpha Forward Test
#
# 当前阶段：
# - 只用于研究模拟。
# - 不执行真实交易。
# - refresh 属于写入 data/ 快照文件，因此需要 ADMIN_TOKEN。
# ============================================================

@app.get(
    "/api/data-quality/latest"
)
def data_quality_latest():
    return JSONResponse(
        data_quality
        .get_data_quality_latest()
    )


@app.post(
    "/api/data-quality/refresh"
)
def data_quality_refresh(
    request: Request,
    window_days: int = 180,
    max_files: int = 800,
    max_rows_per_file: int = 20000
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    clean_window_days = max(
        30,

        min(
            safe_int(
                window_days,
                180
            ),

            730
        )
    )

    clean_max_files = max(
        20,

        min(
            safe_int(
                max_files,
                800
            ),

            5000
        )
    )

    clean_max_rows_per_file = max(
        1000,

        min(
            safe_int(
                max_rows_per_file,
                20000
            ),

            200000
        )
    )

    try:
        return JSONResponse(
            data_quality
            .build_data_quality_snapshot(
                window_days=
                    clean_window_days,

                max_files=
                    clean_max_files,

                max_rows_per_file=
                    clean_max_rows_per_file,

                write_file=
                    True
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新数据质量快照失败",

            "detail":
                repr(
                    exc
                )
        })


@app.get(
    "/api/alpha-idea-library/latest"
)
def alpha_idea_library_latest():
    return JSONResponse(
        alpha_idea_library
        .get_alpha_idea_library_latest()
    )


@app.post(
    "/api/alpha-idea-library/refresh"
)
def alpha_idea_library_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            alpha_idea_library
            .build_alpha_idea_library_snapshot(
                write_file=
                    True
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新 Alpha 候选思路库失败",

            "detail":
                repr(
                    exc
                )
        })


@app.get(
    "/api/alpha-forward-tracker/latest"
)
def alpha_forward_tracker_latest():
    return JSONResponse(
        alpha_forward_tracker
        .get_alpha_forward_tracker_latest()
    )


@app.get(
    "/api/alpha-forward-tracker/due"
)
def alpha_forward_tracker_due():
    try:
        rows = (
            alpha_forward_tracker
            .due_observations()
        )

        return JSONResponse({
            "ok":
                True,

            "module":
                "alpha_forward_tracker",

            "module_version":
                getattr(
                    alpha_forward_tracker,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "已读取今日到期的 Alpha forward test 观察任务",

            "due_observation_count":
                len(
                    rows
                ),

            "rows":
                rows
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取到期 Alpha forward test 观察任务失败",

            "detail":
                repr(
                    exc
                ),

            "rows":
                []
        })


@app.post(
    "/api/alpha-forward-tracker/refresh"
)
def alpha_forward_tracker_refresh(
    request: Request,
    deduplicate_against_latest: bool = False
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            alpha_forward_tracker
            .build_alpha_forward_tracker_snapshot(
                write_file=
                    True,

                append_history=
                    True,

                deduplicate_against_latest=
                    deduplicate_against_latest
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新 Alpha forward test 台账失败",

            "detail":
                repr(
                    exc
                )
        })



# ============================================================
# API：Alpha 候选筛选
#
# 当前阶段：
# - 读取 alpha_selection_engine.py 生成的 Alpha 评分与筛选结果。
# - latest 为只读接口。
# - refresh 会重新计算并写入 data/alpha_selection，因此需要 ADMIN_TOKEN。
# - 只用于研究模拟，不执行真实交易。
# ============================================================

def load_latest_alpha_selection():
    try:
        latest_file = getattr(
            alpha_selection_engine,
            "LATEST_SELECTION_FILE",
            None
        )

        if latest_file is None:
            latest_file = getattr(
                alpha_selection_engine,
                "LATEST_ALPHA_SELECTION_FILE",
                None
            )

        if latest_file is None:
            latest_file = getattr(
                alpha_selection_engine,
                "LATEST_REPORT_FILE",
                None
            )

        if (
            latest_file is not None
            and
            latest_file.exists()
        ):
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            return {
                "ok":
                    True,

                "module":
                    "alpha_selection_engine",

                "module_version":
                    getattr(
                        alpha_selection_engine,
                        "MODULE_VERSION",
                        "--"
                    ),

                "message":
                    "最近一次 Alpha 候选筛选结果读取成功",

                "from_cache":
                    True,

                "latest_file_exists":
                    True,

                "latest_file":
                    str(
                        latest_file
                    ),

                "selection":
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
                "alpha_selection_engine",

            "module_version":
                getattr(
                    alpha_selection_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "尚未生成 Alpha 候选筛选结果",

            "latest_file_exists":
                False,

            "selection":
                None,

            "summary":
                {}
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "alpha_selection_engine",

            "module_version":
                getattr(
                    alpha_selection_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取 Alpha 候选筛选结果失败",

            "detail":
                repr(
                    exc
                ),

            "selection":
                None,

            "summary":
                {}
        }


def refresh_alpha_selection_snapshot():
    try:
        if hasattr(
            alpha_selection_engine,
            "build_alpha_selection_snapshot"
        ):
            try:
                return (
                    alpha_selection_engine
                    .build_alpha_selection_snapshot(
                        write_file=
                            True
                    )
                )

            except TypeError:
                return (
                    alpha_selection_engine
                    .build_alpha_selection_snapshot()
                )

        if hasattr(
            alpha_selection_engine,
            "run_alpha_selection"
        ):
            return (
                alpha_selection_engine
                .run_alpha_selection()
            )

        if hasattr(
            alpha_selection_engine,
            "select_alpha_candidates"
        ):
            return (
                alpha_selection_engine
                .select_alpha_candidates()
            )

        return {
            "ok":
                False,

            "module":
                "alpha_selection_engine",

            "module_version":
                getattr(
                    alpha_selection_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "alpha_selection_engine 未暴露可调用的刷新函数",

            "available_functions":
                [
                    name
                    for name in dir(
                        alpha_selection_engine
                    )
                    if (
                        "selection" in name
                        or
                        "select" in name
                        or
                        "build" in name
                        or
                        "run" in name
                    )
                ]
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "alpha_selection_engine",

            "module_version":
                getattr(
                    alpha_selection_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "刷新 Alpha 候选筛选结果失败",

            "detail":
                repr(
                    exc
                )
        }


@app.get(
    "/api/alpha-selection/latest"
)
def alpha_selection_latest():
    return JSONResponse(
        load_latest_alpha_selection()
    )


@app.post(
    "/api/alpha-selection/refresh"
)
def alpha_selection_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        refresh_alpha_selection_snapshot()
    )





# === YAOHENG_STRATEGY_MODULE_REGISTRY_API_START ===
# ============================================================
# API：策略模块注册表
#
# 当前阶段：
# - 只用于研究模拟。
# - latest / portfolio-ready / detail 为只读接口。
# - refresh 会重新生成并写入 data/strategy_module_registry，因此需要 ADMIN_TOKEN。
# - 该模块是 portfolio_allocator.py 和后续 strategy_review.py 的上游。
# ============================================================

def load_latest_strategy_module_registry_snapshot():
    try:
        if hasattr(
            strategy_module_registry,
            "get_strategy_module_registry_latest"
        ):
            return (
                strategy_module_registry
                .get_strategy_module_registry_latest()
            )

        if hasattr(
            strategy_module_registry,
            "load_latest_strategy_module_registry"
        ):
            return (
                strategy_module_registry
                .load_latest_strategy_module_registry()
            )

        latest_file = (
            getattr(
                strategy_module_registry,
                "LATEST_REGISTRY_FILE",
                None
            )
            or
            getattr(
                strategy_module_registry,
                "LATEST_STRATEGY_MODULE_FILE",
                None
            )
            or
            getattr(
                strategy_module_registry,
                "LATEST_FILE",
                None
            )
        )

        if (
            latest_file is not None
            and
            latest_file.exists()
        ):
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            return {
                "ok":
                    True,

                "module":
                    "strategy_module_registry",

                "module_version":
                    getattr(
                        strategy_module_registry,
                        "MODULE_VERSION",
                        "--"
                    ),

                "message":
                    "最近一次策略模块注册表读取成功",

                "from_cache":
                    True,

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
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "尚未生成策略模块注册表",

            "from_cache":
                False,

            "registry":
                None,

            "summary":
                {}
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取策略模块注册表失败",

            "detail":
                repr(
                    exc
                ),

            "registry":
                None,

            "summary":
                {}
        }


def refresh_strategy_module_registry_snapshot():
    try:
        if hasattr(
            strategy_module_registry,
            "refresh_strategy_module_registry"
        ):
            return (
                strategy_module_registry
                .refresh_strategy_module_registry()
            )

        if hasattr(
            strategy_module_registry,
            "build_strategy_module_registry_snapshot"
        ):
            try:
                return (
                    strategy_module_registry
                    .build_strategy_module_registry_snapshot(
                        write_file=
                            True
                    )
                )

            except TypeError:
                return (
                    strategy_module_registry
                    .build_strategy_module_registry_snapshot()
                )

        if hasattr(
            strategy_module_registry,
            "build_registry_snapshot"
        ):
            return (
                strategy_module_registry
                .build_registry_snapshot()
            )

        return {
            "ok":
                False,

            "module":
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "strategy_module_registry 未暴露可调用的刷新函数",

            "available_functions":
                [
                    name
                    for name in dir(
                        strategy_module_registry
                    )
                    if (
                        "registry" in name
                        or
                        "strategy" in name
                        or
                        "build" in name
                        or
                        "refresh" in name
                        or
                        "load" in name
                    )
                ]
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "刷新策略模块注册表失败",

            "detail":
                repr(
                    exc
                )
        }


def get_strategy_module_registry_payload():
    payload = (
        load_latest_strategy_module_registry_snapshot()
    )

    registry = (
        payload.get(
            "registry"
        )
        or
        payload.get(
            "strategy_module_registry"
        )
        or
        payload
        or
        {}
    )

    return registry


def get_strategy_module_rows_from_registry_payload():
    registry = (
        get_strategy_module_registry_payload()
    )

    candidates = [
        registry.get(
            "strategy_modules"
        ),

        registry.get(
            "modules"
        ),

        registry.get(
            "rows"
        ),

        registry.get(
            "items"
        )
    ]

    for value in candidates:
        if isinstance(
            value,
            list
        ):
            return value

    return []


@app.get(
    "/api/strategy-modules/latest"
)
def strategy_modules_latest():
    return JSONResponse(
        load_latest_strategy_module_registry_snapshot()
    )


@app.post(
    "/api/strategy-modules/refresh"
)
def strategy_modules_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        refresh_strategy_module_registry_snapshot()
    )


@app.get(
    "/api/strategy-modules/portfolio-ready"
)
def strategy_modules_portfolio_ready():
    try:
        if hasattr(
            strategy_module_registry,
            "get_strategy_modules_for_portfolio"
        ):
            rows = (
                strategy_module_registry
                .get_strategy_modules_for_portfolio()
            )

        else:
            rows = [
                item
                for item in get_strategy_module_rows_from_registry_payload()
                if (
                    item.get(
                        "portfolio_ready"
                    )
                    is True
                    or
                    item.get(
                        "can_enter_portfolio"
                    )
                    is True
                    or
                    item.get(
                        "eligible_for_portfolio"
                    )
                    is True
                )
            ]

        return JSONResponse({
            "ok":
                True,

            "module":
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "research_mode":
                getattr(
                    strategy_module_registry,
                    "RESEARCH_MODE",
                    "simulation_only"
                ),

            "message":
                "已读取允许进入模拟组合配置的策略模块",

            "portfolio_ready_count":
                len(
                    rows
                ),

            "strategy_modules":
                rows
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取组合可用策略模块失败",

            "detail":
                repr(
                    exc
                ),

            "portfolio_ready_count":
                0,

            "strategy_modules":
                []
        })


@app.get(
    "/api/strategy-modules/{module_id}"
)
def strategy_module_detail(
    module_id: str
):
    try:
        clean_module_id = (
            str(
                module_id
            )
            .strip()
        )

        if hasattr(
            strategy_module_registry,
            "get_strategy_module_by_id"
        ):
            item = (
                strategy_module_registry
                .get_strategy_module_by_id(
                    clean_module_id
                )
            )

        else:
            item = None

            for row in get_strategy_module_rows_from_registry_payload():
                row_id = (
                    row.get(
                        "module_id"
                    )
                    or
                    row.get(
                        "strategy_module_id"
                    )
                    or
                    row.get(
                        "id"
                    )
                )

                if str(
                    row_id
                ) == clean_module_id:
                    item = row
                    break

        if item is None:
            return JSONResponse(
                {
                    "ok":
                        False,

                    "module":
                        "strategy_module_registry",

                    "module_version":
                        getattr(
                            strategy_module_registry,
                            "MODULE_VERSION",
                            "--"
                        ),

                    "message":
                        "未找到指定策略模块",

                    "module_id":
                        clean_module_id,

                    "strategy_module":
                        None
                },

                status_code=
                    404
            )

        return JSONResponse({
            "ok":
                True,

            "module":
                "strategy_module_registry",

            "module_version":
                getattr(
                    strategy_module_registry,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "策略模块详情读取成功",

            "module_id":
                clean_module_id,

            "strategy_module":
                item
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取策略模块详情失败",

            "detail":
                repr(
                    exc
                ),

            "module_id":
                module_id,

            "strategy_module":
                None
        })

# === YAOHENG_STRATEGY_MODULE_REGISTRY_API_END ===





# ============================================================
# API：策略模块相关性评估
#
# 当前阶段：
# - 只用于研究模拟。
# - latest / status / pairs / portfolio-ready / weight-caps 为只读接口。
# - refresh 会重新生成并写入 data/module_correlation，因此需要 ADMIN_TOKEN。
# - 该模块为 portfolio_allocator.py 提供“低相关 + 高质量”的组合输入。
# ============================================================

@app.get(
    "/api/module-correlation/status"
)
def module_correlation_status():
    try:
        return JSONResponse({
            "ok":
                True,

            "status":
                module_correlation
                .get_module_correlation_status()
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取策略模块相关性状态失败",

            "detail":
                repr(
                    exc
                ),

            "status":
                {}
        })


@app.get(
    "/api/module-correlation/latest"
)
def module_correlation_latest():
    try:
        return JSONResponse(
            module_correlation
            .get_module_correlation_latest(
                auto_build=
                    True
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "module":
                "module_correlation",

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取策略模块相关性快照失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "modules":
                [],

            "pair_correlations":
                [],

            "portfolio_ready_modules":
                [],

            "pair_weight_caps":
                [],

            "recommendations":
                []
        })


@app.get(
    "/api/module-correlation/pairs"
)
def module_correlation_pairs(
    limit: int = 80
):
    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                80
            ),

            300
        )
    )

    try:
        return JSONResponse(
            module_correlation
            .get_module_correlation_pairs(
                limit=
                    clean_limit
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "module":
                "module_correlation",

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取策略模块两两相关性失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "pair_count":
                0,

            "rows":
                []
        })


@app.get(
    "/api/module-correlation/portfolio-ready"
)
def module_correlation_portfolio_ready(
    limit: int = 80
):
    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                80
            ),

            300
        )
    )

    try:
        return JSONResponse(
            module_correlation
            .get_portfolio_ready_modules(
                limit=
                    clean_limit
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "module":
                "module_correlation",

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取低相关组合候选模块失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "row_count":
                0,

            "rows":
                []
        })


@app.get(
    "/api/module-correlation/weight-caps"
)
def module_correlation_weight_caps(
    limit: int = 80
):
    clean_limit = max(
        1,

        min(
            safe_int(
                limit,
                80
            ),

            300
        )
    )

    try:
        return JSONResponse(
            module_correlation
            .get_pair_weight_caps(
                limit=
                    clean_limit
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "module":
                "module_correlation",

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取策略模块合计权重上限失败",

            "detail":
                repr(
                    exc
                ),

            "summary":
                {},

            "row_count":
                0,

            "rows":
                []
        })


@app.post(
    "/api/module-correlation/refresh"
)
def module_correlation_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            module_correlation
            .build_module_correlation_snapshot(
                write_file=
                    True
            )
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "module":
                "module_correlation",

            "module_version":
                getattr(
                    module_correlation,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "刷新策略模块相关性快照失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# API：内部 Alpha 回测
#
# 当前阶段：
# - 只用于研究模拟。
# - latest/status 为只读接口。
# - refresh 会重新运行回测并写入 data/backtests，因此需要 ADMIN_TOKEN。
# ============================================================

@app.get(
    "/api/internal-alpha-backtest/status"
)
def internal_alpha_backtest_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_internal_alpha_backtest_public_status()
    })


@app.get(
    "/api/internal-alpha-backtest/latest"
)
def internal_alpha_backtest_latest():
    try:
        latest = (
            alpha_backtest
            .load_latest_report()
        )

        return JSONResponse({
            "ok":
                bool(
                    latest.get(
                        "ok",
                        False
                    )
                ),

            "message":
                latest.get(
                    "message",
                    "内部 Alpha 回测报告读取完成"
                ),

            "from_cache":
                True,

            "backtest":
                latest,

            "status":
                get_internal_alpha_backtest_public_status()
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "读取内部 Alpha 回测报告失败",

            "detail":
                repr(
                    exc
                ),

            "backtest":
                None,

            "status":
                get_internal_alpha_backtest_public_status()
        })


@app.post(
    "/api/internal-alpha-backtest/refresh"
)
def internal_alpha_backtest_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        report = (
            alpha_backtest
            .run_internal_alpha_backtest()
        )

        return JSONResponse({
            "ok":
                bool(
                    report.get(
                        "ok",
                        False
                    )
                ),

            "message":
                report.get(
                    "message",
                    "内部 Alpha 回测已刷新"
                ),

            "from_cache":
                False,

            "backtest":
                report,

            "status":
                get_internal_alpha_backtest_public_status()
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "刷新内部 Alpha 回测失败",

            "detail":
                repr(
                    exc
                ),

            "backtest":
                None,

            "status":
                get_internal_alpha_backtest_public_status()
        })



# ============================================================
# Decision Fusion 公开状态
#
# 只读取融合决策快照状态，不执行真实交易。
# ============================================================

def get_decision_fusion_public_status():
    latest_file = getattr(
        decision_fusion_engine,
        "LATEST_FUSION_FILE",
        None
    )

    if latest_file is None:
        latest_file = getattr(
            decision_fusion_engine,
            "LATEST_DECISION_FUSION_FILE",
            None
        )

    if latest_file is None:
        latest_file = getattr(
            decision_fusion_engine,
            "LATEST_FILE",
            None
        )

    file_exists = (
        latest_file is not None
        and
        latest_file.exists()
    )

    latest_generated_at = "--"
    latest_ok = False
    latest_message = "尚未生成融合决策快照"
    candidate_count = 0
    high_confidence_count = 0
    blocked_by_data_count = 0
    suggested_weight_total_pct = 0.0

    if file_exists:
        try:
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            summary = payload.get(
                "summary",
                {}
            )

            latest_generated_at = payload.get(
                "generated_at",
                "--"
            )

            latest_ok = bool(
                payload.get(
                    "ok"
                )
            )

            latest_message = payload.get(
                "message",
                "已有最近一次融合决策快照"
            )

            candidate_count = summary.get(
                "candidate_count",
                0
            )

            high_confidence_count = summary.get(
                "high_confidence_count",
                0
            )

            blocked_by_data_count = summary.get(
                "blocked_by_data_count",
                0
            )

            suggested_weight_total_pct = summary.get(
                "suggested_weight_total_pct",
                0.0
            )

        except Exception as exc:
            latest_message = (
                "最近一次融合决策快照读取失败："
                +
                repr(
                    exc
                )
            )

    return {
        "module_version":
            getattr(
                decision_fusion_engine,
                "MODULE_VERSION",
                "--"
            ),

        "research_mode":
            getattr(
                decision_fusion_engine,
                "RESEARCH_MODE",
                "simulation_only"
            ),

        "latest_file_exists":
            file_exists,

        "latest_file_path":
            str(
                latest_file
            )
            if latest_file is not None
            else "--",

        "latest_ok":
            latest_ok,

        "latest_generated_at":
            latest_generated_at,

        "latest_message":
            latest_message,

        "candidate_count":
            candidate_count,

        "high_confidence_count":
            high_confidence_count,

        "blocked_by_data_count":
            blocked_by_data_count,

        "suggested_weight_total_pct":
            suggested_weight_total_pct
    }


def load_latest_decision_fusion():
    try:
        if hasattr(
            decision_fusion_engine,
            "get_decision_fusion_latest"
        ):
            return (
                decision_fusion_engine
                .get_decision_fusion_latest()
            )

        latest_file = getattr(
            decision_fusion_engine,
            "LATEST_FUSION_FILE",
            None
        )

        if latest_file is None:
            latest_file = getattr(
                decision_fusion_engine,
                "LATEST_DECISION_FUSION_FILE",
                None
            )

        if latest_file is None:
            latest_file = getattr(
                decision_fusion_engine,
                "LATEST_FILE",
                None
            )

        if (
            latest_file is not None
            and
            latest_file.exists()
        ):
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            return {
                "ok":
                    True,

                "module":
                    "decision_fusion_engine",

                "module_version":
                    getattr(
                        decision_fusion_engine,
                        "MODULE_VERSION",
                        "--"
                    ),

                "message":
                    "最近一次融合决策快照读取成功",

                "from_cache":
                    True,

                "decision_fusion":
                    payload,

                "summary":
                    payload.get(
                        "summary",
                        {}
                    ),

                "status":
                    get_decision_fusion_public_status()
            }

        return {
            "ok":
                False,

            "module":
                "decision_fusion_engine",

            "module_version":
                getattr(
                    decision_fusion_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "尚未生成融合决策快照",

            "from_cache":
                False,

            "decision_fusion":
                None,

            "summary":
                {},

            "status":
                get_decision_fusion_public_status()
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "decision_fusion_engine",

            "module_version":
                getattr(
                    decision_fusion_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "读取融合决策快照失败",

            "detail":
                repr(
                    exc
                ),

            "decision_fusion":
                None,

            "summary":
                {},

            "status":
                get_decision_fusion_public_status()
        }


def refresh_decision_fusion_snapshot():
    try:
        if hasattr(
            decision_fusion_engine,
            "build_decision_fusion_snapshot"
        ):
            try:
                return (
                    decision_fusion_engine
                    .build_decision_fusion_snapshot(
                        write_file=
                            True
                    )
                )

            except TypeError:
                return (
                    decision_fusion_engine
                    .build_decision_fusion_snapshot()
                )

        if hasattr(
            decision_fusion_engine,
            "run_decision_fusion"
        ):
            return (
                decision_fusion_engine
                .run_decision_fusion()
            )

        if hasattr(
            decision_fusion_engine,
            "refresh_decision_fusion"
        ):
            return (
                decision_fusion_engine
                .refresh_decision_fusion()
            )

        return {
            "ok":
                False,

            "module":
                "decision_fusion_engine",

            "module_version":
                getattr(
                    decision_fusion_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "decision_fusion_engine 未暴露可调用的刷新函数",

            "available_functions":
                [
                    name
                    for name in dir(
                        decision_fusion_engine
                    )
                    if (
                        "fusion" in name
                        or
                        "decision" in name
                        or
                        "build" in name
                        or
                        "refresh" in name
                        or
                        "run" in name
                    )
                ]
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "module":
                "decision_fusion_engine",

            "module_version":
                getattr(
                    decision_fusion_engine,
                    "MODULE_VERSION",
                    "--"
                ),

            "message":
                "刷新融合决策快照失败",

            "detail":
                repr(
                    exc
                )
        }


# ============================================================
# API：决策中心
#
# 汇总市场状态、主题主线、事件评分、行业轮动和个股评分。
# 生成每日研究模拟决策单。
# 当前仅用于研究模拟，不涉及真实交易。
# ============================================================

def get_decision_engine_public_status():
    latest_file = getattr(
        decision_engine,
        "LATEST_DECISION_FILE",
        None
    )

    file_exists = (
        latest_file is not None
        and
        latest_file.exists()
    )

    latest_generated_at = "--"
    latest_decision_date = "--"
    latest_ok = False
    latest_message = "尚未生成决策单"

    if file_exists:
        try:
            payload = json.loads(
                latest_file.read_text(
                    encoding=
                        "utf-8"
                )
            )

            latest_generated_at = payload.get(
                "generated_at",
                "--"
            )

            latest_decision_date = payload.get(
                "decision_date",
                "--"
            )

            latest_ok = bool(
                payload.get(
                    "ok"
                )
            )

            latest_message = payload.get(
                "message",
                "已有最近一次决策单"
            )

        except Exception as exc:
            latest_message = (
                "最近一次决策单读取失败："
                +
                repr(
                    exc
                )
            )

    return {
        "module_version":
            getattr(
                decision_engine,
                "MODULE_VERSION",
                "--"
            ),

        "research_mode":
            getattr(
                decision_engine,
                "RESEARCH_MODE",
                "simulation_only"
            ),

        "latest_file_exists":
            file_exists,

        "latest_file_path":
            str(
                latest_file
            )
            if latest_file is not None
            else "--",

        "latest_ok":
            latest_ok,

        "latest_generated_at":
            latest_generated_at,

        "latest_decision_date":
            latest_decision_date,

        "latest_message":
            latest_message
    }


def load_latest_daily_decision():
    latest_file = getattr(
        decision_engine,
        "LATEST_DECISION_FILE",
        None
    )

    if latest_file is None:
        return {
            "ok":
                False,

            "message":
                "decision_engine 未暴露 LATEST_DECISION_FILE",

            "decision":
                None
        }

    if not latest_file.exists():
        return {
            "ok":
                False,

            "message":
                "尚未生成每日研究模拟决策单",

            "decision":
                None,

            "status":
                get_decision_engine_public_status()
        }

    try:
        payload = json.loads(
            latest_file.read_text(
                encoding=
                    "utf-8"
            )
        )

        return {
            "ok":
                True,

            "message":
                "最近一次每日研究模拟决策单读取成功",

            "from_cache":
                True,

            "decision":
                payload,

            "status":
                get_decision_engine_public_status()
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "最近一次每日研究模拟决策单读取失败",

            "detail":
                repr(
                    exc
                ),

            "decision":
                None,

            "status":
                get_decision_engine_public_status()
        }


def build_or_load_daily_decision(
    window_days: int = 30,
    limit: int = 100,
    refresh: bool = False
):
    latest = (
        load_latest_daily_decision()
    )

    decision = (
        latest.get(
            "decision"
        )
        or
        {}
    )

    today = (
        datetime
        .datetime
        .now()
        .strftime(
            "%Y-%m-%d"
        )
    )

    if (
        not refresh

        and

        latest.get(
            "ok"
        )

        and

        decision.get(
            "decision_date"
        )
        ==
        today
    ):
        latest[
            "message"
        ] = "今日每日研究模拟决策单已存在，直接读取缓存"

        return latest

    try:
        report = (
            decision_engine
            .build_daily_decision_snapshot(
                window_days=
                    window_days,

                limit=
                    limit
            )
        )

        return {
            "ok":
                bool(
                    report.get(
                        "ok"
                    )
                ),

            "message":
                report.get(
                    "message",
                    "每日研究模拟决策单已生成"
                ),

            "from_cache":
                False,

            "decision":
                report,

            "status":
                get_decision_engine_public_status()
        }

    except Exception as exc:
        return {
            "ok":
                False,

            "message":
                "生成每日研究模拟决策单失败",

            "detail":
                repr(
                    exc
                ),

            "decision":
                None,

            "status":
                get_decision_engine_public_status()
        }


@app.get(
    "/api/decision/latest"
)
def decision_latest():
    return JSONResponse(
        load_latest_daily_decision()
    )


@app.get(
    "/api/decision/daily"
)
def decision_daily(
    window_days: int = 30,
    limit: int = 100,
    refresh: bool = False
):
    clean_window_days = max(
        5,

        min(
            safe_int(
                window_days,
                30
            ),

            365
        )
    )

    clean_limit = max(
        10,

        min(
            safe_int(
                limit,
                100
            ),

            500
        )
    )

    return JSONResponse(
        build_or_load_daily_decision(
            window_days=
                clean_window_days,

            limit=
                clean_limit,

            refresh=
                refresh
        )
    )


@app.post(
    "/api/decision/refresh"
)
def decision_refresh(
    request: Request,
    window_days: int = 30,
    limit: int = 100
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    clean_window_days = max(
        5,

        min(
            safe_int(
                window_days,
                30
            ),

            365
        )
    )

    clean_limit = max(
        10,

        min(
            safe_int(
                limit,
                100
            ),

            500
        )
    )

    result = (
        build_or_load_daily_decision(
            window_days=
                clean_window_days,

            limit=
                clean_limit,

            refresh=
                True
        )
    )

    try:
        overlay_result = (
            refresh_realtime_overlay_once()
        )

    except Exception as exc:
        overlay_result = {
            "ok":
                False,

            "message":
                "决策单刷新后，盘中叠加层同步刷新失败",

            "detail":
                repr(
                    exc
                )
        }

    result[
        "realtime_decision_overlay"
    ] = overlay_result

    return JSONResponse(
        result
    )


@app.get(
    "/api/decision/status"
)
def decision_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_decision_engine_public_status()
    })


@app.get(
    "/api/decision-center/snapshot"
)
def decision_center_snapshot(
    window_days: int = 30,
    limit: int = 100
):
    clean_window_days = max(
        5,

        min(
            safe_int(
                window_days,
                30
            ),

            365
        )
    )

    clean_limit = max(
        10,

        min(
            safe_int(
                limit,
                100
            ),

            500
        )
    )

    legacy_result = (
        build_or_load_daily_decision(
            window_days=
                clean_window_days,

            limit=
                clean_limit,

            refresh=
                True
        )
    )

    if legacy_result.get(
        "decision"
    ):
        return JSONResponse(
            legacy_result.get(
                "decision"
            )
        )

    return JSONResponse(
        legacy_result
    )


# ============================================================
# API：盘中实时决策叠加层
#
# 只用于研究模拟，不执行真实交易。
# ============================================================

@app.get(
    "/api/realtime-decisions/latest"
)
def realtime_decisions_latest():
    return JSONResponse(
        realtime_decision_overlay
        .get_latest_overlay()
    )


@app.get(
    "/api/realtime-decisions/status"
)
def realtime_decisions_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_realtime_overlay_status()
    })


@app.post(
    "/api/realtime-decisions/refresh-now"
)
def realtime_decisions_refresh_now(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        refresh_realtime_overlay_once()
    )


@app.post(
    "/api/realtime-decisions/start"
)
def realtime_decisions_start(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        start_realtime_overlay_engine()
    )


@app.post(
    "/api/realtime-decisions/stop"
)
def realtime_decisions_stop(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        stop_realtime_overlay_engine()
    )


# ============================================================
# API：模拟持仓账本
#
# 只用于研究模拟，不执行真实交易。
#
# 公开只读：
# - status
# - current
# - latest-rebalance
#
# 管理写操作：
# - refresh-now
# - start
# - stop
# - reset
# ============================================================

@app.get(
    "/api/simulated-portfolio/status"
)
def simulated_portfolio_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            simulated_portfolio
            .get_simulated_portfolio_status()
    })


@app.get(
    "/api/simulated-portfolio/current"
)
def simulated_portfolio_current():
    return JSONResponse({
        "ok":
            True,

        "portfolio":
            simulated_portfolio
            .get_current_portfolio()
    })


@app.get(
    "/api/simulated-portfolio/latest-rebalance"
)
def simulated_portfolio_latest_rebalance():
    return JSONResponse({
        "ok":
            True,

        "rebalance":
            simulated_portfolio
            .get_latest_rebalance()
    })


@app.post(
    "/api/simulated-portfolio/refresh-now"
)
def simulated_portfolio_refresh_now(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            simulated_portfolio
            .run_once()
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "模拟持仓账本刷新失败",

            "detail":
                repr(
                    exc
                )
        })


@app.post(
    "/api/simulated-portfolio/start"
)
def simulated_portfolio_start(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            simulated_portfolio
            .start_simulated_portfolio_worker()
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "模拟持仓账本启动失败",

            "detail":
                repr(
                    exc
                )
        })


@app.post(
    "/api/simulated-portfolio/stop"
)
def simulated_portfolio_stop(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        return JSONResponse(
            simulated_portfolio
            .stop_simulated_portfolio_worker()
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "模拟持仓账本暂停失败",

            "detail":
                repr(
                    exc
                )
        })


@app.post(
    "/api/simulated-portfolio/reset"
)
def simulated_portfolio_reset(
    request: Request,
    initial_cash: float = 100000.0
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        worker_status = (
            simulated_portfolio
            .get_simulated_portfolio_status()
        )

        worker_was_running = (
            worker_status.get(
                "running"
            )
            is True
        )

        if worker_was_running:
            simulated_portfolio.stop_simulated_portfolio_worker()

        result = (
            simulated_portfolio
            .reset_simulated_portfolio(
                initial_cash=
                    initial_cash
            )
        )

        if worker_was_running:
            simulated_portfolio.start_simulated_portfolio_worker()

        result[
            "worker_restarted"
        ] = worker_was_running

        return JSONResponse(
            result
        )

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "模拟持仓账本重置失败",

            "detail":
                repr(
                    exc
                )
        })


# ============================================================
# API：Railway 与本地实时连接主备切换
# ============================================================

@app.get(
    "/api/realtime-control/status"
)
def realtime_control_status(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse({
        "ok":
            True,

        "status":
            market_data
            .get_realtime_control_status()
    })


@app.post(
    "/api/realtime-control/acquire"
)
def realtime_control_acquire(
    payload: RealtimeControlRequest
):
    denial = (
        require_realtime_control_token(
            payload.token
        )
    )

    if denial is not None:
        return denial

    result = (
        market_data
        .acquire_cloud_realtime_lease(
            payload.client_id
        )
    )

    return JSONResponse(
        result,

        status_code=
            (
                200

                if result.get(
                    "ok"
                )

                else 409
            )
    )


@app.post(
    "/api/realtime-control/heartbeat"
)
def realtime_control_heartbeat(
    payload: RealtimeControlRequest
):
    denial = (
        require_realtime_control_token(
            payload.token
        )
    )

    if denial is not None:
        return denial

    result = (
        market_data
        .heartbeat_cloud_realtime_lease(
            payload.client_id
        )
    )

    return JSONResponse(
        result,

        status_code=
            (
                200

                if result.get(
                    "ok"
                )

                else 409
            )
    )


@app.post(
    "/api/realtime-control/release"
)
def realtime_control_release(
    payload: RealtimeControlRequest
):
    denial = (
        require_realtime_control_token(
            payload.token
        )
    )

    if denial is not None:
        return denial

    result = (
        market_data
        .release_cloud_realtime_lease(
            payload.client_id
        )
    )

    return JSONResponse(
        result,

        status_code=
            (
                200

                if result.get(
                    "ok"
                )

                else 409
            )
    )


# ============================================================
# API：Brain
# ============================================================

@app.post(
    "/api/brain/login"
)
def brain_login(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        brain.login()
    )


@app.get(
    "/api/brain/status"
)
def brain_status():
    return JSONResponse(
        brain.status()
    )


@app.get(
    "/api/brain/alphas"
)
def brain_alphas():
    try:
        result = (
            brain.get_alphas(
                limit=
                    100
            )
        )

        if not result.get(
            "ok"
        ):
            return JSONResponse(
                result
            )

        classified = (
            classify_alphas(
                result.get(
                    "alphas",
                    []
                )
            )
        )

        return JSONResponse({
            "ok":
                True,

            "message":
                "Alpha 分类完成",

            "alphas":
                classified.get(
                    "classified",
                    []
                ),

            "summary":
                classified.get(
                    "summary",
                    {}
                )
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "Alpha API 后端错误",

            "detail":
                repr(
                    exc
                ),

            "alphas":
                [],

            "summary":
                {}
        })


# ============================================================
# API：流水线
# ============================================================

@app.post(
    "/api/pipeline/start"
)
def start_pipeline(
    request: Request
):
    global pipeline_enabled
    global alpha_factory_enabled
    global candidate_scanner_enabled
    global auto_mutator_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    login_result = (
        brain.login()
    )

    if not login_result.get(
        "ok"
    ):
        return JSONResponse({
            "ok":
                False,

            "message":
                "流水线未启动：Brain 登录失败",

            "detail":
                login_result
        })

    pipeline_enabled = (
        True
    )

    alpha_factory_enabled = (
        True
    )

    candidate_scanner_enabled = (
        True
    )

    auto_mutator_enabled = (
        True
    )

    with stats_lock:
        runtime_stats[
            "pipeline_start_count"
        ] += 1

    trigger_background(
        run_alpha_factory
    )

    trigger_background(
        run_candidate_scanner,

        delay_seconds=
            45
    )

    trigger_background(
        run_auto_mutator,

        delay_seconds=
            90
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "流水线已启动"
    })


@app.post(
    "/api/pipeline/stop"
)
def stop_pipeline(
    request: Request
):
    global pipeline_enabled
    global alpha_factory_enabled
    global candidate_scanner_enabled
    global auto_mutator_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    pipeline_enabled = (
        False
    )

    alpha_factory_enabled = (
        False
    )

    candidate_scanner_enabled = (
        False
    )

    auto_mutator_enabled = (
        False
    )

    with stats_lock:
        runtime_stats[
            "pipeline_stop_count"
        ] += 1

    return JSONResponse({
        "ok":
            True,

        "message":
            "流水线已暂停"
    })


# ============================================================
# API：模拟演示引擎
# ============================================================

@app.post(
    "/api/engine/start"
)
def start_engine(
    request: Request
):
    global engine_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    engine_enabled = (
        True
    )

    portfolio[
        "运行状态"
    ] = "运行中"

    return JSONResponse({
        "ok":
            True,

        "message":
            "模拟引擎已启动"
    })


@app.post(
    "/api/engine/stop"
)
def stop_engine(
    request: Request
):
    global engine_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    engine_enabled = (
        False
    )

    portfolio[
        "运行状态"
    ] = "已暂停"

    return JSONResponse({
        "ok":
            True,

        "message":
            "模拟引擎已暂停"
    })


# ============================================================
# API：Alpha 工厂
# ============================================================

@app.post(
    "/api/alpha-factory/start"
)
def start_alpha_factory(
    request: Request
):
    global alpha_factory_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    alpha_factory_enabled = (
        True
    )

    trigger_background(
        run_alpha_factory
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "Alpha 工厂已启动"
    })


@app.post(
    "/api/alpha-factory/stop"
)
def stop_alpha_factory(
    request: Request
):
    global alpha_factory_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    alpha_factory_enabled = (
        False
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "Alpha 工厂已暂停"
    })


@app.get(
    "/api/alpha-factory/status"
)
def alpha_factory_status():
    return JSONResponse({
        "ok":
            True,

        "enabled":
            alpha_factory_enabled,

        "results":
            alpha_factory_results
    })


@app.post(
    "/api/alpha/generate"
)
def generate_alpha(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    batch = (
        generate_expression_batch()
    )

    for expression in batch:
        dispatcher.enqueue(
            expression=
                expression,

            source=
                "manual",

            meta={
                "module":
                    "手动生成"
            }
        )

    return JSONResponse({
        "ok":
            True,

        "message": (
            f"已将 {len(batch)} 个 Alpha "
            f"送入统一 simulation 队列"
        )
    })


# ============================================================
# API：候选扫描器
# ============================================================

@app.post(
    "/api/candidate-scanner/start"
)
def start_candidate_scanner(
    request: Request
):
    global candidate_scanner_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    candidate_scanner_enabled = (
        True
    )

    trigger_background(
        run_candidate_scanner
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "候选扫描器已启动"
    })


@app.post(
    "/api/candidate-scanner/stop"
)
def stop_candidate_scanner(
    request: Request
):
    global candidate_scanner_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    candidate_scanner_enabled = (
        False
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "候选扫描器已暂停"
    })


@app.get(
    "/api/candidate-scanner/status"
)
def candidate_scanner_status():
    return JSONResponse({
        "ok":
            True,

        "enabled":
            candidate_scanner_enabled,

        "count":
            len(
                submit_candidates
            ),

        "candidates":
            submit_candidates
    })


@app.post(
    "/api/candidate-scanner/scan-now"
)
def candidate_scanner_scan_now(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        scan_submit_candidates()
    )


# ============================================================
# API：自动变异器
# ============================================================

@app.post(
    "/api/auto-mutator/start"
)
def start_auto_mutator(
    request: Request
):
    global auto_mutator_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    auto_mutator_enabled = (
        True
    )

    trigger_background(
        run_auto_mutator
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "自动变异器已启动"
    })


@app.post(
    "/api/auto-mutator/stop"
)
def stop_auto_mutator(
    request: Request
):
    global auto_mutator_enabled

    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    auto_mutator_enabled = (
        False
    )

    return JSONResponse({
        "ok":
            True,

        "message":
            "自动变异器已暂停"
    })


@app.get(
    "/api/auto-mutator/status"
)
def auto_mutator_status():
    return JSONResponse({
        "ok":
            True,

        "enabled":
            auto_mutator_enabled,

        "results":
            auto_mutator_results
    })


@app.post(
    "/api/alpha/mutate"
)
def mutate_alpha(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    try:
        result = (
            generate_mutation_round()
        )

        return JSONResponse({
            "ok":
                True,

            "message": (
                f"已生成 "
                f"{len(result.get('mutations', []))} "
                f"个变异表达式"
            ),

            "count":
                len(
                    result.get(
                        "mutations",
                        []
                    )
                ),

            "mutations":
                result.get(
                    "mutations",
                    []
                )
        })

    except Exception as exc:
        return JSONResponse({
            "ok":
                False,

            "message":
                "手动变异失败",

            "detail":
                repr(
                    exc
                ),

            "mutations":
                []
        })


@app.get(
    "/api/alpha/mutation-status"
)
def mutation_status():
    return JSONResponse({
        "ok":
            True,

        "latest_mutations":
            latest_mutations,

        "results":
            mutation_results
    })


# ============================================================
# 本地启动
#
# Railway 使用：
#
# uvicorn main:app --host 0.0.0.0 --port $PORT
# ============================================================



# ============================================================
# API：融合决策层
#
# 当前阶段：
# - 接收 Alpha、策略模块、相关性和组合约束等研究输入。
# - 用置信度门槛、数据质量门槛和权重上限做稳健融合。
# - latest/status 为只读接口。
# - refresh 会重新生成并写入 data/decision_fusion，因此需要 ADMIN_TOKEN。
# - 只用于研究模拟，不执行真实交易。
# ============================================================

@app.get(
    "/api/decision-fusion/status"
)
def decision_fusion_status():
    return JSONResponse({
        "ok":
            True,

        "status":
            get_decision_fusion_public_status()
    })


@app.get(
    "/api/decision-fusion/latest"
)
def decision_fusion_latest():
    return JSONResponse(
        load_latest_decision_fusion()
    )


@app.post(
    "/api/decision-fusion/refresh"
)
def decision_fusion_refresh(
    request: Request
):
    denial = (
        require_admin_token(
            request
        )
    )

    if denial is not None:
        return denial

    return JSONResponse(
        refresh_decision_fusion_snapshot()
    )



if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=
            "127.0.0.1",
        port=
            8000
    )
