import re
import random
import hashlib


class AlphaMutator:

    def __init__(self):
        self.windows = [5, 10, 20, 40, 60]
        self.groups = ["sector", "industry", "subindustry"]

        self.ignore_tokens = {
            "rank", "ts_rank", "ts_delta", "ts_zscore",
            "group_rank", "zscore", "signed_power",
            "sector", "industry", "subindustry",
            "cap", "adv20",
            "if", "else", "true", "false",
            "and", "or", "not"
        }

    def expression_hash(self, expression):
        return hashlib.md5(expression.encode("utf-8")).hexdigest()[:12]

    def extract_fields(self, expression):
        tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression)

        fields = []

        for token in tokens:
            if token not in self.ignore_tokens and token not in fields:
                fields.append(token)

        if not fields:
            fields = ["close", "open", "volume", "vwap", "returns"]

        return fields

    def mutate_expression(self, expression):
        fields = self.extract_fields(expression)

        field = random.choice(fields)
        window = random.choice(self.windows)
        group = random.choice(self.groups)

        mutations = [
            f"rank(ts_delta({field}, {window}))",
            f"rank(ts_rank({field}, {window}))",
            f"ts_zscore({field}, {window})",
            f"group_rank(ts_delta({field}, {window}), {group})",
            f"group_rank(rank({field}/adv20), {group})",
            f"group_rank({field}/cap, {group})",
            f"rank(signed_power(ts_delta({field}, {window}), 1.5))",
            f"group_rank(ts_rank({field}, {window}), {group})",
            f"rank(ts_delta({field}/adv20, {window}))",
            f"group_rank(ts_zscore({field}, {window}), {group})"
        ]

        return random.choice(mutations)

    def detect_type(self, expression):
        expr = expression.lower()

        if "group_rank" in expr and "adv20" in expr:
            return "横截面量价类"

        if "group_rank" in expr and "cap" in expr:
            return "横截面规模调整类"

        if "group_rank" in expr:
            return "横截面中性化类"

        if "ts_delta" in expr:
            return "动量/反转类"

        if "ts_rank" in expr:
            return "时间序列排名类"

        if "ts_zscore" in expr or "zscore" in expr:
            return "标准化均值回归类"

        if "signed_power" in expr:
            return "非线性增强类"

        return "普通表达式类"

    def estimate_risk(self, expression):
        expr = expression.lower()
        risk_score = 0

        if "signed_power" in expr:
            risk_score += 30

        if "ts_delta" in expr:
            risk_score += 15

        if "group_rank" in expr:
            risk_score -= 10

        if "subindustry" in expr:
            risk_score -= 10

        if "industry" in expr:
            risk_score -= 6

        if "sector" in expr:
            risk_score -= 4

        if "cap" in expr or "adv20" in expr:
            risk_score -= 5

        fields = self.extract_fields(expression)

        risky_fields = {"high", "low", "open"}
        stable_fields = {"close", "volume", "vwap", "returns", "adv20"}

        for field in fields:
            if field in risky_fields:
                risk_score += 10
            if field in stable_fields:
                risk_score -= 5

        if risk_score <= 0:
            return "低"

        if risk_score <= 25:
            return "中"

        return "高"

    def score_expression(self, expression):
        expr = expression.lower()
        score = 50

        if "group_rank" in expr:
            score += 12

        if "subindustry" in expr:
            score += 10

        elif "industry" in expr:
            score += 6

        elif "sector" in expr:
            score += 4

        if "adv20" in expr:
            score += 8

        if "cap" in expr:
            score += 6

        if "ts_rank" in expr:
            score += 6

        if "ts_zscore" in expr:
            score += 5

        if "ts_delta" in expr:
            score += 3

        if "signed_power" in expr:
            score -= 12

        fields = self.extract_fields(expression)

        for field in fields:
            if field in {"close", "volume", "vwap", "returns", "adv20"}:
                score += 4
            elif field in {"open", "high", "low"}:
                score -= 2

        risk = self.estimate_risk(expression)

        if risk == "低":
            score += 8
        elif risk == "高":
            score -= 15

        return max(0, min(100, score))

    def recommendation(self, expression):
        score = self.score_expression(expression)
        risk = self.estimate_risk(expression)

        if score >= 70 and risk in ["低", "中"]:
            return "建议模拟"

        if score >= 55:
            return "观察"

        return "暂不提交"

    def analyze_expression(self, expression):
        return {
            "hash": self.expression_hash(expression),
            "expression": expression,
            "type": self.detect_type(expression),
            "risk": self.estimate_risk(expression),
            "score": self.score_expression(expression),
            "recommendation": self.recommendation(expression)
        }

    def generate_mutation_batch(self, expression, max_count=10):
        expressions = []
        seen = set()

        for _ in range(max_count * 5):
            mutated = self.mutate_expression(expression)
            h = self.expression_hash(mutated)

            if h not in seen:
                seen.add(h)
                expressions.append(mutated)

            if len(expressions) >= max_count:
                break

        analyzed = [self.analyze_expression(expr) for expr in expressions]

        analyzed.sort(
            key=lambda x: x.get("score", 0),
            reverse=True
        )

        return {
            "ok": True,
            "origin": expression,
            "origin_hash": self.expression_hash(expression),
            "count": len(analyzed),
            "mutations": analyzed
        }

    def get_submit_recommendations(self, mutations, limit=2):
        recommended = []

        for item in mutations:
            if not isinstance(item, dict):
                item = self.analyze_expression(str(item))

            if item.get("recommendation") in ["建议模拟", "可提交"]:
                recommended.append(item)

        recommended.sort(
            key=lambda x: x.get("score", 0),
            reverse=True
        )

        return recommended[:limit]


if __name__ == "__main__":
    mutator = AlphaMutator()

    result = mutator.generate_mutation_batch(
        "rank(ts_delta(close, 5))",
        max_count=10
    )

    print(result)
