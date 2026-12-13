"""Policy decisions independent of PostgreSQL writes."""

from .quality import Validation
from .settings import DEFAULT_MIN_ROWS, PublicationPolicy


def publication_decision(
    validation: Validation, previous: dict[str, int], policy: PublicationPolicy,
    override_reason: str | None,
) -> dict:
    hard: list[dict] = []
    soft: list[dict] = []
    counts = validation.summary()
    accepted, rejected = counts["accepted_by_table"], counts["rejected_by_table"]
    if not counts["accepted_count"]:
        hard.append({"code": "empty_snapshot"})
    for name in sorted(DEFAULT_MIN_ROWS.keys() | policy.min_rows.keys()):
        minimum = max(DEFAULT_MIN_ROWS.get(name, 0), policy.min_rows.get(name, 0))
        if accepted[name] < minimum:
            hard.append({"code": "min_rows", "entity": name, "actual": accepted[name], "limit": minimum})

    active = {order["order_id"] for order in validation.accepted["purchase_orders"]
              if order["status"] == "ACTIVE"}
    covered = {item["order_id"] for item in validation.accepted["order_items"]} & active
    if active and (coverage := len(covered) / len(active)) < policy.min_active_order_coverage:
        hard.append({"code": "active_order_coverage", "actual": coverage,
                     "limit": policy.min_active_order_coverage})

    def check_rejected(entity: str, bad: int, total: int, limit: float) -> None:
        if total and (rate := bad / total) > limit:
            soft.append({"code": "rejection_rate", "entity": entity, "actual": rate, "limit": limit})

    check_rejected("snapshot", counts["rejected_count"], counts["input_count"], policy.max_rejected)
    for name, limit in policy.max_entity_rejected.items():
        bad = rejected.get(name, 0)
        check_rejected(name, bad, accepted[name] + bad, limit)
    previous_total = sum(previous.values())
    if previous_total and (ratio := counts["accepted_count"] / previous_total) < policy.min_total_retained:
        soft.append({"code": "volume_drop", "entity": "snapshot", "actual": ratio, "limit": policy.min_total_retained})
    for name, limit in policy.min_retained.items():
        before = previous.get(name, 0)
        if before and (ratio := accepted[name] / before) < limit:
            soft.append({"code": "volume_drop", "entity": name, "actual": ratio, "limit": limit})

    reason = override_reason.strip() if override_reason else None
    return {
        "allowed": not hard and (not soft or bool(reason)),
        "hard": hard, "soft": soft, "override_reason": reason,
        "previous_counts": previous,
    }
