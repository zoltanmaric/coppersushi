---
name: spec
description: Design and carry large changes through implementation and independent engineering handoff. Maintain the HTML spec as working memory. Use when work spans sessions, when the user asks for a spec or brief, or when a grill ends on a task too big to carry in a confirmed summary alone.
---

# spec — a task-scoped HTML explainer

Maintain one authoritative HTML explainer in top-level `specs/` for the task’s
remaining intent. Commit it for review. Do not create Markdown specs, parallel
copies, or specs in the wiki. Use the repository’s html-explainer skill (`.agents/skills/html-explainer/SKILL.md`) for visual
teaching, project styling and rendered verification.

Lead with a short overview; put necessary implementation contracts in linked or
expandable detail. Preserve enough context for a fresh agent to act with the repo.
Suggested shape:

- **Problem** — a few sentences.
- **Approach** — including rejected alternatives, with reasons.
- **Acceptance criteria** — as runnable checks where possible. This is the load-bearing
  section: how will both of us know it's done?

When component ownership or runtime connections matter to the proposal, show
where the work lives and how the components interact. Use a small folder tree,
an HTML diagram, or both; omit whichever adds no useful information.

Distinguish the verified baseline, agreed changes and parked ideas. Deferred ideas
do not enter implementation steps or completion criteria.

## Engineering handoff

Start with the consumer’s goal, the simplest complete design and its defining
tradeoff. Give a fresh engineer the proposed design to challenge. Follow the
agreed approval authority. Revisit boundaries as the implementation takes shape.

The lead owns the outcome through handoff. Before declaring it ready, verify
what the next person will actually receive and can do with it. When the work
changes, establish which earlier evidence still supports that claim.

For the final implementation handoff, run a fresh goldfish (`.agents/skills/goldfish/SKILL.md`)
on the resulting PR or cumulative stack tip using the PR review and coverage criteria (`.agents/skills/pull-request/SKILL.md`, merge readiness for large changes). Give the reviewer the original brief and a plausible follow-up
change. Have them explain the system from the README, diagram and tree, predict
where the change belongs, then check their account against the implementation.
For changed architecture claims, have them compare the before/after diagrams
with the entry points that implement each affected responsibility. Ask for the
claim and its evidence or discrepancy. The lead follows up on any uncovered claim
before accepting the architectural verdict.
Record the revision, coverage evidence, architectural and merge verdicts, and
anything still unverified.

Carry unresolved tradeoffs and the next verifiable step into the next session.

Guardrails:

- Link to owning READMEs and wiki pages rather than copying their facts.
- Reconcile with current code before handoff; remove work already landed and verified.
- Keep agreed boundaries and acceptance criteria explicit; detail near-term work and
  re-plan later steps as implementation changes what remains.

When acceptance criteria pass, move lasting architecture and operating facts to
their owning READMEs, domain knowledge and decisions to the wiki, then delete the
completed spec. Git keeps its history.
