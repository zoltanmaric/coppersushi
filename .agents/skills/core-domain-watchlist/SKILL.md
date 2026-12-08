---
name: core-domain-watchlist
description: Drafts a pre-auction Critical Elements ⚡️ report after JAO publishes the final Core day-ahead domain, shortlisting physical elements and Polish allocation caps that could bind by delivery hour.
---

Run `python3 .agents/skills/core-domain-watchlist/scripts/watchlist.py YYYY-MM-DD` from the repository root. Save the JSON with the draft so the calls can be scored after clearing. Use `--hours 7 12 17 20` for a sampled report. Use the trailing 7 and 30 delivery days at the same local hour. Quote each window’s median, percentage difference and matching/retrieved count. Follow the repository’s job-supervision procedure for bulk reads.

Format the title as a single bold line. Write body paragraphs with selective bold on asset names, directions and key figures. Skip Markdown headings and tables. Lead with the delivery date, local market time and the constraint most likely to bind. Use a neutral third-person voice. Pick a few hours where the evidence changes. Give the monitored asset, direction, limiting contingency, published remaining available margin (RAM, MW), and the number of comparable historical market intervals in which that asset and direction bound. Identify each line or transformer and its country. Put country codes directly after the endpoint names and the circuit identifier after the pair, for example Maasbracht (NL) - Oberzier (DE) white circuit. State the forecast limiting direction in words using the published endpoint order for DIRECT and the reverse for OPPOSITE. If type or endpoints are missing, report the gap. Combine duplicate contingencies only for the historical asset-frequency count.

Compare today’s RAM with the median for the same presolved element, direction, contingency and local clock hour. Include historical domains where it cleared without binding. Give the percentage below median and matching/retrieved sample count. Treat a single match as one observation. Distinguish a changed contingency or missing domain from evidence of unusually low RAM.

Report Poland’s separate import and export limits at the relevant quarters. A zero allowance matters if the auction wants to trade in that direction. Use verified historical cap attribution for claims about binding frequency. Keep virtual-hub interface bounds out of the physical shortlist.

Describe picks as pre-auction judgments. Frequency and RAM alone cannot determine flows or clearing prices. Cite the published input windows and identify failed hours. If the final domain is unavailable, report the gap. After clearing, use the critical-elements-report skill for the observed outcome.
