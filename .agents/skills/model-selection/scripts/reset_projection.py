"""Project manual weekly reset decisions at a constant observed usage rate."""

from collections.abc import Sequence
from typing import Literal, TypedDict


class ResetSuggestion(TypedDict):
    """Deadline or estimated depletion time for a manually redeemed weekly refill."""

    expiresAt: int
    depletesAt: int | None
    reason: Literal["depletion", "beforeExpiry", "checkEligibility"]


class ResetPlan(TypedDict):
    """Manual refill checks and the first projected shortfall if they succeed."""

    suggestions: list[ResetSuggestion]
    depletionWithoutFurtherResetAt: int | None
    reserveCreditExpiresAt: int | None


def depletion_time(
    now: float, remaining: float, points_per_hour: float | None
) -> float | None:
    """An empty balance is depleted even when no burn rate can be measured."""
    if remaining == 0:
        return now
    if not points_per_hour:
        return None
    return now + remaining * 3600 / points_per_hour


def plan_weekly_resets(
    *,
    now: float,
    remaining: float,
    refresh_at: int,
    points_per_hour: float | None,
    expiries: Sequence[int],
    short_window_eligible_until: int | None = None,
) -> ResetPlan:
    """Spend earliest-expiring credits within the active weekly window.
    Times are Unix seconds.
    """
    balance_at = now
    refresh = float(refresh_at)
    suggestions: list[ResetSuggestion] = []
    reserve_expiry = None
    for expiry in sorted(expiry for expiry in expiries if expiry > now):
        if expiry >= refresh:
            reserve_expiry = expiry
            break
        empty_at = depletion_time(balance_at, remaining, points_per_hour)
        reason: Literal["depletion", "beforeExpiry"]
        if empty_at is not None and empty_at < expiry:
            check = empty_at
            reason = "depletion"
        else:
            check = float(expiry)
            reason = "beforeExpiry"
        suggestion = ResetSuggestion(
            expiresAt=expiry,
            depletesAt=int(check) if reason == "depletion" else None,
            reason=reason,
        )
        suggestions.append(suggestion)

        if points_per_hour is None and remaining > 0:
            # Show the first deadline; later eligibility depends on unobserved usage.
            break
        spent = (check - balance_at) * (points_per_hour or 0) / 3600
        short_window_qualifies = short_window_eligible_until is not None and (
            check < short_window_eligible_until
            or (reason == "beforeExpiry" and expiry == short_window_eligible_until)
        )
        if remaining - spent >= 80 and not short_window_qualifies:
            suggestion["reason"] = "checkEligibility"
            continue
        # A full weekly allowance keeps its existing refresh
        # even when the short window resets.
        if remaining - spent < 100:
            refresh = check + 7 * 86400
        short_window_eligible_until = None
        remaining = 100
        balance_at = check
        if points_per_hour is None:
            break

    empty_at = depletion_time(balance_at, remaining, points_per_hour)
    shortfall = int(empty_at) if empty_at is not None and empty_at < refresh else None
    return ResetPlan(
        suggestions=suggestions,
        depletionWithoutFurtherResetAt=shortfall,
        reserveCreditExpiresAt=reserve_expiry if shortfall is not None else None,
    )
