"""Small exact schedules, independent enumeration, and the recorder CLI boundary."""

import itertools
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from quota import speed_decision
from speed_policy import Block, Forecast, Work, WEEK, best_actions, parse_forecast

DAY = WEEK // 7
IDLE = Work(0, 0, 0)


def block(job, available=False):
    return Block(available, ((1, job),))


def solve(blocks, balance=10000, due=WEEK, credits=(), tail=IDLE, gamma=0.9):
    return best_actions(
        Forecast(DAY, gamma, tuple(blocks), tail), 0, balance, due, credits
    )


class SpeedTests(unittest.TestCase):
    def test_spend_expiring_capacity_then_redeem(self):
        blocks = [block(Work(1000, 3500, 100)), block(Work(5000, 6000, 200), True)]
        result = solve(blocks, 4500, credits=(DAY + 1,))
        self.assertEqual(result[0][:2], ("Fast", False))
        self.assertEqual(result[0].relative_seconds, 280)
        at_refill = solve(blocks[1:], 1000, credits=(1,))
        self.assertEqual(at_refill[0][:2], ("Fast", True))

    def test_stop_fast_to_fund_unattended_work_before_tomorrows_credit(self):
        blocks = [
            block(Work(1000, 5000, 60), True),
            block(Work(3000, 3000, 0)),
            block(Work(8000, 10000, 300), True),
        ]
        result = solve(blocks, 6000, credits=(2 * DAY + 1,))
        self.assertEqual([a[:2] for a in result], [("Standard", False)])

    def test_keep_automatic_refresh_and_credit_for_next_window(self):
        blocks = [
            block(Work(1000, 2000, 20), True),
            block(Work(10000, 10000, 0)),
            block(Work(10000, 10000, 0), True),
        ]
        self.assertEqual(
            solve(blocks, 3000, DAY, (2 * DAY + 1,))[0][:2], ("Fast", False)
        )

    def test_uniform_tail_prices_future_work(self):
        tail = Work(1000, 3000, 120)
        result = solve([block(Work(1000, 3000, 5))], 9000, 7 * DAY, tail=tail)
        self.assertEqual(result[0][:2], ("Standard", False))
        self.assertAlmostEqual(
            result[0].relative_seconds - result[1].relative_seconds, 0.9 * 120 - 5
        )
        self.assertFalse(solve([block(IDLE)], tail=Work(1500, 1500, 0)))

    def test_expiring_credit_is_kept_when_fast_fits_forever_either_way(self):
        actions = solve(
            [block(Work(100, 200, 10), True)],
            5000,
            5 * DAY,
            (1,),
            Work(100, 200, 120),
            gamma=0.99,
        )
        self.assertEqual(actions[0][:2], ("Fast", False))

    def test_near_undiscounted_tail_keeps_one_second_upgrade_visible(self):
        actions = solve(
            [block(Work(0, 0, 1))], tail=Work(0, 0, 100), gamma=math.nextafter(1.0, 0.0)
        )
        self.assertEqual(actions[0][:2], ("Fast", False))
        self.assertAlmostEqual(
            actions[0].relative_seconds - actions[1].relative_seconds, 1
        )

    def test_expected_future_value_and_hard_feasibility_in_every_outcome(self):
        now = block(Work(0, 6000, 45))
        later = Block(False, ((0.75, Work(0, 6000, 80)), (0.25, IDLE)))
        self.assertEqual(solve([now, later])[0][:2], ("Standard", False))
        later = Block(False, ((0.25, Work(0, 6000, 80)), (0.75, IDLE)))
        self.assertEqual(solve([now, later])[0][:2], ("Fast", False))
        required = Block(False, ((0.001, Work(6000, 6000, 0)), (0.999, IDLE)))
        self.assertEqual(len(solve([now, required])), 1)

    def test_ties_expiry_eligibility_and_no_midblock_refill(self):
        self.assertEqual(
            solve([block(IDLE, True)], 5000, credits=(1,))[0][:2], ("Standard", False)
        )
        for balance, expiry in [(8000, 1), (7999, 0)]:
            self.assertFalse(
                solve([block(Work(10000, 10000, 0), True)], balance, credits=(expiry,))
            )
        self.assertFalse(solve([block(Work(10000, 10000, 0))], 1, due=1))

    def test_oracle_enumerates_action_sequences(self):
        rng = random.Random(127)
        for _ in range(120):
            n = rng.randint(1, 4)
            jobs = []
            for _ in range(n):
                base = rng.choice([0, 1000, 4000])
                jobs.append(
                    Work(base, base + rng.choice([0, 2000, 5000]), rng.randrange(100))
                )
            available = [rng.choice([True, False]) for _ in jobs]
            initial = rng.randrange(11) * 1000
            expiry_days = sorted(rng.randint(0, n) for _ in range(rng.randrange(3)))
            natural = rng.randint(1, 7)
            expected = {}
            for sequence in itertools.product(range(4), repeat=n):
                balance, due, inventory, score = initial, natural, list(expiry_days), 0
                for day, (choice, job) in enumerate(zip(sequence, jobs)):
                    if day == due:
                        balance, due = 10000, day + 7
                    inventory = [e for e in inventory if e > day]
                    if choice >= 2:
                        if not available[day] or balance >= 8000 or not inventory:
                            break
                        inventory.pop(0)
                        balance, due = 10000, day + 7
                    balance -= job.fast if choice % 2 else job.standard
                    if balance < 0:
                        break
                    if choice % 2:
                        score += 0.9**day * job.saved_seconds
                else:
                    first = (
                        "Fast" if sequence[0] % 2 else "Standard",
                        sequence[0] >= 2,
                    )
                    expected[first] = max(score, expected.get(first, 0))
            actual = solve(
                [block(j, a) for j, a in zip(jobs, available)],
                initial,
                natural * DAY,
                tuple(d * DAY for d in expiry_days),
            )
            self.assertEqual(set(expected), {a[:2] for a in actual})
            for a in actual:
                self.assertAlmostEqual(expected[a[:2]], a.relative_seconds)

    def test_cli_and_invalid_forecast(self):
        work = dict(standardBps=100, fastBps=200, savedSeconds=60)
        forecast = dict(
            blockSeconds=DAY,
            discountPerBlock=0.95,
            tail=work,
            blocks=[dict(canRedeem=False, outcomes=[dict(probability=1, **work)])],
        )
        reading = dict(
            accountId="example",
            ordinaryUsageAllowed=True,
            rateLimitResetCredits={"credits": []},
            rateLimits={
                "limitId": "codex",
                "primary": dict(
                    usedPercent=10,
                    windowDurationMins=10080,
                    resetsAt=int(time.time()) + DAY,
                ),
            },
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "forecast.json"
            path.write_text(json.dumps(forecast))
            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "quota.py"),
                    "speed",
                    "--forecast",
                    str(path),
                ],
                input=json.dumps(reading),
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout)["speed"], "Fast")
        short = dict(
            windowDurationMins=300, usedPercent=100, resetsAt=int(time.time()) + 600
        )
        reading["rateLimits"]["secondary"] = short
        conditional = speed_decision(reading, forecast, int(time.time()))
        self.assertEqual(conditional["status"], "conditionalOnOtherWindows")
        self.assertEqual(conditional["otherWindows"], [short])
        # Current five-hour use can unlock a weekly refill. Future short-window
        # eligibility is unknown and must remain conditional in either direction.
        now = int(time.time())
        reading["rateLimitResetCredits"]["credits"] = [
            {
                "status": "available",
                "resetType": "codexRateLimits",
                "expiresAt": now + 60,
            }
        ]
        large = dict(standardBps=9500, fastBps=9800, savedSeconds=60, probability=1)
        forecast["blocks"] = [dict(canRedeem=True, outcomes=[large])]
        forecast["tail"] = dict(standardBps=0, fastBps=0, savedSeconds=0)
        funded = speed_decision(reading, forecast, now)
        self.assertEqual(funded["status"], "conditionalOnOtherWindows")
        self.assertEqual(funded["redeemCreditExpiringAt"], now + 60)
        forecast["blocks"][0]["canRedeem"] = False
        constrained = speed_decision(reading, forecast, now)
        self.assertEqual(constrained["status"], "weeklyInfeasibleUnderAssumptions")
        self.assertEqual(constrained["otherWindows"], [short])
        short["resetsAt"] = None
        with self.assertRaisesRegex(ValueError, "incomplete Codex secondary"):
            speed_decision(reading, forecast, int(time.time()))
        for field, invalid in [
            ("blockSeconds", 11),
            ("discountPerBlock", 1),
            ("blocks", []),
            ("tail", dict(standardBps=True, fastBps=10, savedSeconds=0)),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse_forecast(forecast | {field: invalid})
