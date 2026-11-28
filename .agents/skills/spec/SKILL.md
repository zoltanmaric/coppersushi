---
name: spec
description: Design and carry large changes through implementation and independent engineering handoff. Maintain the HTML spec as working memory. Use when work spans sessions, when the user asks for a spec or brief, or when a grill ends on a task too big to carry in a confirmed summary alone.
---

# spec — a task-scoped HTML explainer

Maintain one authoritative HTML explainer in top-level `specs/` for the task’s
remaining intent. Commit it for review. Do not create Markdown specs, parallel
copies, or specs in the wiki. Use the repository’s [html-explainer skill](../html-explainer/SKILL.md) for visual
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

Own the resulting system across PRs. Delegate the outcome and its constraints;
leave the procedure to the owning skill. Verify a concrete limitation before
directing another agent to depart from it. From the brief, derive the consumer's goal,
the simplest complete design and the constraint that most shapes it. Show how a
new engineer would find the responsible code. Revisit the boundaries as you build.
Record unresolved product choices in the spec for the authorized decision maker.

At the design checkpoint, give a fresh engineer the original brief and proposed
design. Let them choose the tradeoff to challenge. Follow the agreed spec approval
authority. At implementation handoff, give a fresh engineer the brief, resulting
checkout and one plausible follow-up change. Use the pull-request skill's
“Review findings” for PRs. Keep the author's explanation out of the brief.

Ask the newcomer to explain the system to a colleague. Start with the README,
diagram and directory names. Before opening implementation files, record their
predicted owners for the follow-up and their reason. Then trace the actual path
in code, report where their prediction held or broke, and explain the PR's design
decision and strongest challenge. The lead checks the evidence, repairs the cause
of a material misunderstanding within scope, and has the affected path retraced.
Before calling a large implementation ready to merge, run a fresh final
[goldfish](../goldfish/SKILL.md) on the resulting PR or cumulative stack tip.
Give it the public brief and exact base and head. Have it discover applicable
instructions, apply “Review findings”, and cite evidence for its architectural
and merge verdicts, including anything it could not verify. The lead checks
the review trace against those obligations and the current tip. After changes,
recheck their impact and renew the verdict on the new head.

Carry unresolved tradeoffs and the next verifiable step into the next session.

Guardrails:

- Link to owning READMEs and wiki pages rather than copying their facts.
- Reconcile with current code before handoff; remove work already landed and verified.
- Keep agreed boundaries and acceptance criteria explicit; detail near-term work and
  re-plan later steps as implementation changes what remains.

When acceptance criteria pass, move lasting architecture and operating facts to
their owning READMEs, domain knowledge and decisions to the wiki, then delete the
completed spec. Git keeps its history.
