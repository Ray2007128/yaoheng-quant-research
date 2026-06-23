import datetime
import json
import os
import threading

from pathlib import Path

import requests

from dotenv import load_dotenv


# ============================================================
# 曜衡 AI 投研台
# WorldQuant Brain 兼容客户端
#
# 说明：
# 1. 本文件保留用于兼容旧版脚本。
# 2. 当前网页主流程仍优先使用 main.py 中的 BrainClient。
# 3. 账号密码只允许从 .env 或 Railway Variables 中读取。
# 4. 严禁在任何 Python 文件中填写真实账号或密码。
# 5. 本版本新增 Brain 已有 Alpha 自动读取与本地快照能力。
# ============================================================


MODULE_VERSION = "1.2.0"

RESEARCH_MODE = "simulation_only"


# ============================================================
# 项目目录与 .env
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent

ENV_FILE = (
    BASE_DIR
    / ".env"
)

DATA_DIR = (
    BASE_DIR
    /
    "data"
)

ALPHA_RESEARCH_DIR = (
    DATA_DIR
    /
    "alpha_research"
)

WORLDQUANT_BRAIN_ALPHA_FILE = (
    ALPHA_RESEARCH_DIR
    /
    "worldquant_brain_alphas_latest.json"
)

load_dotenv(
    dotenv_path=
        ENV_FILE
)


# ============================================================
# 通用工具
# ============================================================

def now_text():
    return (
        datetime.datetime.now()
        .strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    )


def safe_text(
    value,
    fallback="--"
):
    text = str(
        value
        or
        ""
    ).strip()

    return (
        text
        if text
        else fallback
    )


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


def as_list(
    value
):
    if isinstance(
        value,
        list
    ):
        return value

    return []


def compact_dict(
    value
):
    if isinstance(
        value,
        dict
    ):
        return value

    return {}


# ============================================================
# Brain Client
# ============================================================

class BrainClient:
    def __init__(self):
        self.username = os.getenv(
            "BRAIN_USERNAME",
            ""
        ).strip()

        self.password = os.getenv(
            "BRAIN_PASSWORD",
            ""
        ).strip()

        self.user_id = os.getenv(
            "BRAIN_USER_ID",
            ""
        ).strip()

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

    # ========================================================
    # 凭证检查
    # ========================================================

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

    # ========================================================
    # 状态
    # ========================================================

    def status(self):
        return {
            "connected":
                self.connected,

            "credentials_ready":
                self.credentials_ready(),

            "message":
                self.last_message,

            "detail":
                self.last_detail,

            "module_version":
                MODULE_VERSION,

            "brain_user_id_ready":
                bool(
                    self.user_id
                )
        }

    # ========================================================
    # 登录
    # ========================================================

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
                        timeout=30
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

    # ========================================================
    # 确保已登录
    # ========================================================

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

    # ========================================================
    # GET 请求：遇到 401 时重新登录一次
    # ========================================================

    def get_with_relogin(
        self,
        url,
        timeout=30
    ):
        with self.session_lock:
            response = (
                self.session.get(
                    url,
                    timeout=timeout
                )
            )

        if response.status_code != 401:
            return response

        self.connected = False

        login_result = (
            self.login()
        )

        if not login_result.get(
            "ok"
        ):
            return response

        with self.session_lock:
            return (
                self.session.get(
                    url,
                    timeout=timeout
                )
            )

    # ========================================================
    # JSON GET
    # ========================================================

    def get_json_with_relogin(
        self,
        url,
        timeout=30
    ):
        response = self.get_with_relogin(
            url,
            timeout=timeout
        )

        if response.status_code != 200:
            return {
                "ok":
                    False,

                "status_code":
                    response.status_code,

                "message":
                    f"Brain GET 失败，状态码 {response.status_code}",

                "detail":
                    response.text[:800],

                "data":
                    None
            }

        try:
            return {
                "ok":
                    True,

                "status_code":
                    response.status_code,

                "message":
                    "Brain GET 成功",

                "data":
                    response.json()
            }

        except Exception as exc:
            return {
                "ok":
                    False,

                "status_code":
                    response.status_code,

                "message":
                    "Brain JSON 解析失败",

                "detail":
                    repr(
                        exc
                    ),

                "data":
                    None
            }

    # ========================================================
    # 读取表达式
    # ========================================================

    def extract_expression(
        self,
        item
    ):
        regular = (
            item.get(
                "regular",
                {}
            )
        )

        if isinstance(
            regular,
            dict
        ):
            return (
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

        if isinstance(
            regular,
            str
        ):
            return regular

        return (
            item.get(
                "expression"
            )
            or
            item.get(
                "alpha_expression"
            )
            or
            item.get(
                "code"
            )
            or
            ""
        )

    # ========================================================
    # 读取 Alpha 指标
    # ========================================================

    def extract_stats(
        self,
        item
    ):
        stats = compact_dict(
            item.get(
                "is",
                {}
            )
        )

        if not stats:
            stats = compact_dict(
                item.get(
                    "stats",
                    {}
                )
            )

        return stats

    # ========================================================
    # 标准化 Brain Alpha
    # ========================================================

    def normalize_brain_alpha_row(
        self,
        item
    ):
        stats = self.extract_stats(
            item
        )

        alpha_id = (
            item.get(
                "id"
            )
            or
            item.get(
                "alpha_id"
            )
            or
            "--"
        )

        status = (
            item.get(
                "status"
            )
            or
            item.get(
                "stage"
            )
            or
            item.get(
                "submissionStatus"
            )
            or
            item.get(
                "submitStatus"
            )
            or
            "--"
        )

        expression = self.extract_expression(
            item
        )

        regular = compact_dict(
            item.get(
                "regular",
                {}
            )
        )

        settings = (
            compact_dict(
                item.get(
                    "settings",
                    {}
                )
            )
            or
            compact_dict(
                item.get(
                    "simulationSettings",
                    {}
                )
            )
        )

        return {
            "alpha_id":
                safe_text(
                    alpha_id
                ),

            "id":
                safe_text(
                    alpha_id
                ),

            "source":
                "worldquant_brain",

            "name":
                safe_text(
                    item.get(
                        "name",
                        f"Brain Alpha {safe_text(alpha_id)}"
                    )
                ),

            "expression":
                safe_text(
                    expression,
                    ""
                ),

            "alpha_expression":
                safe_text(
                    expression,
                    ""
                ),

            "status":
                safe_text(
                    status
                ),

            "stage":
                safe_text(
                    item.get(
                        "stage",
                        status
                    )
                ),

            "category":
                safe_text(
                    item.get(
                        "category",
                        item.get(
                            "type",
                            "worldquant_brain_alpha"
                        )
                    )
                ),

            "sharpe":
                stats.get(
                    "sharpe",
                    item.get(
                        "sharpe",
                        None
                    )
                ),

            "fitness":
                stats.get(
                    "fitness",
                    item.get(
                        "fitness",
                        None
                    )
                ),

            "turnover":
                stats.get(
                    "turnover",
                    item.get(
                        "turnover",
                        None
                    )
                ),

            "returns":
                stats.get(
                    "returns",
                    item.get(
                        "returns",
                        None
                    )
                ),

            "drawdown":
                stats.get(
                    "drawdown",
                    item.get(
                        "drawdown",
                        None
                    )
                ),

            "margin":
                stats.get(
                    "margin",
                    item.get(
                        "margin",
                        None
                    )
                ),

            "universe":
                settings.get(
                    "universe",
                    item.get(
                        "universe",
                        "--"
                    )
                ),

            "region":
                settings.get(
                    "region",
                    item.get(
                        "region",
                        "--"
                    )
                ),

            "delay":
                settings.get(
                    "delay",
                    item.get(
                        "delay",
                        "--"
                    )
                ),

            "decay":
                settings.get(
                    "decay",
                    item.get(
                        "decay",
                        "--"
                    )
                ),

            "neutralization":
                settings.get(
                    "neutralization",
                    item.get(
                        "neutralization",
                        "--"
                    )
                ),

            "truncation":
                settings.get(
                    "truncation",
                    item.get(
                        "truncation",
                        "--"
                    )
                ),

            "pasteurization":
                settings.get(
                    "pasteurization",
                    item.get(
                        "pasteurization",
                        "--"
                    )
                ),

            "submitted":
                bool(
                    item.get(
                        "submitted",
                        False
                    )
                    or
                    str(
                        status
                    ).lower()
                    in [
                        "submitted",
                        "approved",
                        "prod",
                        "production"
                    ]
                ),

            "created_at":
                item.get(
                    "created",
                    item.get(
                        "created_at",
                        item.get(
                            "dateCreated",
                            "--"
                        )
                    )
                ),

            "updated_at":
                item.get(
                    "updated",
                    item.get(
                        "updated_at",
                        item.get(
                            "dateModified",
                            "--"
                        )
                    )
                ),

            "regular":
                regular,

            "raw_status":
                safe_text(
                    status
                )
        }

    # ========================================================
    # 从 Brain 返回 payload 中提取列表
    # ========================================================

    def extract_alpha_list_from_payload(
        self,
        data
    ):
        if isinstance(
            data,
            list
        ):
            return data

        if not isinstance(
            data,
            dict
        ):
            return []

        for key in [
            "results",
            "alphas",
            "data",
            "items"
        ]:
            value = data.get(
                key
            )

            if isinstance(
                value,
                list
            ):
                return value

        return []

    # ========================================================
    # 获取 Alpha 列表
    # ========================================================

    def get_alphas(
        self,
        limit=30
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
                    login_result.get(
                        "message",
                        "Brain 登录失败"
                    ),

                "detail":
                    login_result,

                "alphas":
                    []
            }

        clean_limit = max(
            1,

            min(
                int(
                    limit
                ),

                1000
            )
        )

        endpoints = [
            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0"
            ),

            (
                f"{self.base_url}"
                f"/alphas"
                f"?limit={clean_limit}&offset=0"
            )
        ]

        last_error = "--"

        for endpoint in endpoints:
            try:
                result = self.get_json_with_relogin(
                    endpoint
                )

                if not result.get(
                    "ok"
                ):
                    last_error = (
                        f"接口 {endpoint} 返回："
                        f"{result.get('message')} "
                        f"{result.get('detail', '')}"
                    )

                    continue

                raw_alphas = self.extract_alpha_list_from_payload(
                    result.get(
                        "data"
                    )
                )

                parsed = []

                for item in raw_alphas:
                    if not isinstance(
                        item,
                        dict
                    ):
                        continue

                    parsed.append(
                        self.normalize_brain_alpha_row(
                            item
                        )
                    )

                return {
                    "ok":
                        True,

                    "message":
                        "Alpha 列表读取成功",

                    "alphas":
                        parsed
                }

            except Exception as exc:
                last_error = (
                    repr(
                        exc
                    )
                )

        return {
            "ok":
                False,

            "message":
                "Alpha 列表读取失败",

            "detail":
                last_error,

            "alphas":
                []
        }

    # ========================================================
    # 分页读取用户 Alpha
    # ========================================================

    def fetch_user_alphas(
        self,
        limit=300,
        page_size=100
    ):
        login_result = self.ensure_login()

        if not login_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    login_result.get(
                        "message",
                        "Brain 登录失败"
                    ),

                "detail":
                    login_result,

                "alphas":
                    []
            }

        clean_limit = max(
            1,
            min(
                safe_int(
                    limit,
                    300
                ),
                1000
            )
        )

        clean_page_size = max(
            1,
            min(
                safe_int(
                    page_size,
                    100
                ),
                100
            )
        )

        endpoints = [
            f"{self.base_url}/users/self/alphas",
            f"{self.base_url}/alphas"
        ]

        last_error = "--"

        for endpoint_base in endpoints:
            all_rows = []
            offset = 0

            try:
                while len(
                    all_rows
                ) < clean_limit:
                    remaining = (
                        clean_limit
                        -
                        len(
                            all_rows
                        )
                    )

                    current_limit = min(
                        clean_page_size,
                        remaining
                    )

                    endpoint = (
                        f"{endpoint_base}"
                        f"?limit={current_limit}"
                        f"&offset={offset}"
                    )

                    result = self.get_json_with_relogin(
                        endpoint
                    )

                    if not result.get(
                        "ok"
                    ):
                        last_error = (
                            f"接口 {endpoint} 返回："
                            f"{result.get('message')} "
                            f"{result.get('detail', '')}"
                        )

                        break

                    raw_alphas = self.extract_alpha_list_from_payload(
                        result.get(
                            "data"
                        )
                    )

                    if not raw_alphas:
                        break

                    for item in raw_alphas:
                        if isinstance(
                            item,
                            dict
                        ):
                            all_rows.append(
                                self.normalize_brain_alpha_row(
                                    item
                                )
                            )

                    if len(
                        raw_alphas
                    ) < current_limit:
                        break

                    offset += current_limit

                if all_rows:
                    return {
                        "ok":
                            True,

                        "message":
                            (
                                f"Brain 用户 Alpha 分页读取成功，"
                                f"共 {len(all_rows)} 条"
                            ),

                        "alphas":
                            all_rows[
                                :
                                clean_limit
                            ]
                    }

            except Exception as exc:
                last_error = repr(
                    exc
                )

        return {
            "ok":
                False,

            "message":
                "Brain 用户 Alpha 分页读取失败",

            "detail":
                last_error,

            "alphas":
                []
        }

    # ========================================================
    # 读取 Alpha 详情
    # ========================================================

    def fetch_alpha_detail(
        self,
        alpha_id
    ):
        clean_alpha_id = safe_text(
            alpha_id,
            ""
        )

        if not clean_alpha_id:
            return {
                "ok":
                    False,

                "message":
                    "alpha_id 为空",

                "detail":
                    "",

                "alpha":
                    None
            }

        login_result = self.ensure_login()

        if not login_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    login_result.get(
                        "message",
                        "Brain 登录失败"
                    ),

                "detail":
                    login_result,

                "alpha":
                    None
            }

        endpoint = (
            f"{self.base_url}"
            f"/alphas/{clean_alpha_id}"
        )

        result = self.get_json_with_relogin(
            endpoint
        )

        if not result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    "Brain Alpha 详情读取失败",

                "detail":
                    result,

                "alpha":
                    None
            }

        data = result.get(
            "data"
        )

        if not isinstance(
            data,
            dict
        ):
            return {
                "ok":
                    False,

                "message":
                    "Brain Alpha 详情格式异常",

                "detail":
                    data,

                "alpha":
                    None
            }

        return {
            "ok":
                True,

            "message":
                "Brain Alpha 详情读取成功",

            "alpha":
                self.normalize_brain_alpha_row(
                    data
                ),

            "raw":
                data
        }

    # ========================================================
    # 已提交 Alpha 过滤
    # ========================================================

    def filter_submitted_alphas(
        self,
        alphas
    ):
        """
        只保留真正 submitted / approved / production 的 Alpha。

        注意：
        - "UNSUBMITTED" 里面包含 "submitted" 字符串，
          不能用简单的 substring 判断。
        - 必须先排除 unsubmitted / draft / failed 等状态。
        """
        submitted_exact_statuses = {
            "submitted",
            "approved",
            "active",
            "prod",
            "production",
            "passed",
            "pass"
        }

        rejected_statuses = {
            "unsubmitted",
            "not_submitted",
            "not submitted",
            "draft",
            "failed",
            "fail",
            "error",
            "rejected"
        }

        output = []

        for item in as_list(
            alphas
        ):
            status_candidates = [
                item.get(
                    "status",
                    ""
                ),
                item.get(
                    "stage",
                    ""
                ),
                item.get(
                    "submissionStatus",
                    ""
                ),
                item.get(
                    "submitStatus",
                    ""
                ),
                item.get(
                    "raw_status",
                    ""
                )
            ]

            normalized_statuses = [
                str(
                    value
                    or
                    ""
                )
                .strip()
                .lower()
                .replace(
                    "-",
                    "_"
                )
                for value in status_candidates
                if str(
                    value
                    or
                    ""
                ).strip()
            ]

            if any(
                status in rejected_statuses
                for status in normalized_statuses
            ):
                continue

            if item.get(
                "submitted"
            ) is True:
                output.append(
                    item
                )

                continue

            if any(
                status in submitted_exact_statuses
                for status in normalized_statuses
            ):
                output.append(
                    item
                )

                continue

            if any(
                status.startswith(
                    "submitted"
                )
                for status in normalized_statuses
            ):
                output.append(
                    item
                )

        return output

    def fetch_submitted_alphas(
        self,
        limit=300
    ):
        """
        优先读取 Brain submitted Alpha 专用接口。

        说明：
        - /users/self/alphas 当前经诊断主要返回 UNSUBMITTED。
        - Brain 网页 submitted 页面是：
          https://platform.worldquantbrain.com/alphas/submitted
        - API 地址不一定与前端页面完全一致，因此这里按多个候选 endpoint 探测。
        - 若专用 endpoint 失败，再回退到普通 Alpha 列表过滤。
        """
        login_result = self.ensure_login()

        if not login_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    login_result.get(
                        "message",
                        "Brain 登录失败"
                    ),

                "detail":
                    login_result,

                "alphas":
                    []
            }

        clean_limit = max(
            1,
            min(
                safe_int(
                    limit,
                    300
                ),
                1000
            )
        )

        submitted_endpoints = []

        if self.user_id:
            submitted_endpoints.extend([
                (
                    f"{self.base_url}"
                    f"/users/{self.user_id}/alphas"
                    f"?limit={clean_limit}&offset=0&status=ACTIVE"
                ),

                (
                    f"{self.base_url}"
                    f"/users/{self.user_id}/alphas"
                    f"?limit={clean_limit}&offset=0&status=SUBMITTED"
                ),

                (
                    f"{self.base_url}"
                    f"/users/{self.user_id}/alphas"
                    f"?limit={clean_limit}&offset=0&submissionStatus=SUBMITTED"
                ),

                (
                    f"{self.base_url}"
                    f"/users/{self.user_id}/alphas"
                    f"?limit={clean_limit}&offset=0&stage=ACTIVE"
                ),

                (
                    f"{self.base_url}"
                    f"/users/{self.user_id}/alphas"
                    f"?limit={clean_limit}&offset=0&type=REGULAR&status=ACTIVE"
                )
            ])

        submitted_endpoints.extend([
            (
                f"{self.base_url}"
                f"/users/self/alphas/submitted"
                f"?limit={clean_limit}&offset=0"
            ),

            (
                f"{self.base_url}"
                f"/alphas/submitted"
                f"?limit={clean_limit}&offset=0"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&status=SUBMITTED"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&status=submitted"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&stage=SUBMITTED"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&stage=submitted"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&submissionStatus=SUBMITTED"
            ),

            (
                f"{self.base_url}"
                f"/users/self/alphas"
                f"?limit={clean_limit}&offset=0&submissionStatus=submitted"
            )
        ])

        endpoint_errors = []

        for endpoint in submitted_endpoints:
            try:
                result = self.get_json_with_relogin(
                    endpoint
                )

                if not result.get(
                    "ok"
                ):
                    endpoint_errors.append({
                        "endpoint":
                            endpoint,

                        "message":
                            result.get(
                                "message",
                                "--"
                            ),

                        "detail":
                            result.get(
                                "detail",
                                ""
                            )
                    })

                    continue

                raw_alphas = self.extract_alpha_list_from_payload(
                    result.get(
                        "data"
                    )
                )

                parsed = []

                for item in raw_alphas:
                    if not isinstance(
                        item,
                        dict
                    ):
                        continue

                    normalized = self.normalize_brain_alpha_row(
                        item
                    )

                    normalized[
                        "submitted_endpoint"
                    ] = endpoint

                    parsed.append(
                        normalized
                    )

                if parsed:
                    bad_rows = [
                        item
                        for item in parsed
                        if str(
                            item.get(
                                "status",
                                ""
                            )
                        ).strip().upper() == "UNSUBMITTED"
                    ]

                    if len(
                        bad_rows
                    ) == len(
                        parsed
                    ):
                        endpoint_errors.append({
                            "endpoint":
                                endpoint,

                            "message":
                                "该 endpoint 返回的全部是 UNSUBMITTED，已拒绝作为 submitted Alpha 使用。",

                            "detail":
                                f"parsed_count={len(parsed)}"
                        })

                        continue

                    clean_parsed = [
                        item
                        for item in parsed
                        if str(
                            item.get(
                                "status",
                                ""
                            )
                        ).strip().upper() != "UNSUBMITTED"
                    ]

                    return {
                        "ok":
                            True,

                        "message":
                            (
                                f"Brain submitted Alpha 专用接口读取成功，"
                                f"共 {len(clean_parsed)} 条"
                            ),

                        "alphas":
                            clean_parsed[
                                :
                                clean_limit
                            ],

                        "all_alpha_count":
                            len(
                                clean_parsed
                            ),

                        "endpoint":
                            endpoint,

                        "endpoint_errors":
                            endpoint_errors
                    }

            except Exception as exc:
                endpoint_errors.append({
                    "endpoint":
                        endpoint,

                    "message":
                        "submitted endpoint 异常",

                    "detail":
                        repr(
                            exc
                        )
                })

        fallback_result = self.fetch_user_alphas(
            limit=clean_limit
        )

        if not fallback_result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "message":
                    "Brain submitted Alpha 读取失败，普通 Alpha 回退也失败",

                "detail": {
                    "submitted_endpoint_errors":
                        endpoint_errors,

                    "fallback":
                        fallback_result
                },

                "alphas":
                    []
            }

        submitted = self.filter_submitted_alphas(
            fallback_result.get(
                "alphas",
                []
            )
        )

        return {
            "ok":
                True,

            "message":
                (
                    f"Brain submitted 专用接口未读到数据，"
                    f"已回退普通列表过滤，共 {len(submitted)} 条"
                ),

            "alphas":
                submitted,

            "all_alpha_count":
                len(
                    fallback_result.get(
                        "alphas",
                        []
                    )
                ),

            "endpoint":
                "fallback:/users/self/alphas",

            "endpoint_errors":
                endpoint_errors
        }

    # ========================================================
    # 补齐 submitted Alpha 详情
    # ========================================================

    def merge_alpha_detail_row(
        self,
        base_row,
        detail_row
    ):
        """
        合并 Alpha 列表行和详情行。

        原则：
        - 列表中的 alpha_id / status / metrics 不轻易覆盖；
        - 详情中的 expression / settings / regular 优先补充；
        - 不把详情读取失败当成整个流程失败。
        """
        merged = dict(
            base_row
            or
            {}
        )

        detail_row = dict(
            detail_row
            or
            {}
        )

        for key in [
            "expression",
            "alpha_expression",
            "regular",
            "universe",
            "region",
            "delay",
            "decay",
            "neutralization",
            "truncation",
            "pasteurization",
            "created_at",
            "updated_at"
        ]:
            value = detail_row.get(
                key
            )

            if value not in [
                None,
                "",
                "--"
            ]:
                merged[
                    key
                ] = value

        for key in [
            "sharpe",
            "fitness",
            "turnover",
            "returns",
            "drawdown",
            "margin"
        ]:
            base_value = merged.get(
                key
            )

            detail_value = detail_row.get(
                key
            )

            if base_value in [
                None,
                "",
                "--"
            ] and detail_value not in [
                None,
                "",
                "--"
            ]:
                merged[
                    key
                ] = detail_value

        merged[
            "detail_enriched"
        ] = True

        return merged

    def enrich_alpha_details(
        self,
        alphas,
        max_details=50
    ):
        """
        对 submitted Alpha 逐个读取详情。

        说明：
        - submitted Alpha 数量通常很少，适合逐个补详情；
        - 如果某个 alpha detail 失败，不影响其他 Alpha；
        - 详情主要用于补 expression，便于后续研究命名和迁移判断。
        """
        rows = as_list(
            alphas
        )

        clean_limit = max(
            0,
            min(
                safe_int(
                    max_details,
                    50
                ),
                100
            )
        )

        output = []

        detail_errors = []

        for index, item in enumerate(
            rows
        ):
            if index >= clean_limit:
                output.append(
                    item
                )

                continue

            alpha_id = (
                item.get(
                    "alpha_id"
                )
                or
                item.get(
                    "id"
                )
                or
                ""
            )

            if not alpha_id:
                output.append(
                    item
                )

                detail_errors.append({
                    "alpha_id":
                        "--",

                    "message":
                        "alpha_id 为空，无法读取详情。"
                })

                continue

            result = self.fetch_alpha_detail(
                alpha_id
            )

            if not result.get(
                "ok"
            ):
                unchanged = dict(
                    item
                )

                unchanged[
                    "detail_enriched"
                ] = False

                output.append(
                    unchanged
                )

                detail_errors.append({
                    "alpha_id":
                        alpha_id,

                    "message":
                        result.get(
                            "message",
                            "详情读取失败"
                        ),

                    "detail":
                        result.get(
                            "detail",
                            ""
                        )
                })

                continue

            detail_alpha = result.get(
                "alpha",
                {}
            )

            merged = self.merge_alpha_detail_row(
                item,
                detail_alpha
            )

            output.append(
                merged
            )

        return {
            "rows":
                output,

            "detail_errors":
                detail_errors,

            "detail_enriched_count":
                sum(
                    1
                    for item in output
                    if item.get(
                        "detail_enriched"
                    )
                )
        }


    # ========================================================
    # 保存 Brain Alpha 快照
    # ========================================================

    def save_brain_alpha_snapshot(
        self,
        alphas,
        detail=None
    ):
        ALPHA_RESEARCH_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        rows = as_list(
            alphas
        )

        status_counts = {}

        for item in rows:
            status = safe_text(
                item.get(
                    "status",
                    "--"
                )
            )

            status_counts[
                status
            ] = status_counts.get(
                status,
                0
            ) + 1

        report = {
            "ok":
                True,

            "module":
                "worldquantbrain",

            "module_version":
                MODULE_VERSION,

            "research_mode":
                RESEARCH_MODE,

            "source":
                "worldquant_brain",

            "message":
                "WorldQuant Brain Alpha 快照已保存",

            "generated_at":
                now_text(),

            "summary": {
                "alpha_count":
                    len(
                        rows
                    ),

                "submitted_count":
                    len(
                        self.filter_submitted_alphas(
                            rows
                        )
                    ),

                "status_counts":
                    status_counts
            },

            "rows":
                rows,

            "alphas":
                rows,

            "detail":
                detail or {}
        }

        WORLDQUANT_BRAIN_ALPHA_FILE.write_text(
            json.dumps(
                report,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

        return report

    # ========================================================
    # 构建 Brain Alpha 快照
    # ========================================================

    def build_worldquant_brain_alpha_snapshot(
        self,
        limit=300,
        submitted_only=True,
        persist=True,
        enrich_details=True
    ):
        if submitted_only:
            result = self.fetch_submitted_alphas(
                limit=limit
            )
        else:
            result = self.fetch_user_alphas(
                limit=limit
            )

        if not result.get(
            "ok"
        ):
            return {
                "ok":
                    False,

                "module":
                    "worldquantbrain",

                "module_version":
                    MODULE_VERSION,

                "research_mode":
                    RESEARCH_MODE,

                "source":
                    "worldquant_brain",

                "message":
                    result.get(
                        "message",
                        "Brain Alpha 快照生成失败"
                    ),

                "detail":
                    result,

                "rows":
                    [],

                "alphas":
                    []
            }

        rows = result.get(
            "alphas",
            []
        )

        detail_enrichment = {
            "detail_enriched_count":
                0,

            "detail_errors":
                []
        }

        if enrich_details and rows:
            detail_enrichment = self.enrich_alpha_details(
                rows,
                max_details=50
            )

            rows = detail_enrichment.get(
                "rows",
                rows
            )

        if persist:
            return self.save_brain_alpha_snapshot(
                rows,
                detail={
                    "submitted_only":
                        submitted_only,

                    "enrich_details":
                        enrich_details,

                    "detail_enriched_count":
                        detail_enrichment.get(
                            "detail_enriched_count",
                            0
                        ),

                    "detail_errors":
                        detail_enrichment.get(
                            "detail_errors",
                            []
                        ),

                    "source_result_message":
                        result.get(
                            "message",
                            "--"
                        ),

                    "endpoint":
                        result.get(
                            "endpoint",
                            "--"
                        ),

                    "endpoint_errors":
                        result.get(
                            "endpoint_errors",
                            []
                        ),

                    "all_alpha_count":
                        result.get(
                            "all_alpha_count",
                            len(
                                rows
                            )
                        )
                }
            )

        return {
            "ok":
                True,

            "module":
                "worldquantbrain",

            "module_version":
                MODULE_VERSION,

            "research_mode":
                RESEARCH_MODE,

            "source":
                "worldquant_brain",

            "message":
                "WorldQuant Brain Alpha 快照已生成",

            "generated_at":
                now_text(),

            "detail": {
                "submitted_only":
                    submitted_only,

                "enrich_details":
                    enrich_details,

                "detail_enriched_count":
                    detail_enrichment.get(
                        "detail_enriched_count",
                        0
                    ),

                "detail_errors":
                    detail_enrichment.get(
                        "detail_errors",
                        []
                    )
            },

            "rows":
                rows,

            "alphas":
                rows
        }


# ============================================================
# 模块级兼容函数
# ============================================================

def get_alphas(
    limit=30
):
    client = BrainClient()

    return client.get_alphas(
        limit=limit
    )


def fetch_user_alphas(
    limit=300
):
    client = BrainClient()

    return client.fetch_user_alphas(
        limit=limit
    )


def fetch_submitted_alphas(
    limit=300
):
    client = BrainClient()

    return client.fetch_submitted_alphas(
        limit=limit
    )


def fetch_alpha_detail(
    alpha_id
):
    client = BrainClient()

    return client.fetch_alpha_detail(
        alpha_id=alpha_id
    )


def build_worldquant_brain_alpha_snapshot(
    limit=300,
    submitted_only=True,
    persist=True,
    enrich_details=True
):
    client = BrainClient()

    return client.build_worldquant_brain_alpha_snapshot(
        limit=limit,
        submitted_only=submitted_only,
        persist=persist,
        enrich_details=enrich_details
    )


if __name__ == "__main__":
    snapshot = build_worldquant_brain_alpha_snapshot(
        limit=300,
        submitted_only=True,
        persist=True,
        enrich_details=True
    )

    print(
        snapshot.get(
            "message",
            "--"
        )
    )

    print()

    summary = snapshot.get(
        "summary",
        {}
    )

    print(
        "module_version:",
        snapshot.get(
            "module_version",
            "--"
        )
    )

    print(
        "ok:",
        snapshot.get(
            "ok",
            False
        )
    )

    print(
        "alpha_count:",
        summary.get(
            "alpha_count",
            len(
                snapshot.get(
                    "rows",
                    []
                )
            )
        )
    )

    print(
        "submitted_count:",
        summary.get(
            "submitted_count",
            "--"
        )
    )

    print()

    for item in snapshot.get(
        "rows",
        []
    )[
        :
        20
    ]:
        expression_preview = str(
            item.get(
                "expression",
                ""
            )
            or
            ""
        )[:80]

        print(
            f"{item.get('alpha_id', '--'):<24} | "
            f"Sharpe={item.get('sharpe', '--')!s:<8} | "
            f"Fitness={item.get('fitness', '--')!s:<8} | "
            f"Turnover={item.get('turnover', '--')!s:<8} | "
            f"Status={item.get('status', '--')} | "
            f"Expr={expression_preview}"
        )

    print()

    print(
        "快照路径："
    )

    print(
        WORLDQUANT_BRAIN_ALPHA_FILE
    )