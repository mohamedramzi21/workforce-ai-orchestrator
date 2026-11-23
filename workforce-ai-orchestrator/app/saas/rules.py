from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

SENSITIVE_SCOPE_MARKERS = (
    "admin", "email", "mail", "drive", "file", "payroll", "finance", "health",
    "customer", "write", "upload", "training",
)


def renewal_notice_date(renewal_date: date, notice_days: int) -> date:
    return renewal_date - timedelta(days=notice_days)


def renewal_is_due_soon(
    renewal_date: date,
    notice_days: int,
    within_days: int,
    *,
    today: date | None = None,
) -> bool:
    """A renewal is in the review window from its notice date through N days after it."""
    current_day = today or date.today()
    notice_date = renewal_notice_date(renewal_date, notice_days)
    return notice_date <= current_day + timedelta(days=within_days) and renewal_date >= current_day


def is_license_unused(
    last_activity_at: datetime | None,
    inactive_days: int,
    *,
    now: datetime | None = None,
) -> bool:
    if last_activity_at is None:
        return True
    current = now or datetime.now(UTC)
    activity = last_activity_at
    if activity.tzinfo is None:
        activity = activity.replace(tzinfo=UTC)
    return activity < current - timedelta(days=inactive_days)


def potential_savings(cost_per_seat: Decimal, unused_licenses: int) -> Decimal:
    return (cost_per_seat * unused_licenses).quantize(Decimal("0.01"))


def risk_score(
    affected_user_count: int,
    data_scopes: list[str],
    *,
    is_declared: bool,
    is_ai_tool: bool,
) -> int:
    """Compute a reproducible 0-100 score; the LLM never contributes to the score."""
    users_component = min(max(affected_user_count, 0), 20)
    sensitive = sum(
        1 for scope in set(data_scopes)
        if any(marker in scope.casefold() for marker in SENSITIVE_SCOPE_MARKERS)
    )
    scopes_component = min(sensitive * 15, 30)
    unknown_component = 25 if not is_declared else 0
    ai_component = 25 if is_ai_tool else 0
    return min(users_component + scopes_component + unknown_component + ai_component, 100)


def risk_band(score: int) -> str:
    if score >= 70:
        return "HIGH"
    if score >= 35:
        return "MEDIUM"
    return "LOW"


def deterministic_classification(observation: dict[str, Any]) -> dict[str, str]:
    category = "AI" if observation.get("is_ai_tool") else str(observation.get("category") or "OTHER")
    app_name = str(observation.get("application_name") or "Application inconnue")
    scopes = list(observation.get("data_scopes") or [])
    if observation.get("is_ai_tool"):
        nature = "Outil d'intelligence artificielle générative"
    elif category == "COLLABORATION":
        nature = "Outil de collaboration"
    else:
        nature = "Application SaaS"
    if not observation.get("is_declared"):
        summary = f"{app_name} n'est pas dans le catalogue approuvé."
    else:
        summary = f"{app_name} est déjà référencée dans le catalogue."
    if scopes:
        summary += f" Portées observées : {', '.join(scopes[:4])}."
    return {"category": category, "tool_nature": nature, "risk_summary": summary}


def spend_summary(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Aggregate amounts separately per currency to avoid invalid mixed-currency totals."""
    apps: dict[tuple[str, str], Decimal] = {}
    departments: dict[tuple[str, str], Decimal] = {}
    for record in records:
        amount = Decimal(str(record["amount"]))
        currency = str(record["currency"])
        apps[(str(record["application"]), currency)] = apps.get((str(record["application"]), currency), Decimal(0)) + amount
        department = str(record.get("department") or "Non attribué")
        departments[(department, currency)] = departments.get((department, currency), Decimal(0)) + amount
    return {
        "by_application": [
            {"application": name, "currency": currency, "total": total.quantize(Decimal("0.01"))}
            for (name, currency), total in sorted(apps.items())
        ],
        "by_department": [
            {"department": name, "currency": currency, "total": total.quantize(Decimal("0.01"))}
            for (name, currency), total in sorted(departments.items())
        ],
    }
