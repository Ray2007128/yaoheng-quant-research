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
# ============================================================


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

load_dotenv(
    dotenv_path=
        ENV_FILE
)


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
                self.last_detail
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
        url
    ):
        with self.session_lock:
            response = (
                self.session.get(
                    url,
                    timeout=30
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
                    timeout=30
                )
            )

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

        return ""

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
                response = (
                    self.get_with_relogin(
                        endpoint
                    )
                )

                if response.status_code != 200:
                    last_error = (
                        f"接口 {endpoint} 返回 "
                        f"状态码 {response.status_code}："
                        f"{response.text[:500]}"
                    )

                    continue

                data = (
                    response.json()
                )

                if isinstance(
                    data,
                    dict
                ):
                    raw_alphas = (
                        data.get(
                            "results"
                        )

                        or

                        data.get(
                            "alphas"
                        )

                        or

                        data.get(
                            "data"
                        )

                        or

                        []
                    )

                elif isinstance(
                    data,
                    list
                ):
                    raw_alphas = (
                        data
                    )

                else:
                    raw_alphas = []

                parsed = []

                for item in raw_alphas:
                    if not isinstance(
                        item,
                        dict
                    ):
                        continue

                    stats = (
                        item.get(
                            "is",
                            {}
                        )
                    )

                    parsed.append({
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
                            self.extract_expression(
                                item
                            )
                    })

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
