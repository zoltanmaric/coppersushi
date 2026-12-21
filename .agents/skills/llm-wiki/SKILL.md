---
name: llm-wiki
description: Handles wiki questions, source ingestion, revisits, reviews and maintenance. Recalls project knowledge and automatically records durable findings and settled decisions during ordinary work.
---

# LLM wiki

**Every index entry should give an agent enough information to decide whether to open the document.**

Describe the questions the page answers, including distinct secondary topics
and key findings or decisions. Say what sets it apart from related pages.
Preserve distinctive search terms when rewriting. Add keywords only when
aliases or identifiers help readers find the page. Aim for 20–40 words,
allowing more when needed. Use descriptive headings and link directly to a
section when it helps readers find the evidence.

## Obsidian vault

Keep the primary project wiki in a top-level folder named `<repo-name>-wiki`. Use
the repository name across clones and worktrees. Open that folder as an
Obsidian vault so the vault switcher identifies the project. A repository can also have component wikis. Follow the owning component’s
routing instructions and use its index and log for its findings. Preserve
each wiki’s location and history when adopting the shared workflow.

In chat, give one link to the note in the checkout you are citing. For the
primary checkout’s vault, use an [Obsidian open URI](https://help.obsidian.md/uri)
with the percent-encoded absolute note path as its `path` parameter. For a
linked worktree, use a local file link to its absolute note path. If the user
already opened that worktree’s vault in Obsidian, its exact path works in an
Obsidian URI too. The checkout location determines the link even on a PR branch.
Within a vault, use relative Markdown links between files.

## Recall

Read the repository's wiki instructions and the owning vault’s `index.md`.
In Zaprega itself, read its own vault once. In a consumer, verify the
installed revision **before reading or searching shared pages**. From the
current checkout’s Git root, compare `resolved_commit` in
`apm_modules/zoltanmaric/zaprega/.apm-pin` with `resolved_commit` for
`zoltanmaric/zaprega` in this checkout’s `apm.lock.yaml`. The ignored
dependency can survive a branch switch or be missing in a new worktree.

Use the installed shared wiki only when both commits are present and match.
If the pin is missing, unreadable or mismatched and shared evidence is needed,
run `apm install --frozen` from this checkout when installation is available,
the lock identifies Zaprega and writes are authorized. Recheck the two commits
after installation. If you cannot establish a match, leave the shared copy
unused, answer from verified sources and identify any shared evidence you
could not verify. Respect read-only requests.

Read the verified shared index at
`apm_modules/zoltanmaric/zaprega/zaprega-wiki/index.md`. When looking up a
topic, search both directories locally. Explicitly include the ignored
dependency, for example with `rg --no-ignore -n -e 'search term' -- <owning-vault> apm_modules/zoltanmaric/zaprega/zaprega-wiki`.
Distinguish shared guidance from local decisions or exceptions.

In a consumer note or chat reply, cite a shared page using
`https://github.com/zoltanmaric/zaprega/blob/<resolved_commit>/zaprega-wiki/<page>`
with the Zaprega dependency’s revision from this checkout's `apm.lock.yaml`.
For each local source cited alongside a shared one, use a relative link inside
a consumer note and a checkout-specific link in the reply: an Obsidian
`open?path=` URI for the primary vault or an absolute file link in a linked
worktree (an explicitly opened worktree vault can also use its Obsidian URI).
Treat the installed shared vault as read-only.
Verify claims against the original sources when the answer depends on their accuracy or date.

## Record

Only when asked to ingest a source, revisit it or review an ingestion, follow
[the ingestion guide](references/ingestion.md) alongside the rules below.

Choose an owner for each finding. A finding that applies to another project
using the same tool belongs in Zaprega. Check for an existing shared note
before creating a digest. Link to it or record new shared evidence in an
authorized Zaprega checkout. Keep the project's workflow, decision, or
exception in its own wiki and link the shared explanation. Report where
each finding went and flag shared findings that still need a Zaprega change.

Organize findings around questions readers ask. Give a concept its own
page when readers can retrieve, cite or extend it independently. Keep the
context needed to answer one question together. Link related concepts
where one changes how to interpret or use another. Check that a reader
can follow a real question from the index to the answer and its evidence.

For new Zaprega topics, read `zaprega-wiki/knowledge/AGENTS.md` in the
Zaprega checkout receiving the edit. Follow the owning wiki's local layout
for consumer findings.

For a question about a project result, finish with the wiki citation. If
the raw source is the only place that records the result, ingest it first.
Apply the checkout ownership rule before writing.

Before finishing work that establishes or corrects a durable fact, lesson or
settled decision, update its owning page without waiting for a request.
Keep ideas discussed as possible follow-ups in chat, including the discussion
of why they were deferred. If the user
adopts a suggestion, record the decision. If they explicitly ask to save an
idea for investigation, label it as a proposal or untested hypothesis.

For a new wiki, create the first topic, link and describe it in
`index.md` and start `log.md` with the dated change in understanding.
Leave the wiki alone when the work adds no knowledge.

When a source adds durable knowledge to its owning wiki, create or update its digest.
In the digest, describe only the inspected source, its evidence and the
limits of the observation. In the owning topic, link the digest where you
use the finding. Before reporting a source-based update, follow that link
and check that the digest identifies the original source. A passing citation or a relevance check that yields no reusable project
knowledge belongs in chat. Leave the vault unchanged in that case. When a
source does earn a digest and the owning topic is missing, create the topic.

Cite the source near the claim with its revision, date or relevant section.
State what you inspected and any access limits. Distinguish the source's
observations from project decisions and inferences. Explain unresolved
disagreements. Keep original evidence intact.

Follow the consumer's rules for disclosure, transfers between projects and
the scope of its wiki. Keep each finding in one place. Link and describe each
new topic or digest in its owning index in the same edit. When a page changes
materially, revisit its entry and update it if the reasons to open it have changed.
Append a dated log entry linking the finding in the existing log format. Check links and report where the result was saved or
what prevented recording it.

## Maintain

Check every wiki and nested index in scope. Compare entries with their pages
and the previous wording. Repair missing links, stale descriptions and
omitted subjects. Trace claims to evidence and reconcile conflicting material.
Preserve uncertainty when the available evidence cannot settle a question.
