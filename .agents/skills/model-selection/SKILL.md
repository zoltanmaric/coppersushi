---
name: model-selection
description: Selects models for authorized delegation and independent reviews using available models, task difficulty, speed and recorded quota usage. Use for Fast/Standard decisions, before launching a sub-agent, selecting a reviewer or escalating a model.
---

# Model selection

Honor explicit model choices and the current harness's delegation permissions. This
skill chooses how to staff authorized work; it does not authorize extra agents or
change the current conversation's model.

Before launching a delegated agent or independent reviewer, check live quota
if available. In Codex, call `get_usage_limits` and pass the response JSON
payload on stdin to `python .agents/skills/model-selection/scripts/quota.py record`.
Transfer JSON as data. The recorder uses the standard library on macOS/Linux.

If the recorder emits `weeklyPaceWarning`, warn the user in the next update
and before launching a reviewer, even if staffing stays the same. State the
observed spend, the budgeted spend, and the remaining daily budget (24 times
the sustainable hourly rate). Compare both spends over the observed span.
This is the even pace to the scheduled refresh. Consider idle time and reserve
credits before recommending a speed or model change. Repeat only when the
advice changes materially within the chat.

The recorder stores account/bucket identifiers, observation times, usage percentages
and reset windows in `~/.local/state/agent-quota/usage.csv`, shared across repositories.
It omits other response fields and uses a file lock for concurrent writers. Never
commit live responses or the log. Use `--log` for isolated test data. If access is
denied, report the recording limit and use the live reading; do not relocate private
history into the repository or claim it was saved.

Choose the lightest suitable available model:

| Work | Preferred family, when available |
| --- | --- |
| Clear, bounded inspection or routine work | Terra |
| Ordinary implementation and investigation | Sol |
| Difficult reasoning or architecture that needs stronger reasoning | Astra |

Use equivalent models when the harness exposes different names. Prefer Astra for
a first full independent review when the scope warrants it and quota allows it.
When quota is tight, use a lighter model even for the first full review.
For follow-up reviews of specific fixes, default to the lightest suitable model.
Match reasoning effort to difficulty. Do not launch duplicate attempts by default.

Use all applicable quota windows: remaining capacity, time until reset and task scope.
For the main Codex weekly allowance, read `weeklyProjection`. It extrapolates
the observed rate nearest a one-hour interval and shows its start. Suggest the
first credit at estimated depletion, or before the listed expiry if that comes
first and the user is eligible. Expiry is an exclusive deadline. Give times in the user's timezone. Later entries
assume eligible manual redemptions and continued usage at that pace. With no
measured rate, report the expiry and leave the depletion time unknown.

The planner uses known 5-hour eligibility until that window refreshes.
For `checkEligibility`, recheck the covered allowances: any one below
80% remaining can qualify for manual redemption. The projection skips that
uncertain refill. Treat `depletionWithoutFurtherResetAt` as conditional on
those skips. At that time, a credit listed in `reserveCreditExpiresAt` could
bridge the gap; tell the user before suggesting a slowdown.
Check short observation spans and other applicable windows before relying on it.
See [Codex reset eligibility and timing](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex).

Respect live availability flags and retry delays even if a percentage suggests room.

If quota data is unavailable, keep concurrency modest and use task difficulty to
choose. If recording fails, use live headroom without claiming a historical trend.
Recheck during long tasks and before expanding concurrency or escalating models;
do not poll just to fill the log. The recorder saves material changes and an hourly
observation when checked, while each summary includes the live reading.

## Apply the choice at launch

Whenever quota affects your staffing decision, give the user the next action in
the same update, including while waiting for work to start. If a manual reset
can cover the work, lead with when to use the earliest eligible credit. Recommend
redeeming now if the next review or unattended interval could outlast the live
balance. For `beforeExpiry` with a positive measured pace, expiry comes first.
Use remaining points divided by points per hour to estimate the hours available
even though the depletion timestamp is empty. When the review fits, start on the live
balance and tell the user to redeem around projected depletion or just before
expiry, whichever is earlier. When the credit expires after the review finishes,
the user can start the review before redemption. Suggest checking eligibility only for an available credit.
Include the remaining balance, local depletion clock time when known, and credit expiry
in the user's timezone. Convert Unix timestamps with a timezone-aware calculation
and cross-check depletion against the local clock plus estimated hours remaining.

Choose the model and concurrency using live capacity until redemption is confirmed.
If the work could run out before a refill is available, use one lighter agent
and identify any work it may leave unresolved. Honor explicit model choices
and live availability limits.

Inherit the parent model only when it matches the chosen model. Otherwise pass the
chosen model explicitly in the spawn call. For example, when an audit calls for Sol
and the parent uses Astra, set `model: "gpt-6.2-sol"`. If an override requires a
fresh context, give the agent a self-contained brief. Keep a short record of the
task, effective model, concurrency and quota reason.

Before escalating, distinguish missing context or tool failure from a capability
gap. Give concrete feedback and escalate only when the remaining task needs it.
The lead integrates and verifies delegated results. Give independent reviewers a fresh context and a self-contained brief, even
when they inherit the parent model. In Codex, set `fork_turns: "none"` at launch.

## Fast and Standard

For Fast/Standard decisions, compare speed and manual redemption together with
`quota.py speed --forecast FILE` on the same live JSON. Use the
[workload and discount contract](references/speed-policy.md). Choose the action
that maximizes discounted time saved while funding future work. Recommend
stopping Fast when Standard wins or Fast cannot keep work funded. If both fit
equally well, preserve the credit, then prefer Standard. Recheck at the next
decision or after a refill. A historical burn rate alone cannot identify the
cost or benefit of Fast. State assumptions or give conditional advice when
workload evidence is missing. For `conditionalOnOtherWindows` or `weeklyInfeasibleUnderAssumptions`, check both speeds and reset eligibility
against the returned live windows before recommending an action. Weekly cost in
percentage points does not give the percentage cost in a five-hour window.
