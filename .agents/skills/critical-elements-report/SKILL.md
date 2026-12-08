---
name: critical-elements-report
description: Drafts a short daily LinkedIn report from Critical Elements ⚡️, identifying regional day-ahead price splits and the constraints that explain them.
---

Run `python3 .agents/skills/critical-elements-report/scripts/evidence.py YYYY-MM-DD --reference DE` and save its JSON output for analysis. Use a different reference when it makes a story clearer. The script reads the published calendar and returns price rankings, neighboring price gaps, signed contribution rankings, attribution notes and map URLs. Prices and contributions are in €/MWh. A failed interval carries its label and reason and makes the command exit nonzero. Null contributions are unavailable.

Compare magnitudes as well as ranks. Look for price bands, isolated zones and gradual increases across several zones. Where the rankings diverge, check which other constraints offset the asset. Compare membership, spread and duration across consecutive quarters before choosing the day’s stories.

For distinct groups, give their price ranges and compare their equally weighted mean prices and contributions. For a gradient, name the reference zone and quantify the element’s contribution along it. Include cap terms, preserve material offsets and report any material unexplained remainder. Use plain keyboard hyphens (-) for dashes, ranges and negative values, including signed contributions such as -€220/MWh. Read the asset type from the published geometry.

Draft a short post with the delivery date and market timezone. Use Markdown bold for section headings and key figures. Leave a blank line after the main title and between paragraphs. Put each section’s opening paragraph on the next line after its bold heading, using a Markdown hard line break. Put each full, raw map URL at the end of its relevant paragraph. For future delivery, describe the cleared auction prices as applying to the upcoming intervals. Quantify each selected episode, identify its main constraints at a representative quarter, and link that map interval with the relevant constraint selected. Use an individual zone pair when it captures the pattern or when a single zone separates.
