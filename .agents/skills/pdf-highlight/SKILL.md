---
name: pdf-highlight
description: Creates shareable PDF links that open a specific page and highlight a quoted passage in Chrome and Firefox, including text across line breaks.
---

# Link to a PDF passage

Use a direct PDF URL the recipient can open. For a local-only copy, give
the title and page and explain that the recipient needs access to the file.

Count pages from 1, including covers. Pick a distinctive contiguous passage
without straight double quotes (Firefox strips them). Run from this skill’s directory:

```sh
python3 scripts/pdf_highlight.py "$url" "$page" "$passage"
```

Open the link in both viewers when available. Wait for search to finish.
Check the full highlight across any line breaks. If only the page opens,
try a shorter distinctive span and disclose any shortened selection.
Report failed and unverified highlights separately. Include the page in the link label.
