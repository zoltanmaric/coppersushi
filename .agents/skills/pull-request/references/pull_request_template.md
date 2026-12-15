## What changed

<!-- Describe the problem and resulting behavior. -->

## Architecture delta

<!-- Explain changed component boundaries or data paths and update their owning diagrams. Use the system-design-diagram skill's generator to include before/after README diagrams against this PR's immediate base. Write "None" if architecture is unchanged. -->

None

## Unusually complex changes requiring reviewer attention

<!-- Ask before retaining unusually complex changes:
- Is there a simpler way to do this, including a supported library/framework feature?
- Does the requirement justify the complexity it introduces?
- Would relaxing or deleting the requirement produce a simpler, cleaner, more coherent system?
Simplify first where appropriate. For retained complexity, identify the code, explain the requirement and tradeoff, and give reviewers the simpler alternative to consider. Recommend requirement changes explicitly; do not silently drop agreed behavior. Write "None" when nothing needs special attention.
-->

None

## Validation

<!-- Record the checks on the reviewed revision and remaining limits. -->

## Implementer’s review

**Would you ship the result described by each answer?** Fix anything you would ask another implementer to change. Record the evidence for the result you chose.

Keep each question visible and write your answer beneath it. If one does not apply, say why in one line. Complete the harness attestation last.

### 1. Fission and ownership

> Should this pull request be fissioned? Does any part belong upstream in Zaprega, including principles, instructions, skills, tooling or reusable implementation? What should remain local, and why?

### 2. Harness attestation

> Which applicable rules and principles did you check, and where did you depart from them?

I reviewed the rules and design principles that apply to this PR and recorded the outcome for each below.

| Applicable rule or principle and source | What I checked | Outcome |
| --- | --- | --- |
| | | |

Use one row per applicable rule or principle. Give “No departure”, or identify the departure, its location, and what compliance would have cost. Mark an incomplete check “Unverified” and explain why. Refer to another numbered answer where it supplies the evidence.

### 3. Review scope

> Which affected operation did you inspect from entry point to result and consumers? What did you find along that path, including inherited code? Explain each known defect you left in place.

### 4. Dictionaries and mappings

> Does any affected public parameter, return value, or model field expose a mapping, including through an alias? For each use, who chooses the keys? Why would named fields or a domain model be a worse design?

### 5. Plain strings

> Do any of those public contracts use plain strings? For each distinct use, why would a richer type be worse? Identify any caller that already holds the domain value and converts it back to text.

### 6. Tables without schemas

> Do any of those public contracts expose a DataFrame without a declared schema? For each one, what varies and what valid use would a schema prevent or complicate?

### 7. External inputs

> Where does each raw external input become a validated domain value? Name the adapter, the type it hands off, and the first internal operation that uses it. Explain any delay in decoding.

### 8. Kedro-Viz and previews

> Which affected pipelines did you open in Kedro-Viz? Give the local command to reproduce each view from this checkout. Could you follow the operation from inputs to result? Did you inspect a faithful preview for every dataset type in each pipeline? Identify missing previews and stand-ins. Prefer an actual example and explain any redistribution restriction.

### 9. Backward compatibility

> Which published interface in the root AGENTS.md section “Published interfaces” does the operation reach? What public behavior did you check? If the section is absent, identify any known external commitment. Why would updating our callers and removing anything retained solely for an unpublished interface be worse? If an internal format version increases, what requires a new version instead of migrating its users and retiring the old format?

### 10. Reaping

> Have we reaped what we touched? Use the Reaper skill’s discovery step on the affected operation. What became unnecessary, and what did you remove or keep? If nothing qualified, say what you checked.
