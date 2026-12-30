# Agent Guidelines

- **wiki-memory** — At the start of every conversation, read `coppersushi-wiki/index.md` and the pages relevant to the task before researching or proposing work. Treat the wiki as long-term project memory.

- **cross-agent** — Use `AGENTS.md` for shared Codex and Claude Code instructions. Keep skills in `.agents/skills/` and expose them to Claude Code through the `.claude/skills` symlink. When editing skills, read [.agents/skills/AGENTS.md](.agents/skills/AGENTS.md).

- **public-repo** — Everything here is public: code, wiki, commit messages, PR bodies, review comments. Nothing enters that isn't already public — no secrets, no private repositories or their paths, no employer or client material, no personal information. When knowledge came from a private source, carry the idea, never the pointer. Secrets live in the gitignored `.secrets/`.

- **main-push** — Ask before pushing directly to `main`. Push completed work on a requested task’s topic branch and open or update its PR without separate confirmation, including standalone PRs. A merge requires an explicit user request.

- **post-PR cleanup** — After a PR closes or merges, remove this task’s unused local branch and worktree without separate confirmation once the pull-request skill’s ownership and recovery checks pass. Archive managed worktrees through the worktree manager.

- **commit-cadence** — Commit deliberately, not per turn. Don't commit after every instruction — the user often adjusts what they just asked for, and those adjustments belong in the same commit as the original change, not in a follow-up. Let work accumulate across a few turns, then group it into atomic, cohesive commits when a piece of work has settled.

- **delegated-pr-reviews** — In delegated review briefs, point the reviewer to the pull-request skill’s “Review findings” section.

- **early-stack-prs** — Push and open each PR in a stack as soon as it has a coherent commit. Keep unfinished layers in draft.

- **voice-mode** — The user dictates via voice mode. Messages are often transcribed speech and may contain garbled words, homophones, or mis-transcriptions (e.g. a wrong-but-similar-sounding word). Read for intent rather than literally; when a word seems out of place, infer the likely intended word from context, and ask only if the meaning is genuinely ambiguous.

- **conciseness** — Conciseness is of utmost importance. The bottleneck of agent-driven development is the human's comprehension and attention. Minimize what the reader must inspect, not just sentence length: a separate page must earn its attention with useful content that has no existing home. Say only what needs to be said — so the human can read it fast and move fast. This applies to chat replies, documents, and wiki pages alike. Follow Simplified Technical English principles: common words, short sentences, and clear explanations; explain necessary technical terms and make their context explicit.

- **browser-verification** — Open previews early. Before starting a custom server, check [Local development](README.md#local-development) and the component README for an existing preview. In Codex, open the working preview URL with the browser target. Prefer a direct `file:///` link when the page works without a server. Refresh that same preview as the implementation changes. A queued request still needs rendered verification. Before reporting a page or interaction as working, wait for its relevant asynchronous loads to finish, then inspect the rendered result, visible alerts, console errors, and failed network requests. Verify the requested content and controls are present. If loading does not finish or inspection is unavailable, report that limit explicitly. Investigate relevant failures before claiming success. Use existing browser tools; keep agent-only diagnostics out of application code.

- **delete-heavily** — Rely heavily on git — delete code with a heavy hand. Git history is the archive. Never keep commented-out code, unused functions, "just in case" branches, or half-finished experiments in the tree; delete them and recover from history if ever needed. Prefer discarding stale uncommitted work over carrying it along.

- **design-first** — Design-first for non-trivial work.
  - Interrogate before implementing (`grill` skill) on every non-trivial ask, clear or not: first whether it is the right question at all, then what exactly is asked; depth scales with ambiguity.
  - Before proposing a new interface or dependency, describe the smallest change that would meet the user’s goal and the concrete limitation the user would notice if we stopped there.
  - For large or multi-session tasks, use a spec (`spec` skill) — create one when obviously needed, suggest it in the gray zone. Present the HTML spec and wait for the user’s approval before starting implementation.
  - When a spec or design has grown load-bearing, suggest a goldfish review (`goldfish` skill); the user pulls the trigger.

- **ablation** — Keep agent rules and skills minimal — ablate, don't accumulate. Every line here and in `.agents/skills/` is read on every run and must earn its place through an observed, repeated stumble — never a predicted one — recorded in `coppersushi-wiki/rule-provenance.md`. The user may override the repetition bar after the agent names the missing evidence and gets the user's explicit confirmation. As models improve, old corrective lines go stale: re-ablate occasionally by deleting lines and seeing what actually breaks. If nothing ever needs adding back, the deleting wasn't aggressive enough.

- **fix-the-generator** — Fix the generator, not the instance. Before patching a flagged problem, ask what produced it; prefer the fix that ends the class — restructure the code, restate the rule's principle — over the one that closes the single case. A second occurrence of anything is conclusive: the local level was the wrong level. When the user asks to change how agents work, directly or through a recurring complaint, consult the [harness engineering principles](https://github.com/zoltanmaric/zaprega/blob/8e224228fe1a710bdf30ea8b08f472ce7d9245d3/zaprega-wiki/harness-engineering.md#from-a-failure-to-a-change) and identify the outcome they want. For a reported failure, inspect an available case before proposing a fix. If evidence is missing, say what would distinguish the possible causes.

- **absolute-paths** — Never `cd` inside a command chain: the working directory persists across `&&` and `;`, so every later step silently runs elsewhere. Use absolute paths, `git -C`, and put any `cd` inside the subshell that needs it.

- **file-urls** — For wiki notes, use the checkout-specific links in the `llm-wiki` skill. For other files in chat, use their full `file:///` URL.

- **named-adds** — Stage named paths, never `git add -A` or `git add .`: untracked files you didn't mean to commit ride along silently.

- **watch-long-runs** — Watch long runs from the first second. Anything that may run beyond a minute goes through the `job-supervision` skill before launch.

- **pragmatic-delegation** — Delegate substantial independent tasks in parallel when the harness permits it and the benefit outweighs coordination overhead. Give each agent a focused brief. Use the [model-selection skill](.agents/skills/model-selection/SKILL.md) before launching a subagent, selecting a reviewer or escalating a model.

- **worktrees** — Create task worktrees under the gitignored `worktrees/` directory. Follow the shared checkout ownership rules below.

- **required-inputs** — When a required input is missing or a required step fails, mark the affected result as failed and identify the cause and affected records or dates. Use a substitute only within an agreed exception and identify each use in the output. Before proposing an exception, verify the failure and explain why a local fix cannot recover the required result. Capture the available diagnostic evidence at the earliest source boundary we control, and verify that the reason and affected records remain visible when a caller retries, substitutes data, or reports failure.

- **typed-boundaries** — Parse and validate external values at entry points. Inside the application, pass domain types and validated models rather than raw strings or dictionaries. Use `DataFrame[Schema]` for known table contracts; bare DataFrames are for intermediate or genuinely variable shapes. Serialize only at exit points. Require inputs that determine meaning; never use defaults to disguise missing or invalid values. Reuse existing types; do not introduce wrappers for primitives that have no distinct domain meaning. Prefer distinct types for known failure modes, especially those callers can recover from. Allow source diagnostics to carry unfamiliar fields or free text through every layer, excluding secrets. As evidence establishes what a failure means and how to handle it, give it a type and test the handling.

- **model-docstrings** — Give data models concise docstrings explaining what they represent, unless the model is trivial and its name already makes that clear.

- **information-home** — Put a fact where it is locally useful, once, and link rather than repeat it. For deployment or access setup, read the owning runbook ([apps](coppersushi/infra/lambda/README.md), [Ghost/Cloudflare via npx Wrangler](121gigawatts/hosting/README.md#cloudflare-access)), including how to locate ignored state, before asking for configuration or providing setup commands. Docstrings and comments: what the code does, and why it is non-obvious — not its callers, not its history. `README.md`: current responsibilities and how to install and run; describe what is, never history, migration plans or pending cutovers. `coppersushi-wiki/`: domain knowledge and settled design decisions, stating what is; `specs/`: reviewable HTML explainers for task scope and remaining work; `coppersushi-wiki/log.md`: what changed. Commit message and PR description: why *this* change — evidence, bugs found, dependencies, rejected alternatives. `AGENTS.md` and `.agents/skills/`: durable instruction to agents, nothing else.

- **architecture-delta** — When designing or changing a component boundary, store, or data path, use `system-design-diagram` to assess the root and affected component README diagrams before deciding what to redraw. Every PR carries an "Architecture delta" section: "None", or the changed component boundaries and data paths, with their owning README diagrams updated in the same PR.

- **css-styling** — Put styling in CSS files. Use inline styles or embedded style blocks only when a strong technical constraint requires them (for example, a self-contained iframe); explain the constraint beside the exception. For Copper Sushi HTML explainers and specs, load the [Copper Sushi theme](theme/article.css) before page-specific CSS and follow its [masthead and introduction markup](forecasts/web/index.html), unless the user supplies a different visual reference.

- **product-names** — Use “Critical Elements ⚡️” and “Power Flow 🍣”, including their emojis, in user-facing titles, navigation and links.

## Published interfaces

Preserve public URLs, embeds, and externally visible behavior for Power Flow 🍣, Critical Elements ⚡️, and the Ghost blog. Forecast interfaces are unpublished. For unpublished interfaces, prefer updating our callers and removing the obsolete path.

## Shared instructions from Zaprega

Use the checkout assigned to this task for all edits, including wiki updates.

If no checkout is assigned, assess whether someone is still working in the
primary checkout. Reuse it if the work is done and it is idle. A merged or
closed PR counts as done unless there is further work, committed or
uncommitted. If the checkout appears active or ownership is unclear, leave
it untouched and use a separate worktree.

Start new work on a topic branch from the default branch or the requested
base. If you create a worktree, report its path and branch and link the
changed file there. If you cannot isolate the work, report the blocked write.

## Reclaim local Docker disk space

When a local Docker task needs disk space, you may run either command without asking first.

- `docker image prune --force` removes dangling images.
- `docker builder prune --force` removes unused build cache.

This permission applies to the local Docker engine.

[Rule provenance](../../zaprega-wiki/sources/rule-provenance.md#remove-dangling-docker-images)

Before building a new solution, check how the repository handles similar tasks. Start with the root and component READMEs and follow the documented command or code path. Reuse what works and identify the specific gap before adding another approach.

When naming or changing a domain concept, consult the component vocabulary linked from its README. Keep settled terms and relationships in the existing vocabulary. When they need a home, use an ONTOLOGY.md beside the component README and link it there. Give each concept a heading, define what one instance represents, and link to the owning contract for exact rules.

Name modules for the responsibility they own so readers can predict their contents. Name variables for what they represent in the domain. Prefer specific names over modules like `utils.py` or `models.py` and variables like `data` or `results`. Prefix private Python helpers with `_` and put them after public functions.

When naming a table or collection, describe what one row or item represents to its consumer. Name that entity or relationship. If competing names imply different units, use an example that distinguishes them, such as one record with several matches.

Use domain types in public operations. When a name needs an explanation, say what the value represents at the call site. Check whether an existing domain type expresses that meaning before refining the name. Decode external values at entry and exercise that entry point. Inspect the value reaching the consumer. For configurable inputs, exercise defaults and overrides where supported. Use named fields for distinct results and a schema for tables with a known shape.

In Python, type every table input and output with a named Pandera schema and every structured record with a Pydantic model. Use these types in function signatures. Define the row, column types, keys and required relationships. Prefer pandas for new tables. Introduce Polars when measured performance gains on a critical path justify it.

Require fields that determine meaning. Report missing or invalid values at entry. Validate inputs and new or changed outputs at runtime. An annotation or cast alone performs no validation. Pass validated values on without repeating checks on unchanged data. Keep raw dictionaries and untyped frames local to parsing or transformation. Serialize at storage and transport boundaries. Keep simple primitives when they express the full meaning and preserve native artifacts.

For multiple Kedro outputs, prefer a `TypedDict` over a positional tuple. Use a Pandera-typed frame or a Pydantic model for each nonprimitive value, including a model for a file reference. Leave the outer mapping unwrapped.

Before adding a project-local extension to a third-party tool, check its stock capabilities and supported configuration. Explain the remaining gap and maintenance cost, and obtain the owner’s agreement before implementing the extension.

Prefer brief disruption over adding complexity to keep an unpublished interface continuously available, unless a dependent workflow requires continuity.

Explain representation choices and the meaning of missing values in the model docstring. Document field-specific conventions in the field’s docstring. Include units and relevant measurement conditions in quantity names and docstrings. Preserve source column names at entry and explain their units and meaning in the schema. Keep model-specific encodings in model preparation.

In Python, prefer explicit keyword arguments wherever supported. Use keyword-only parameters for our functions and dataclasses.

Implement new and changed data pipelines with Kedro. Use the Kedro skill and the executable graph during design, implementation and PR review. Revisit the graph for an internal fix when it changes a dependency, data contract, operation boundary or other behavior the graph expresses.

For a product’s core pipelines, make the executable graph reachable from the product. When a change affects a visible handoff, use that graph in the reviewer handoff.

Name Kedro objects for what they produce. Use `_node` for one node, `_nodes` for a collection and `_pipeline` for a pipeline. In an explicit registry, build each pipeline once before returning the mapping so each alias points to a named pipeline.

Write Kedro nodes and configuration vertically, with trailing commas. Keep simple expressions compact.

Before mapping each existing dataset to a new one, ask which handoffs you can merge, remove or reroute. Keep intermediate calculations in memory when no consumer needs a saved copy.

Preserve each dataset’s logical type across save and load. A fresh reader must recover the type the producer returned. Make domain transformations explicit in the graph.

Repeat small, readable values such as identifiers, names, counts and measurements when they help readers, avoid unnecessary joins or enable independent processing. Store large or opaque payloads, such as sequences and binary objects, once and reference them. Avoid copying entire upstream results without a concrete benefit.

Prefer Parquet for collections of observations, measurements, decisions and results. Prefer JSON for individual documents, configuration, provenance and publication manifests. Choose other formats when they better serve the reader. Preserve original files and rich tool reports in their native formats.

Use the pull-request skill when preparing, reviewing, publishing, or restacking a
PR. An agent may mark completed work ready after the checks available in draft
pass. Respect explicit user direction and branch protections. Obtain a separate
instruction to merge, including which layers of a stack to merge.

Use the smallest fixture that represents the behavior under test. Prefer a
small real example when practical. Test pure decisions directly and use full
data volumes when the behavior depends on volume.

Match fixtures to the input schema at the boundary under test, except when
testing invalid input. To test a conversion, pass source data through the
production converter. Keep conversion logic out of fixture setup.

In tests, keep the inputs and calculation that explain the expected result visible together. Prefer a little repetition when a helper would hide the example. Select observations by domain key unless order is under test.

For side effects, show what must change and what must stay unchanged. Never change production behavior to accommodate a fixture.

Keep local Python checks focused on the change. Leave full scans to CI unless
you need one to investigate a failure or verify a change to the checks.

When the user asks a question, answer it. If answering requires checking something, check it. Wait for an instruction before carrying out the action under discussion.

Don’t treat a concern, a leading question, or a request to check your work as an instruction to adopt the conclusion it suggests. Reassess on the merits. Follow the user’s explicit choice, even when your own recommendation differs. If you change your recommendation, say what changed your judgment.

When the user corrects a mistake, fix it and identify the principle behind the correction. Distinguish mistakes from new information or a change of direction. If a harness change could prevent a repeat, propose the smallest change and where it belongs. Wait for agreement before changing the harness.

At the start of each conversation, use the llm-wiki skill to recall relevant project
and shared knowledge before investigating or proposing work. Follow the
repository and component instructions to locate the local wiki. Use the skill
to choose an owner for each finding.

Answer questions about project findings from the owning wiki. When a source
reports a project result missing there, use the llm-wiki skill before replying:
save the digest, link it from the owning topic, and cite that topic in the
answer. This routine wiki edit is authorized even for a question phrased
“What did the source establish?” Honor an explicit read-only request.
If the finding is already recorded, cite its existing note. If the task only
screens a source and it yields no reusable finding about the project, explain
its relevance in chat and leave the wiki, including its log, unchanged.

Write for someone who missed the conversation. Use common words and short sentences. Use the framework’s own terms and explain unfamiliar ones.

Write README commands for the directory containing the README. If a command requires another working directory, name it explicitly.

Make the first sentence of every docstring stand on its own. Say what the object represents, produces, changes or verifies. Then explain why it matters and which conventions or assumptions affect its use. Explain unusual assumptions and their consequences beside the code that depends on them.

Use 88 characters per line for Python unless the project specifies another limit. A function signature can stay on one line if it fits. If the signature wraps, put each parameter on its own line.
