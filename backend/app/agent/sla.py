"""Deterministic SLA service-credit calculator.

Mirrors the credit schedule in ``data/kb/sla-and-service-credits.md``. Arithmetic
belongs in code, not in the model: the LLM calls this tool instead of computing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Plan = Literal["starter", "team", "business", "enterprise"]

# (commitment %, [(lower bound inclusive, credit %), ...] from best to worst)
SCHEDULE: dict[str, tuple[float, list[tuple[float, int]]]] = {
    "team": (99.5, [(99.0, 10), (95.0, 25), (0.0, 50)]),
    "business": (99.9, [(99.5, 10), (99.0, 25), (0.0, 50)]),
    "enterprise": (99.95, [(99.9, 10), (99.5, 25), (0.0, 50)]),
}
CREDIT_CAP_PERCENT = 50


class SlaCredit(BaseModel):
    plan: Plan
    days_in_month: int
    total_minutes: int
    downtime_minutes: float
    uptime_percent: float
    commitment_percent: float | None
    credit_percent: int
    credit_usd: float | None
    explanation: str


def calculate_sla_credit(
    plan: Plan, downtime_minutes: float, days_in_month: int = 30, monthly_fee_usd: float | None = None
) -> SlaCredit:
    if downtime_minutes < 0:
        raise ValueError("downtime_minutes must be >= 0")
    if not 28 <= days_in_month <= 31:
        raise ValueError("days_in_month must be between 28 and 31")
    total = days_in_month * 24 * 60
    if downtime_minutes > total:
        raise ValueError("downtime exceeds the length of the month")
    uptime = (total - downtime_minutes) / total * 100
    shown = f"{uptime:.2f}%"

    if plan == "starter":
        return SlaCredit(
            plan=plan,
            days_in_month=days_in_month,
            total_minutes=total,
            downtime_minutes=downtime_minutes,
            uptime_percent=round(uptime, 4),
            commitment_percent=None,
            credit_percent=0,
            credit_usd=0.0 if monthly_fee_usd is not None else None,
            explanation=f"Starter has no uptime SLA, so no service credit applies (uptime was {shown}).",
        )

    commitment, tiers = SCHEDULE[plan]
    credit = 0
    if uptime < commitment:
        credit = next(pct for lower, pct in tiers if uptime >= lower)
    credit = min(credit, CREDIT_CAP_PERCENT)
    credit_usd = round(monthly_fee_usd * credit / 100, 2) if monthly_fee_usd is not None else None
    if credit == 0:
        explanation = f"Uptime {shown} meets the {commitment}% commitment for {plan.title()}: no credit."
    else:
        explanation = (
            f"{downtime_minutes:g} minutes down in a {days_in_month}-day month ({total:,} minutes) "
            f"gives {shown} uptime, "
            f"below the {commitment}% {plan.title()} commitment: {credit}% service credit"
            + (f" (${credit_usd:,.2f})" if credit_usd is not None else "")
            + ", applied to the next invoice."
        )
    return SlaCredit(
        plan=plan,
        days_in_month=days_in_month,
        total_minutes=total,
        downtime_minutes=downtime_minutes,
        uptime_percent=round(uptime, 4),
        commitment_percent=commitment,
        credit_percent=credit,
        credit_usd=credit_usd,
        explanation=explanation,
    )
