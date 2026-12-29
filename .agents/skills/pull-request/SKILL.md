---
name: pull-request
description: Handles “chisel” on a brainstorming branch, PR or stack. Prepares, reviews, publishes and restacks pull requests, assesses readiness and handles authorized merges. Use for contributing APM-managed skills upstream from a consumer checkout.
---

# Pull requests

Use this workflow for standalone PRs and native GitHub stacks, including read-only reviews.
Resolve the base and repository from the checkout. For access failures, use the
GitHub CLI troubleshooting skill (`.agents/skills/gh/SKILL.md`). Before delegating an independent
review, follow the model-selection skill (`.agents/skills/model-selection/SKILL.md`).
Check quota and relay any pacing warning before launching. Follow host permissions.

## Brainstorm and chisel

During brainstorming, let unrelated fixes, refactors and harness ideas accumulate on the branch or draft PR. Keep commits cohesive where practical. Leave the shipping decision open.

When the user says **chisel**, read the whole change against its original base, through the cumulative tip for a stack, including pending local edits. Use the PR discussion and available conversation to recover why the work changed direction. Identify what the owner deliberately chose and why, including decisions made earlier in the exploration. If the intended outcome is still unclear, ask what they would miss if the PR closed today. State the outcome the owner values and the surviving work delivers. Ask what you would build from the base today if the prototype had never existed. A smaller implementation, a fresh start or shipping nothing can each be the right answer.

Propose cutting roughly 80% of the explored changes. Use that target to challenge whole ideas and layers. Judge each cut by what the user would lose. Keep the behavior and evidence needed for the outcome even when that means retaining more. Name what to keep or rebuild and why, then list concrete cuts and their costs. Let the user push back before applying them. Leave discarded published ideas in the closed PR, where its diff and discussion remain available. Before rewriting its branch or cutting unpublished edits, check what the PR actually preserves. Save any work the cuts would otherwise erase in a local commit or patch. Split surviving work only when it earns separate review.

## Lifecycle protocol

- At PR creation, ready-time and review, apply the fission tests to work proposed for shipping. Defer them for exploratory work while brainstorming:
  - *The and-test*: group the actual acceptance evidence by the decision it settles. If one claim can pass while another remains open, sketch the smallest working lower layer that proves the first, including its dependencies and tests. Place the remaining decision and integrated proof at the tip. Offer the strongest viable split in the owner-facing verdict, even if you prefer keeping one PR. Keep a fix and the evidence for that same claim together.

    When a diff moves existing logic and changes its behavior, ask whether a reviewer can first verify that the move preserves behavior. If so, offer that as the first PR and keep the behavior change with its tests in the next. If the move’s purpose is unclear on its own, link to the code that uses it in the prototype or stack tip. [Jeff Sarnat, *Structuring Changes With The Code Reviewer in Mind*](https://jeff.sarn.at/blog/structuring-changes-with-the-code-reviewer-in-mind)
  - *The ownership test*: What would another Zaprega consumer have to rediscover or rebuild? Consider the principle separately from the implementation. Name what belongs in Zaprega and why the rest belongs in the project.
  - *The piggyback test*: for a “while we’re at it” change, consider dropping it first. Record the verdict in the PR’s Piggybacks ledger when deciding scope. Drop it, explain why it belongs with the feature, or offer a separate layer if it has independent value.
- When retained work warrants a split, **offer the chop** into a stack (mechanics below); the user decides. Layers split by "must be understood together", never by file type: a rule or doc whose evidence is the feature's code rides with the feature.
- Use the consumer’s PR template when present, otherwise use the [shared template](references/pull_request_template.md). Every PR body carries the template’s "Architecture delta" and "Unusually complex changes requiring reviewer attention" sections. Use the template’s guiding questions to challenge both the implementation and the requirement: seek a simpler approach, assess whether the requirement justifies the complexity, and consider relaxing or dropping it. Simplify or explain retained complexity and its tradeoff; propose requirement changes explicitly rather than silently dropping agreed behavior. Reviewers challenge the same choices. Write "None" when nothing needs special attention.
- Authors update the owning wiki page in the first layer that changes a documented requirement or delivers planned behavior. Record measured results in the layer that supplies the evidence. Reviewers flag stale claims on the owning pages at each layer’s head, including pages outside the diff.
- At creation, ready-time and review, use `system-design-diagram` when a README architecture diagram or a boundary, store, or data path it depicts changes. In read-only review, independently assess the resulting system even when the diagram is untouched. Use the skill for the Architecture delta section.
- For each PR you are authorized to publish, have a fresh [Goldfish reviewer](../../../apm_modules/zoltanmaric/zaprega/.apm/skills/goldfish/SKILL.md) assess every numbered answer against the current head. A clean code review alone does not establish checklist acceptance. After all answers pass, the lead must post the accepted checklist using [Review findings](#review-findings) without waiting for a separate review request. Respect read-only instructions and branch protections.
- Post sign-off in draft when possible. After independent acceptance and passing draft checks, mark the PR ready on GitHub and verify the draft flag unless asked to keep it in draft. If leaving draft starts the checklist job, use its summary to post sign-off then.
- Before requesting or reporting human review, verify that the posted review covers the current head and answers, the `review-checklist` status passes where configured, and CI passes. Recheck changed work with the reviewer and renew stale sign-off. If blocked, report the missing step and why. Readiness and merge authorization are separate. Push when authorized. Before reporting verification, check which CI jobs ran on the current PR head and their outcomes. Run any relevant omitted check separately and report pending or unavailable checks.
- Once a PR is ready, the implementer owns its CI and review threads. Watch the full current-head check rollup after pushes, reviews and readiness changes. Prefer `gh event listen` over polling when available. Use `--follow` for repeated events. Check the current PR state each time the CLI reports that the stream has connected or reconnected and after each event. Diagnose every red check, including older runs shown beside a passing run of the same name. Fix the cause or rerun after verifying its prerequisite. A lightweight agent may watch while other work continues. Confirm the full rollup before reporting success. Stop watching if the PR becomes draft, merges or closes.
- After a PR merges or closes, clean up its local branch and unused worktree when authorized. Check ownership and recovery first. Preserve uncommitted or local-only work and branches still needed by open PRs; report any cleanup blocked by those conditions. Use the worktree manager's archive operation for managed worktrees.
- When a goldfish reviews a PR touching canonical APM skills (`.apm/skills/`), standing instructions (`.apm/instructions/`), deployed files under `.agents/`, or any `AGENTS.md`, the critic reads applicable skill-authoring instructions and their vendor references before the diff.

## Merge readiness for large changes

For a spec-sized change, including a conditional merge recommendation, run
`python .agents/skills/pull-request/scripts/coverage.py BASE HEAD` with the PR's
immediate base. Use the checkout-specific record it creates. It lists the skill and PR template questions, changed files and owning README
hierarchy. Assess the PR packet against those questions. Map each material decision to the
artifacts the applicable rules govern before considering earlier verdicts.

Assign unsupported questions to fresh implementation reviewers (`.agents/skills/spec/SKILL.md`, engineering handoff)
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

Start each PR description from the template. Preserve each numbered heading and its full visible question when creating or editing the description. Write the implementer's answer beneath the question.

Before independent review, fix defects and unjustified departures you find on the affected path, verify the result, and update your answers. Retain a departure only when you can defend it as the better choice for this change and explain the tradeoff. If the fix needs a decision outside your authority, name that decision and keep the PR in draft.

As reviewer, inspect the affected operation, including inherited code. Challenge missing rules and departures. In an authorized submitted review, use one task-list item per question with its exact numbered heading. Tick only the answers you accept. When the repository runs the checklist action, copy the answer digest and checklist from its job summary into the review. Submit a passing verdict only when all answers are accepted. A request for an Astra (or Astro) review, Astra Goldfish review, or Goldfish review of a specific PR authorizes submitting that verdict on GitHub. Verify the reviewed head and answers before submitting. With the PR author's account, submit a COMMENT review on the reviewed commit. For acceptance include the job summary's acceptance line, digest, and all boxes checked. For blocking concerns put the standalone `Checklist verdict: changes requested` line in the review body and attach each finding as an inline thread in that review, following the anchoring rules below. For a finding about a checklist answer, anchor it where the code or test supplies the evidence. A separate account may also use GitHub’s native Approve or Request changes review.

When a diagram, component boundary, store or data path changes, compare the affected root and component Mermaid diagrams before and after the reviewed change. Give both revisions and the diagram links to delegated reviewers. Ask whether the diagrams match the implementation, including owners, stores and arrow directions.

For pipeline changes, give delegated reviewers the affected Kedro-Viz graphs at the reviewed revision and the baseline when comparing topology. Ask whether the executable graph covers the changed operation. Use the Kedro skill to trace a representative record through its downstream readers, including forks.

Record separate Mermaid and Kedro verdicts when applicable. State whether each check used diagram source, generated graph data or a rendered view, and name any unavailable evidence.

For each test, identify the user-visible failure or invariant it protects.
Question fixtures that duplicate production logic and assertions that only freeze implementation details.
For harness changes, check skill discovery, dependencies and whether instructions expand permissions.

Review primarily as a Google senior principal engineer: judge whether the PR addresses the right problem, then whether it uses the right architecture. Read the surrounding system and its owning design documents before accepting the proposed framing. Challenge a symptom fix when the cause belongs at a different boundary or level.

Start with the resulting tree at the reviewed tip (the cumulative tip for a stack). Start at the affected component’s README. Use its diagram, links and filenames to trace one successful operation and one relevant failure to the public entry points. Check each arrow against the code. Identify who calls whom, what moves, what is stored or read back, and where the failure stops. Flag any step the diagram invents or any owner the reader has to guess. At each ownership boundary, inspect both its children and the files left at their parent. Follow callers into a child when ownership overlaps, a module mixes jobs, or the README leaves the workflow unclear. Stop when the path and owners are clear. Recommend a move or split only when it clarifies a real responsibility. Where a comparable component exists, use its README hierarchy to judge how easily a reader can find the owners. Check consumers, tests, fixtures, generators and stale references before recommending moves or deletions. Distinguish tracked files from ignored local residue.

Then assess interfaces, data flow, domain models, duplicated rules and dependencies. Compare the proposed design with the simplest credible alternative. For library or framework integrations, verify relevant supported APIs in the pinned version before endorsing custom machinery; state the native option or support gap and any behavior tradeoff. Do not favor a small diff when it shoehorns behavior into an awkward architecture; recommend restructuring when it removes the cause or makes responsibilities clearer. Challenge overengineering and excessive defensive programming for this use case:

- What is more complicated or conservative than the actual requirement needs?
- When the change relies on a required input or step, trace one failure to the reported result. Check that the result shows the failure. If the project permits a substitute, verify that its use falls within the agreed exception and is identified in the output.
- Which guards or abstractions exist only for unlikely failures? What supports that likelihood estimate?
- If the failure occurs, how bad is it, and how hard is recovery? Does handling it justify the added complexity, or would a clear failure suffice?

Weigh likelihood, impact and recovery cost together; a claimed “under 1%” probability alone neither justifies nor rules out protection. Ground the verdict in concrete code and consequences.

Give the user the architectural verdict and remaining compromises alongside the merge verdict, including when summarizing a delegated review. Answer each requested design question or identify what was left unassessed. For folder layout, name the paths you would keep, move, combine or remove and explain why. Ground concerns in specific code, explain their practical effect and name a better direction; do not invent objections to fill a checklist. Check whether this is the right unit of review: propose a split for independently understandable changes, and keep changes together when separation would hide their reasoning.

Check whether raw external representations escape their boundary, or internal callers unnecessarily serialize and reconstruct domain objects.

Run Reaper discovery (`.agents/skills/reaper/SKILL.md`, discover) for what the PR makes unnecessary,
including affected material outside its diff. Choose how to handle candidates within
the review's authorization: report findings, implement cleanup in the current PR, or
offer a separate stacked PR using the fission tests. Apply Reaper's execution and
independent-review requirements when implementing cleanup; discovery alone does not
start its standalone workflow.

- For authorized external replies, continue the existing thread with the change and commit.
- Submit accepted checklists for authorized PR publication and verdicts for the named PR review requests above. Otherwise keep findings in chat by default. For other external review comments, first show the proposed comment text and anchors and get approval.
- Post each approved finding as a separate inline review thread on the narrowest relevant changed line, so it can be replied to and resolved independently. If no exact line exists, use the closest relevant changed line. Post a top-level summary only if the user asks.
- Verify published threads attach to valid diff lines at the reviewed head.
- Attribute each posted thread with the agent, model version and reasoning effort. If the runtime does not expose a field, say so instead of guessing.

## Stacks

GitHub-native stacked PRs (public preview since 2026-07): an ordered chain of branches where each PR targets the branch below it and shows reviewers only its own layer's diff.

### Publication and merge

A single PR needs no stack registration. For stacked work, keep every cumulative tip
runnable, fold corrections into their owning layers, and register the chain with
GitHub. Verify the PR stack metadata against the intended trunk, size, and order
before declaring it published. A registration failure leaves a stack unpublished.
When restacking published branches, fetch their tips, preserve recovery refs and
collaborator changes, use expected-SHA leases for manual updates, inspect each
new slice, and rerun its affected checks. Keep the shared trunk intact.

For a requested full-stack merge, prefer one squash commit per layer when the repository accepts squash and the user has no other preference. Use rebase when individual commits must survive. Before an authorized merge, verify the intended PRs and the tested heads. A native
merge includes the selected layer and every open layer below it. Check the installed
`gh stack merge --help` for target selection; a bare number can identify a stack
before it identifies a PR. Use a repository-allowed merge method and respect protections.
Verify the final merge result on GitHub, including queue completion and every
affected PR. Report the blocker if native merging fails.

### Command map (`gh stack`, official extension `github/gh-stack`)

Prerequisite: `gh extension install github/gh-stack` — official, but not bundled with `gh`.
`submit`, `push`, `sync`, and `link` can push branches and create or update remote PRs without an interactive prompt. Verify publication is authorized for the affected branches before running any of them. `merge` changes the trunk and requires an explicit request.

- `init [branches...] [--base <trunk>]` — start a stack, or adopt existing branches listed bottom→top.
- `add <branch>` — new layer on top. Stage named paths before committing.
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

## Contributing from a consumer checkout

The base harness is Zaprega. When a shared skill needs a change, check its owner in `apm.lock.yaml`. Edit the deployed skill in the consumer checkout and try it on the task that exposed the problem. Before reinstalling or updating the dependency, run `apm export-patch`. Apply the retained edits at the base recorded in the patch when preparing the upstream PR. Export uses the pristine locked package cache. Preserve any edits made directly in that cache before restoring the locked source for export. Check every intended edit against the exported patch before updating or reinstalling. A successful export can skip managed skill edits too. Preserve omitted edits separately for manual application upstream. APM reports skipped files; carry intended changes to compiled instructions into their upstream source explicitly.
