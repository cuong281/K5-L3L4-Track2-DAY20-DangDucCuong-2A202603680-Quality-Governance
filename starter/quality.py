from lib.types import BatchAction, RuleResult, RuleSpec

_SEVERITY_ORDER: dict[str, int] = {"PASS": 0, "WARN": 1, "QUARANTINE": 2, "HOLD": 3}


def summarize_rule(rule: RuleSpec, eligible_count: int, bad_ids: list[str]) -> RuleResult:
    """Nhận đặc tả rule, số đơn vị đủ điều kiện và danh sách ID lỗi có thể lặp.
    Trả RuleResult có ID chuẩn hóa, tỷ lệ đạt, outcome, severity và action.
    Mẫu số 0 cho NO_DATA và tỷ lệ None. Báo lỗi nếu số ID lỗi phân biệt vượt mẫu số.
    Q01 có 2/3 đơn vị lỗi, tỷ lệ đạt là 1/3. Q06 có 1/20 đơn vị lỗi vẫn đạt 0,95.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """
    ids = sorted(set(bad_ids))
    if eligible_count < 0:
        raise ValueError(f"{rule.rule_id}: mẫu số âm")
    if len(ids) > eligible_count:
        raise ValueError(f"{rule.rule_id}: {len(ids)} ID lỗi vượt mẫu số {eligible_count}")

    if eligible_count == 0:
        action: BatchAction = "WARN" if rule.severity == "WARN" else "HOLD"
        return RuleResult(rule.rule_id, 0, ids, None, "NO_DATA", rule.severity, action)

    good = eligible_count - len(ids)
    pass_rate = good / eligible_count
    # Nhân chéo để so đúng biên, tránh sai số dấu phẩy động.
    passed = good * 100 >= rule.threshold * eligible_count
    outcome = "PASS" if passed else "FAIL"
    action = "PASS" if passed else rule.action
    return RuleResult(rule.rule_id, eligible_count, ids, pass_rate, outcome, rule.severity, action)


def decide_action(results: list[RuleResult]) -> BatchAction:
    """Nhận danh sách RuleResult của cùng lô.
    Trả BatchAction nghiêm trọng nhất theo thứ tự của rule.
    Danh sách rỗng trả PASS.
    Một kết quả WARN và một kết quả QUARANTINE cho action QUARANTINE.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch2 s9–s19 và Ch3 s20–s31.
    """
    action: BatchAction = "PASS"
    for result in results:
        if _SEVERITY_ORDER[result.action] > _SEVERITY_ORDER[action]:
            action = result.action
    return action
