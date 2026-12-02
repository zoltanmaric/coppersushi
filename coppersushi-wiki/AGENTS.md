# Wiki Guidelines

- **codebase-only** — Codebase knowledge only — never personal information. This wiki documents the Copper Sushi codebase and project: its architecture, design decisions, dependencies, domain concepts, and evidence-backed findings. Never file personal information about the user or their personal plans and activities into the wiki, even when they come up in conversation while working on the project. If a conversation mixes both, distill only the codebase-relevant knowledge.

- **agent-owned** — The agent owns this folder. The append-only log chronicles changes in *understanding* (ingests, queries, lints, decisions), never changes in repository state: pages that mirror the code — the implemented dataflow graph — update without log entries, because git is already their chronology.

- **name-mystery** — Never explain the project's name prominently. The mystery is part of the intrigue: no etymology in the README, the wiki index, or the app itself. A discreet note deep in a wiki page is acceptable.

- **page-names** — Name a page so a reader who has forgotten the project knows what it is from the file name alone: the domain's own term for the thing, or a specific noun phrase, never a string of generic words. Rename when a name proves unclear; git keeps the history.

- **relative-time** — No relative time — "today", "currently", "recently", "soon" — anchor it: "as of 2026-09-08" (Wikipedia's [MOS:RELTIME](https://en.wikipedia.org/wiki/Wikipedia:Manual_of_Style/Words_to_watch#Relative_time_references)).

- **term-anchors** — Define a domain term once, under its own `###` heading on the page that owns it, and link that heading from every other page at the term's first use, expansion in the link text. Every heading another page links is one token: the domain's acronym or identifier where it has one (`D2CF`, `GSK`), one short word (`Binding`), or hyphenated words otherwise (`Net-position`, `Fork-refs`); the link uses its exact lowercase text. GitHub resolves a heading's lowercase slug while Obsidian matches its text ignoring case, so this is the one form both accept. A gloss repeated on a second page is a copy that rots.

- **what-is** — Record supported findings and settled decisions. Keep unsolicited agent plans, suggestions and untested proposals out; explicitly requested research records may retain hypotheses and evaluation plans, clearly marked as untested. Link a finding to the passage, data, or decision that supports it. When adding or changing an inference or calculation, check the underlying evidence and explain the step a reader would need to reproduce it. Pages describe what is. Keep history only when it is essential to understanding the present behavior or a decision that still constrains it; git is the archive of what was. `log.md` records changes in understanding, not repository history. Spell out acronyms on first use.

## Sources and maintenance

Follow the [literature rules](literature/AGENTS.md) for literature digests. Prefer updating the existing concept page. Link its digest where the concept uses it, then link the concept page in the answer. If recording is blocked, report the unsaved finding and the blocker.

Cite the original public source, its date or edition and the relevant section. For online posts, give the author, date and direct link, and attribute opinions and claims. Follow the root `information-home` rule for README and spec responsibilities.

Use `## [YYYY-MM-DD] ingest | Topic` in the log, substituting `query`, `lint` or `decision` as appropriate. Link the owning page.

When maintaining the wiki, check stale claims, contradictions, missing sources, duplicate facts and orphan pages. Resolve findings against evidence and keep suggested investigations in chat. Read [the LLM wiki pattern](karpathy-llm-wiki.md) before changing the schema. Keep any existing `raw/` sources immutable.
