# Copper Sushi design and review decisions

For the shared design and review method, see [Zaprega’s handoff guidance](https://github.com/zoltanmaric/zaprega/blob/8e224228fe1a710bdf30ea8b08f472ce7d9245d3/zaprega-wiki/design-and-review-handoffs.md). For the local trials, see [Copper Sushi harness evidence](agent-harness-engineering.md).

Zaprega maintains the deployed pull-request skill and its supporting skills. Zaprega also owns the [PR template deployed for GitHub](../.github/pull_request_template.md). Copper Sushi refreshes that copy from the installed skill and maintains its repository-specific [workflow instructions](../AGENTS.md).

## Key decisions

- **Zaprega adoption follows upstream main.** A Copper Sushi update PR receives the normal CI suite before automated merge. [CI workflow and recovery](../.github/workflows/README.md#automatic-zaprega-updates).
- **Separate entry points, with a required implementation handoff for large changes.**
  Design-time Goldfish runs when requested or offered and accepted. The
  [spec skill](../.agents/skills/spec/SKILL.md#engineering-handoff) requires a fresh
  final implementation review; the [PR skill](../.agents/skills/pull-request/SKILL.md#merge-readiness-for-large-changes)
  checks its evidence at merge readiness and reuses answers that still cover the
  proposed revision. [Handoff evidence and limits](agent-harness-engineering.md#forecast-handoff).
- **Interrogation trigger lives in `AGENTS.md` (`design-first`), body in the `grill` skill.**
  Rules are always in context so the *default behavior* fires reliably; skills load on
  demand. Depth is left to agent discretion, scaled to ambiguity.
- **Question zero, three-verdict ladder** (in grill, reused by goldfish's deleter
  facet): wrong question → propose the right one; right problem, misaimed ask → adjust
  the requirement; right question → proceed silently. *Rejected:* requiring every
  challenge to come with a concrete alternative — it would incentivize confabulated
  alternatives and suppress honest "smells wrong because X" signal.
- **Spec = one reviewable HTML explainer in top-level `specs/`.** Commit it for review, keep the overview readable and implementation detail accessible, and reconcile remaining work against the code. No Markdown twin or wiki spec. The wiki holds lasting knowledge; the spec lives only as long as the task.
- **Goldfish facets are a menu, not a mandate:** requirement deleter (whole before
  parts), comprehension, simplifier, critic, readiness — deleter runs first. Comprehension tests *reachability from fresh context* (repo, wiki, links),
  not self-containment. *Rejected:* accelerate/automate facets (execution-phase, not
  review lenses) and the fixed 3-reviewers × 3-rounds procedure.
- **Iterative depth (amended 2026-08-19, Zoltán, after the first goldfish run):**
  specs detail only the next step or two; goldfish findings weigh toward the next
  action and direction-validity, not failure modes of far-future steps. Observed
  stumble: the Sushi 2 goldfish surfaced step-five tolerance minutiae at planning
  time; the pre-registration structure itself was dropped as shoehorning an
  open-ended exploration into a rigid frame.
- **Ablation doctrine (`ablation`, self-referential):** every rule/skill line earns its
  place by observed stumble; re-ablate as models improve; occasional add-backs are the
  proof of aggressive-enough deletion.
- **Wiki symbiosis:** spec = working memory (dies at task end), wiki = durable
  decision layer (Zaprega supplies the wiki skill and Copper Sushi owns its local wiki policy; its `log.md` serves as
  the append-only decision log — no separate ADR system). Spec completion ends with filing lasting facts in the owning README or wiki, then deleting the completed spec.

The [original design record](https://github.com/zoltanmaric/coppersushi/blob/9c0f90fbf0176965a8589242a4e083dcc1ccac31/coppersushi-wiki/agent-workflow-design.md#sources) lists the sources that informed these choices.
