---
name: critical-elements-report
description: Drafts a short daily LinkedIn report from Critical Elements ⚡️, identifying regional day-ahead price splits and the constraints that explain them.
---

Read the delivery day's manifest, metadata and every interval from https://coppersushi.121gigawatts.org using the paths in `coppersushi/frontend/pages/cnec/data/api.ts`. Match interval identities and zone coverage to the published calendar. If required inputs are missing or invalid, identify the affected intervals and reason before reporting any affected result. Carry attribution notes into the assessment and keep unavailable contributions distinct from zero.

For each quarter, rank zones by cleared price and separately by each binding asset’s signed contribution against one common reference, using `coppersushi/frontend/pages/cnec/market/contributions.ts`. Compare magnitudes as well as ranks. Look for price bands, isolated zones and gradual increases across several zones. Where the rankings diverge, check which other constraints offset the asset. Compare membership, spread and duration across consecutive quarters before choosing the day’s stories.

For distinct groups, give their price ranges and compare their equally weighted mean prices and contributions. For a gradient, name the reference zone and quantify the element’s contribution along it. Include cap terms, preserve material offsets and report any material unexplained remainder. Use plain keyboard hyphens (-) for dashes, ranges and negative values, including signed contributions such as -€220/MWh. Read the asset type from the published geometry.

Draft a short post with the delivery date and market timezone. Use Markdown bold for section headings and key figures. Leave a blank line after the main title and between paragraphs. Put each section’s opening paragraph on the next line after its bold heading, using a Markdown hard line break. Put each full, raw map URL at the end of its relevant paragraph. For future delivery, describe the cleared auction prices as applying to the upcoming intervals. Quantify each selected episode, identify its main constraints at a representative quarter, and link that map interval with the relevant constraint selected. Use an individual zone pair when it captures the pattern or when a single zone separates.
