import random
import time
import datetime


class AlphaGenerator:
    def __init__(self, brain_client):
        self.brain = brain_client
        self.cached_fields = None

    def get_datafields(self):
        if self.cached_fields:
            return self.cached_fields

        urls = [
            "https://api.worldquantbrain.com/data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000&dataset=pv1&limit=50&offset=0",
            "https://api.worldquantbrain.com/data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000&datasetId=pv1&limit=50&offset=0",
            "https://api.worldquantbrain.com/data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000&dataset_id=pv1&limit=50&offset=0",
        ]

        for url in urls:
            try:
                print(">>> 读取 datafields:", url)
                response = self.brain.session.get(url, timeout=30)
                print(">>> datafields 状态码:", response.status_code)

                if response.status_code != 200:
                    continue

                data = response.json()

                if isinstance(data, dict):
                    rows = data.get("results") or data.get("data") or []
                elif isinstance(data, list):
                    rows = data
                else:
                    rows = []

                fields = []

                for item in rows:
                    if isinstance(item, dict) and item.get("id"):
                        fields.append(item["id"])

                if fields:
                    self.cached_fields = list(dict.fromkeys(fields))
                    print(">>> 字段读取成功:", self.cached_fields[:10])
                    return self.cached_fields

            except Exception as e:
                print(">>> 字段读取异常:", repr(e))

        self.cached_fields = [
            "vwap", "volume", "returns", "open",
            "high", "low", "close", "cap", "adv20"
        ]

        print(">>> 使用默认字段:", self.cached_fields)
        return self.cached_fields

    def clean_fields(self, fields):
        bad_fields = {
            "ticker", "isin", "cusip", "sedol",
            "currency", "country", "exchange",
            "sector", "industry", "subindustry",
            "market"
        }

        usable = [f for f in fields if f not in bad_fields]

        if not usable:
            usable = [
                "vwap", "volume", "returns", "open",
                "high", "low", "close", "adv20"
            ]

        return usable

    def generate_expression(self):
        expressions = self.generate_expression_batch(batch_size=1)
        return expressions[0] if expressions else None

    def generate_expression_batch(self, batch_size=3):
        fields = self.clean_fields(self.get_datafields())

        windows = [5, 10, 20, 40, 60]
        expressions = []

        for _ in range(batch_size):
            field = random.choice(fields)
            window = random.choice(windows)

            expression = random.choice([
                f"group_rank({field}/cap, subindustry)",
                f"rank(ts_delta({field}, {window}))",
                f"rank(ts_rank({field}, {window}))",
                f"rank({field}/adv20)",
                f"ts_zscore({field}, {window})",
                f"group_rank(ts_delta({field}, {window}), sector)",
                f"group_rank(rank({field}/adv20), subindustry)"
            ])

            expressions.append(expression)

        expressions = list(dict.fromkeys(expressions))

        print(">>> 本轮生成表达式:")
        for expr in expressions:
            print("   ", expr)

        return expressions

    def build_payload(self, expression):
        return {
            "type": "REGULAR",
            "settings": {
                "instrumentType": "EQUITY",
                "region": "USA",
                "universe": "TOP3000",
                "delay": 1,
                "decay": 0,
                "neutralization": "SUBINDUSTRY",
                "truncation": 0.08,
                "pasteurization": "ON",
                "unitHandling": "VERIFY",
                "nanHandling": "ON",
                "language": "FASTEXPR",
                "visualization": False
            },
            "regular": expression
        }

    def submit_expression(self, expression):
        payload = self.build_payload(expression)

        print(">>> 正在提交 simulation")
        print(">>> expression:", expression)

        try:
            response = self.brain.session.post(
                "https://api.worldquantbrain.com/simulations",
                json=payload,
                timeout=30
            )

            print(">>> simulation 状态码:", response.status_code)
            print(">>> simulation 返回:", response.text[:500])
            print(">>> simulation headers:", dict(response.headers))

            if response.status_code != 201:
                return {
                    "ok": False,
                    "message": f"提交失败，状态码 {response.status_code}",
                    "detail": response.text[:500],
                    "expression": expression,
                    "time": datetime.datetime.now().strftime("%H:%M:%S")
                }

            return {
                "ok": True,
                "message": "已成功提交到 Brain simulation",
                "expression": expression,
                "location": response.headers.get("Location"),
                "time": datetime.datetime.now().strftime("%H:%M:%S")
            }

        except Exception as e:
            return {
                "ok": False,
                "message": "提交异常",
                "detail": repr(e),
                "expression": expression,
                "time": datetime.datetime.now().strftime("%H:%M:%S")
            }

    def batch_submit(self, batch_size=3, sleep_seconds=5):
        expressions = self.generate_expression_batch(batch_size=batch_size)

        results = []

        for expression in expressions:
            result = self.submit_expression(expression)
            results.append(result)
            time.sleep(sleep_seconds)

        return {
            "ok": True,
            "message": f"批量提交完成，本轮提交 {len(results)} 个 Alpha",
            "count": len(results),
            "results": results
        }

    def simulate_alpha_submit_only(self):
        expression = self.generate_expression()
        return self.submit_expression(expression)

    def simulate_alpha(self):
        return self.simulate_alpha_submit_only()
