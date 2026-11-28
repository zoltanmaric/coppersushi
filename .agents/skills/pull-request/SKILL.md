---
name: pull-request
description: Guides pull request creation, review, stacking, and local cleanup when a PR merges or closes.
---

# Pull requests

## The principle

**A PR is a unit of review attention, not a unit of work.** The reviewer's attention is the scarcest resource on this project. Scope blowup while working is healthy — it's how exploration happens; the discipline belongs at the review boundary, where the blown-up working set gets refactored into digestible layers. Write big, ship small.

`commit-cadence` is the enabler: atomic, cohesive commits are pre-cut fault lines, so chopping a PR is mostly distributing existing commits across stacked branches.

## Lifecycle protocol

- **At PR creation**, **before marking ready for review**, and **when reviewing**, apply the fission tests:
  - *The and-test*: group the actual acceptance evidence by the decision it settles. If one claim can pass while another remains open, sketch the smallest working lower layer that proves the first, including its dependencies and tests. Place the remaining decision and integrated proof at the tip. Offer the strongest viable split in the owner-facing verdict, even if you prefer keeping one PR. Keep a fix and the evidence for that same claim together.
  - *The piggyback test*: any change that entered as "while we're at it" is a candidate layer.
- **When scope grows inside an open PR** (a piggyback lands), record it immediately in a "Piggybacks" ledger in the PR body, one line per item **stating the verdict**: "rides — must be understood with the feature: <reason>" or "separable — chop offered". The fission decision at ready-time then reads off the ledger instead of anyone's memory.
- When a test fires, **offer the chop** into a stack (mechanics below); the user decides. Layers split by "must be understood together", never by file type: a rule or doc whose evidence is the feature's code rides with the feature.
- Every PR body carries the template’s "Architecture delta" and "Unusually complex changes requiring reviewer attention" sections. Use the template’s guiding questions to challenge both the implementation and the requirement: seek a simpler approach, assess whether the requirement justifies the complexity, and consider relaxing or dropping it. Simplify or explain retained complexity and its tradeoff; propose requirement changes explicitly rather than silently dropping agreed behavior. Reviewers challenge the same choices. Write "None" when nothing needs special attention.
- Authors update the owning wiki page in the first layer that changes a documented requirement or delivers planned behavior. Record measured results in the layer that supplies the evidence. Reviewers flag stale claims on the owning pages at each layer’s head, including pages outside the diff.
- At creation, ready-time and review, use `system-design-diagram` when a README architecture diagram or a boundary, store, or data path it depicts changes. In read-only review, independently assess the resulting system even when the diagram is untouched. Use the skill for the Architecture delta section.
- Push when ready. Before reporting verification, check which CI jobs ran on the current PR head and their outcomes. Run any relevant omitted check separately and report pending or unavailable checks.
- Once a PR is ready for review, watch its review threads and checks while other work continues; stop watching when it becomes draft, merges or closes.
- As soon as you learn a PR merged or closed, remove its local branch and unused worktree. Preserve uncommitted or local-only work and branches still needed by open PRs; report any cleanup blocked by those conditions. Use the worktree manager's archive operation for managed worktrees.
- When a goldfish reviews a PR touching `.agents/` or any `AGENTS.md`, the critic reads `.agents/skills/AGENTS.md` and the vendor guidelines it links before the diff.

## Merge readiness for large changes

For a spec-sized change, including a conditional merge recommendation, run
`python .agents/skills/pull-request/scripts/coverage.py BASE HEAD` with the PR's
immediate base. Use the checkout-specific record it creates. It lists the PR
skill's questions, changed files and owning README hierarchy. Add the template's
questions when assessing the PR packet. Map each material decision to the
artifacts the applicable rules govern before considering earlier verdicts.

Assign unsupported questions to fresh [implementation reviewers](../spec/SKILL.md#engineering-handoff)
by review obligation. Give each a distinct scope and the relevant artifacts.
For each question, inspect the least convincing instance, then follow it through
the next consumer. Quote or locate the actual evidence at both ends. A rule
about a reader-facing artifact must be satisfied by that artifact. A clean
example elsewhere cannot justify a general verdict.

Key `answers` by question. Record `status` (supported, finding, excluded, open),
`evidence` and `judgment`; for supported judgments record the strongest
`counterexample` examined and what ruled it out. Record actual exceptions as
findings even if they do not block merge. Have a fresh critic challenge the
weakest answers against the original questions and their consumers. Resolve
each discrepancy or carry it into the verdict. Fill `critic` with the independent
reviewer’s identity, their actual challenge, and its disposition. Link or attach
the completed record where the next reviewer can retrieve it. Run `--check`;
name remaining gaps in the verdict and reuse
supported answers while they cover the proposed revision.

## Review findings

Review primarily as a Google senior principal engineer: judge whether the PR addresses the right problem, then whether it uses the right architecture. Read the surrounding system and its owning design documents before accepting the proposed framing. Challenge a symptom fix when the cause belongs at a different boundary or level.

Start with the resulting tree at the reviewed tip (the cumulative tip for a stack). Start at the affected component’s README. Use its diagram, links and filenames to trace one successful operation and one relevant failure to the public entry points. Check each arrow against the code. Identify who calls whom, what moves, what is stored or read back, and where the failure stops. Flag any step the diagram invents or any owner the reader has to guess. At each ownership boundary, inspect both its children and the files left at their parent. Follow callers into a child when ownership overlaps, a module mixes jobs, or the README leaves the workflow unclear. Stop when the path and owners are clear. Recommend a move or split only when it clarifies a real responsibility. Where a comparable component exists, use its README hierarchy to judge how easily a reader can find the owners. Check consumers, tests, fixtures, generators and stale references before recommending moves or deletions. Distinguish tracked files from ignored local residue.

Then assess interfaces, data flow, domain models, duplicated rules and dependencies. Compare the proposed design with the simplest credible alternative. For library or framework integrations, verify relevant supported APIs in the pinned version before endorsing custom machinery; state the native option or support gap and any behavior tradeoff. Do not favor a small diff when it shoehorns behavior into an awkward architecture; recommend restructuring when it removes the cause or makes responsibilities clearer. Challenge overengineering and excessive defensive programming for this use case:

- What is more complicated or conservative than the actual requirement needs?
- When the change relies on a required input or step, trace one failure to the reported result. Check that the affected result visibly fails or identifies a substitute covered by the `required-inputs` exception.
- Which guards or abstractions exist only for unlikely failures? What supports that likelihood estimate?
- If the failure occurs, how bad is it, and how hard is recovery? Does handling it justify the added complexity, or would a clear failure suffice?

Weigh likelihood, impact and recovery cost together; a claimed “under 1%” probability alone neither justifies nor rules out protection. Ground the verdict in concrete code and consequences.

Give the user the architectural verdict and remaining compromises alongside the merge verdict, including when summarizing a delegated review. Answer each requested design question or identify what was left unassessed. For folder layout, name the paths you would keep, move, combine or remove and explain why. Ground concerns in specific code, explain their practical effect and name a better direction; do not invent objections to fill a checklist. Check whether this is the right unit of review: propose a split for independently understandable changes, and keep changes together when separation would hide their reasoning.

Check whether raw external representations escape their boundary, or internal callers unnecessarily serialize and reconstruct domain objects.

Run [Reaper discovery](../reaper/SKILL.md#discover) for what the PR makes unnecessary,
including affected material outside its diff. Choose how to handle candidates within
the review's authorization: report findings, implement cleanup in the current PR, or
offer a separate stacked PR using the fission tests. Apply Reaper's execution and
independent-review requirements when implementing cleanup; discovery alone does not
start its standalone workflow.

- When addressing a review comment, reply in its thread explaining the change and referencing the commit.
- Keep review findings in chat by default. Post them to a pull request only if the user explicitly asks; first show the proposed comment text and anchors and get approval.
- Post each approved finding as a separate inline review thread on the narrowest relevant changed line, so it can be replied to and resolved independently. If no exact line exists, use the closest relevant changed line. Post a top-level summary only if the user asks.
- Attribute each posted thread with the agent, model version and reasoning effort. If the runtime does not expose a field, say so instead of guessing.

## Stacks

GitHub-native stacked PRs (public preview since 2026-07): an ordered chain of branches where each PR targets the branch below it and shows reviewers only its own layer's diff.

### Facts

- The bottom branch targets the trunk (`main`); every other branch targets the one below.
- Merging the **top** PR merges the whole stack in one click. Merging a **mid-stack** PR merges it and everything below; PRs above stay open and auto-retarget the trunk, with remaining branches auto-rebased by GitHub.
- Squash, rebase, and merge-commit methods all work; stacks are merge-queue aware, and branch protections still apply.
- Limitations: all branches must live in the same repository (no cross-fork); not supported in GitHub Desktop.
- `gh stack` metadata lives in `.git/gh-stack` (local JSON, never committed); interrupted rebase state in `.git/gh-stack-rebase-state`.

### Command map (`gh stack`, official extension `github/gh-stack`)

Prerequisite: `gh extension install github/gh-stack` — official, but not bundled with `gh`.
`submit`, `push`, `sync`, and `link` may create or update pull requests without confirmation. `merge` changes the trunk and requires an explicit request.

- `init [branches...] [--base <trunk>]` — start a stack, or adopt existing branches listed bottom→top.
- `add <branch>` / `add -Am "<msg>"` — new layer on top; `-Am` stages, commits, and creates the branch in one step.
- `submit` — push all branches and create/update PRs with correct bases (opens an editor; `--auto` skips it but creates new PRs as drafts; `--open` marks them ready).
- `sync` — fetch, cascade-rebase, push, and prune merged layers; offers resolutions when local and remote stacks diverge.
- `rebase` — cascade-rebase after editing a lower layer; pauses on conflicts (`--continue` / `--abort`).
- `modify` — interactive restructure: reorder, fold, drop, insert, rename (needs a clean tree and linear history).
- `link` — declare a stack from existing PR numbers without local tracking.
- `merge` — all-or-nothing merge of the stack from the CLI.
- `view`, `up`/`down`/`top`/`bottom`/`trunk`, `checkout` — inspect and navigate.

### Recipes

- **Chop an oversized PR into a stack**: create layer branches off the trunk, distribute the existing commits bottom→top (entangled commits need re-slicing), `gh stack init <b1> <b2> …` to adopt them, then `gh stack submit` — it retargets the existing PR's base onto its new lower layer.
- **New layer on an existing stack**: `gh stack add <branch>`, commit, `gh stack submit`. Never `gh pr create` or a hand `git rebase --onto` inside a stack: the PR gets the right base but joins no stack, and the tracking desyncs — repair with `gh stack link <bottom> … <top>`.
- **Fix a lower layer**: `gh stack checkout <layer>`, commit, `gh stack rebase`, `gh stack push`.
- **Insert or reorder layers**: GitHub only grows a stack at the top, so `submit` and `link` cannot retarget a stacked PR onto a new layer below it, and `init` refuses on a branch that is already stacked. Rewrite ancestry with `git rebase --onto` and push the rebased branches; `gh stack unstack <stack-number>` (PRs and branches untouched; the bare form refuses when the stack holds a merged layer); `gh pr edit <n> --base <lower>` for each PR whose base moves; `gh stack link <b1> … <bn>` to create the stack on GitHub; `gh stack init <b1> … <bn> --base <trunk>` for local tracking.
- **After a partial merge**: `gh stack sync --prune`.
