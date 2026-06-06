import requests
class BrainClient:
    def __init__(self):
        # =========================
        # 在这里填写你的 Brain 账号
        # =========================
        self.username = "zcahrw9@ucl.ac.uk"
        self.password = "Ray@20071223"
        # =========================
        self.base_url = "https://api.worldquantbrain.com"
        self.session = requests.Session()
        self.connected = False
        self.last_message = "尚未连接"
    # =========================
    # 状态
    # =========================
    def status(self):
        return {
            "connected": self.connected,
            "message": self.last_message
        }
    # =========================
    # 登录
    # =========================
    def login(self):
        try:
            self.session.auth = (
                self.username,
                self.password
            )
            response = self.session.post(
                f"{self.base_url}/authentication",
                timeout=20
            )
            if response.status_code in [200, 201]:
                self.connected = True
                self.last_message = "Brain 登录成功"
                return {
                    "ok": True,
                    "connected": True,
                    "message": self.last_message
                }
            self.connected = False
            self.last_message = (
                f"Brain 登录失败 "
                f"状态码: {response.status_code}"
            )
            return {
                "ok": False,
                "connected": False,
                "message": self.last_message,
                "detail": response.text[:500]
            }
        except Exception as e:
            self.connected = False
            self.last_message = f"连接异常: {str(e)}"
            return {
                "ok": False,
                "connected": False,
                "message": self.last_message
            }
    # =========================
    # 获取 Alpha 列表
    # =========================
    def get_alphas(self, limit=30):
        if not self.connected:
            login_result = self.login()
            if not login_result.get("ok"):
                return {
                    "ok": False,
                    "message": login_result.get("message"),
                    "alphas": []
                }
        endpoints = [
            f"{self.base_url}/users/self/alphas?limit={limit}&offset=0",
            f"{self.base_url}/alphas?limit={limit}&offset=0"
        ]
        last_error = None
        for endpoint in endpoints:
            try:
                response = self.session.get(
                    endpoint,
                    timeout=30
                )
                if response.status_code != 200:
                    last_error = (
                        f"状态码 {response.status_code}"
                    )
                    continue
                data = response.json()
                raw_alphas = (
                    data.get("results")
                    or data.get("alphas")
                    or data.get("data")
                    or []
                )
                parsed = []
                for item in raw_alphas:
                    stats = item.get("is", {})
                    parsed.append({
                        "id":
                            item.get("id", "--"),
                        "sharpe":
                            stats.get(
                                "sharpe",
                                item.get("sharpe", "--")
                            ),
                        "fitness":
                            stats.get(
                                "fitness",
                                item.get("fitness", "--")
                            ),
                        "turnover":
                            stats.get(
                                "turnover",
                                item.get("turnover", "--")
                            ),
                        "status":
                            item.get(
                                "status",
                                item.get("stage", "--")
                            )
                    })
                return {
                    "ok": True,
                    "message": "Alpha 列表读取成功",
                    "alphas": parsed
                }
            except Exception as e:
                last_error = str(e)
        return {
            "ok": False,
            "message":
                f"Alpha 列表读取失败: {last_error}",
            "alphas": []
        }