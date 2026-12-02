# Choosing speed and redemption together

Use a workload forecast separate from the live usage response. For example, the following one-day forecast has one six-hour review block followed by three idle blocks. It assumes four identical six-hour blocks of baseline demand per day thereafter. Extend the explicit forecast through the last known credit expiry. Supply any likely future changes in work intensity or the value of speed there.

```json
{
  "blockSeconds": 21600,
  "discountPerBlock": 0.99,
  "blocks": [
    {"canRedeem": true, "outcomes": [{"probability": 1, "standardBps": 80, "fastBps": 160, "savedSeconds": 120}]},
    {"canRedeem": false, "outcomes": [{"probability": 1, "standardBps": 0, "fastBps": 0, "savedSeconds": 0}]},
    {"canRedeem": false, "outcomes": [{"probability": 1, "standardBps": 0, "fastBps": 0, "savedSeconds": 0}]},
    {"canRedeem": false, "outcomes": [{"probability": 1, "standardBps": 0, "fastBps": 0, "savedSeconds": 0}]}
  ],
  "tail": {"standardBps": 80, "fastBps": 160, "savedSeconds": 120}
}
```

A basis point is 0.01% of the weekly allowance. Estimate both speeds for the same useful work. Count time saved for the user, including whether faster generation shortens the critical path. State the assumed workload, availability and discount (for a time-value half-life of H seconds, use 2 raised to the power −blockSeconds/H). Do not attribute a mixed historical burn rate to either speed without evidence.

The first outcome is known. Each future block can list independent alternatives with probabilities summing to one. The workload is revealed at the start of its block. Fund all listed outcomes, including whichever one needs the most quota. Pick a block size dividing seven days and small enough to capture actual decisions. Treat all spend as due at block start and allow redemption only there, when the user can act. Include an available boundary before each intended redemption. A full weekly refill replaces the balance and restarts the seven-day clock; an automatic refresh advances on its own schedule. Recheck the live schedule after a refill.

For a feasible action, the value is its time saving plus the discounted expected value of the next state. Choose the largest value. For differences within one microsecond, preserve the credit, then choose Standard. Feasibility requires every planned block to fit, even in the repeating tail. Each tail week funds Standard first, then buys identical Fast upgrades as early as its spare quota permits. Discounting that weekly pattern as a geometric series prices the consequence beyond the last dated block. The repeating tail is an explicit assumption. It includes no new credit grants.

Read the alternatives’ opportunity costs in discounted seconds relative to the recommended weekly action. Report the best feasible alternative that would change the advice and the difference in discounted seconds. For a speed decision, compare the best plan at each speed, allowing either to redeem. If the opposite speed is infeasible, explain which capacity assumption matters. Replan at the next block and whenever work, speed costs, balance, or reset timing changes. If plausible forecasts disagree, give conditional advice and identify which input would settle it.
