def safe_float(value):
    try:
        if value in [None, "", "--", "NaN", "nan"]:
            return 0.0
        return float(value)
    except Exception:
        return 0.0


def classify_alpha(alpha):
    sharpe = safe_float(alpha.get("sharpe"))
    fitness = safe_float(alpha.get("fitness"))
    turnover = safe_float(alpha.get("turnover"))

    status = str(alpha.get("status", "")).upper()
    expression = alpha.get("expression", "")

    if status in ["SUBMITTED", "PROD", "LIVE", "OS"]:
        category = "已提交 Alpha"
        action = "无需处理"
        score = 100
        reason = "Brain 已提交或已进入生产状态"

    elif sharpe >= 1.25 and fitness >= 1.0 and turnover <= 0.7:
        category = "可提交候选"
        action = "建议检查后提交"
        score = 90
        reason = f"Sharpe={sharpe}, Fitness={fitness}, Turnover={turnover}，指标接近可提交标准"

    elif sharpe >= 1.25 and fitness >= 1.0:
        category = "可用 Alpha"
        action = "观察 turnover 或进一步优化"
        score = 80
        reason = f"Sharpe={sharpe}, Fitness={fitness} 达标，但 Turnover={turnover}"

    elif sharpe >= 0.7 and fitness >= 0.5:
        category = "潜力 Alpha"
        action = "建议变异"
        score = 65
        reason = f"Sharpe={sharpe}, Fitness={fitness} 有潜力"

    elif sharpe >= 0:
        category = "待修改 Alpha"
        action = "弱变异或降低风险"
        score = 45
        reason = f"Sharpe={sharpe} 偏弱"

    else:
        category = "低质量 Alpha"
        action = "丢弃"
        score = 20
        reason = f"Sharpe={sharpe} 为负，优先丢弃"

    return {
        "id": alpha.get("id", "--"),
        "sharpe": sharpe,
        "fitness": fitness,
        "turnover": turnover,
        "status": status,
        "expression": expression,
        "category": category,
        "action": action,
        "score": score,
        "reason": reason
    }


def classify_alphas(alphas):
    classified = []

    groups = {
        "已提交 Alpha": [],
        "可提交候选": [],
        "可用 Alpha": [],
        "潜力 Alpha": [],
        "待修改 Alpha": [],
        "低质量 Alpha": []
    }

    for alpha in alphas:
        item = classify_alpha(alpha)
        classified.append(item)

        if item["category"] not in groups:
            groups[item["category"]] = []

        groups[item["category"]].append(item)

    summary = {}

    for key, value in groups.items():
        summary[key] = len(value)

    total = len(classified)
    submit_ready = len(groups["可提交候选"])
    useful = (
        len(groups["可提交候选"])
        + len(groups["可用 Alpha"])
        + len(groups["潜力 Alpha"])
    )

    return {
        "ok": True,
        "classified": classified,
        "groups": groups,
        "summary": summary,
        "meta": {
            "total": total,
            "submit_ready": submit_ready,
            "useful": useful,
            "useful_rate": round(useful / total * 100, 2) if total else 0
        }
    }
