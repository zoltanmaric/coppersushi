"""Discounted weekly quota policy with observed future workload scenarios
and a repeating tail.
"""

from __future__ import annotations

from dataclasses import dataclass
from bisect import bisect_right
import math
from typing import NamedTuple

WEEK = 7 * 86400
FULL = 10000  # basis points of the weekly allowance


@dataclass(frozen=True)
class Work:
    standard: int
    fast: int
    saved_seconds: int


@dataclass(frozen=True)
class Block:
    can_redeem: bool
    outcomes: tuple[tuple[float, Work], ...]


@dataclass(frozen=True)
class Forecast:
    step: int
    discount: float
    blocks: tuple[Block, ...]
    tail: Work


def integer(value: object, field: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{field} must be an integer in [{minimum}, {maximum}]")
    return value


def parse_forecast(data: object) -> Forecast:
    if not isinstance(data, dict):
        raise ValueError("speed forecast must be an object")
    step = integer(data.get("blockSeconds"), "blockSeconds", 1, WEEK)
    if WEEK % step:
        raise ValueError("blockSeconds must divide a week")
    discount = data.get("discountPerBlock")
    if type(discount) not in (int, float) or not 0 < discount < 1:
        raise ValueError("discountPerBlock must be between zero and one (exclusive)")

    def work(row: object) -> Work:
        if not isinstance(row, dict):
            raise ValueError("expected a workload object")
        standard = integer(row.get("standardBps"), "standardBps", 0, FULL)
        fast = integer(row.get("fastBps"), "fastBps", standard, FULL)
        saved = integer(row.get("savedSeconds"), "savedSeconds", 0, step)
        return Work(standard, fast, saved)

    rows = data.get("blocks")
    if not isinstance(rows, list) or not rows:
        raise ValueError("blocks must include the current work")
    blocks = []
    for row in rows:
        if not isinstance(row, dict) or type(row.get("canRedeem")) is not bool:
            raise ValueError("each block needs a boolean canRedeem")
        outcomes = row.get("outcomes")
        if not isinstance(outcomes, list) or not outcomes:
            raise ValueError("each block needs at least one outcome")
        choices = []
        for outcome in outcomes:
            job = work(outcome)
            probability = outcome.get("probability")
            if type(probability) not in (int, float) or not 0 < probability <= 1:
                raise ValueError("outcome probability must be positive and at most one")
            choices.append((probability, job))
        if not math.isclose(sum(p for p, _ in choices), 1, rel_tol=0, abs_tol=1e-12):
            raise ValueError("outcome probabilities must sum to one")
        blocks.append(Block(row["canRedeem"], tuple(choices)))
    if len(blocks[0].outcomes) != 1:
        raise ValueError("the current block's workload must be known")
    return Forecast(step, discount, tuple(blocks), work(data.get("tail")))


class Action(NamedTuple):
    speed: str
    redeem: bool
    relative_seconds: float


def best_actions(
    forecast: Forecast,
    now: int,
    balance: int,
    refresh: int,
    expiries: tuple[int, ...],
    *,
    short_window_eligible_now: bool = False,
) -> list[Action]:
    """Rank feasible current actions.
    Future actions can adapt when the next workload is revealed.
    """
    step, gamma, tail = forecast.step, forecast.discount, forecast.tail
    if refresh <= now:
        raise ValueError("weekly refresh has passed; obtain a new reading")
    credits = tuple(sorted(t for t in expiries if t > now))
    horizon = now + len(forecast.blocks) * step
    if credits and horizon < credits[-1]:
        raise ValueError("include decision blocks through the last known credit expiry")
    per_week = WEEK // step

    def tail_cycle(points: int, count: int) -> float:
        # Fund every Standard block first.
        # Identical Fast upgrades earn most at the start.
        spare = points - count * tail.standard
        if spare < 0:
            return -math.inf
        extra = tail.fast - tail.standard
        fast_count = min(count, spare // extra) if extra else count
        return (
            tail.saved_seconds * -math.expm1(fast_count * math.log(gamma)) / (1 - gamma)
        )

    full_week = tail_cycle(FULL, per_week)
    if full_week == -math.inf:
        return []
    perpetuity = full_week / -math.expm1(per_week * math.log(gamma))

    # State at a decision boundary: live balance, next refresh, first unspent credit.
    State = tuple[int, int, int]

    def advance(at: int, points: int, due: int, credit: int) -> State:
        if at >= due:
            points = FULL
            due += ((at - due) // WEEK + 1) * WEEK
        return points, due, bisect_right(credits, at, lo=credit)

    def transitions(index: int, state: State, job: Work):
        points, due, credit = state
        at = now + index * step
        for redeem in (False, True):
            eligible = points < 8000 or (index == 0 and short_window_eligible_now)
            if redeem and (
                not forecast.blocks[index].can_redeem
                or not eligible
                or credit == len(credits)
            ):
                continue
            available = FULL if redeem else points
            next_due = at + WEEK if redeem and points < FULL else due
            for speed, cost, gain in (
                ("Standard", job.standard, 0),
                ("Fast", job.fast, job.saved_seconds),
            ):
                if available >= cost:
                    after = advance(
                        at + step, available - cost, next_due, credit + int(redeem)
                    )
                    yield speed, redeem, gain, after

    initial = advance(now, balance, refresh, 0)
    layers = [{initial}]
    state_count = 1
    for i, block in enumerate(forecast.blocks):
        following = set()
        for state in layers[-1]:
            for _, job in block.outcomes:
                following.update(after for *_, after in transitions(i, state, job))
            if state_count + len(following) > 250_000:
                raise ValueError(
                    "forecast exceeds 250000 decision states; "
                    "combine adjacent work blocks"
                )
        layers.append(following)
        state_count += len(following)

    values = {}
    for state in layers[-1]:
        points, due, _ = state
        count = (due - horizon + step - 1) // step
        # Subtract the same full-week continuation at the forecast boundary.
        # Near gamma=1 its absolute value can dwarf even whole seconds saved today.
        values[state] = (
            tail_cycle(points, count) + math.expm1(count * math.log(gamma)) * perpetuity
        )

    for i in reversed(range(len(forecast.blocks))):
        previous = {}
        for state in layers[i]:
            expected = 0.0
            for probability, job in forecast.blocks[i].outcomes:
                actions = [
                    Action(speed, redeem, gain + gamma * values[after])
                    for speed, redeem, gain, after in transitions(i, state, job)
                    if values[after] != -math.inf
                ]
                if i == 0:
                    # Ignore sub-microsecond differences when choosing between actions.
                    # Stable order preserves the credit first, then prefers Standard.
                    ranked = []
                    while actions:
                        best = max(action.relative_seconds for action in actions)
                        chosen = next(
                            action
                            for action in actions
                            if best - action.relative_seconds <= 1e-6
                        )
                        ranked.append(chosen)
                        actions.remove(chosen)
                    return ranked
                if not actions:
                    expected = -math.inf
                    break
                expected += probability * max(a.relative_seconds for a in actions)
            previous[state] = expected
        values = previous
    raise AssertionError("current workload is required")
