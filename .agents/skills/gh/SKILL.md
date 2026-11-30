---
name: gh
description: Diagnose GitHub CLI hiccups caused by Codex sandbox constraints; not a general GitHub workflow.
---

Check `gh auth status` and a read-only request to the intended repository or PR. If an access failure could be due to sandbox networking, retry through the permitted network-access path. Report the remaining failure before asking the user to change credentials.
