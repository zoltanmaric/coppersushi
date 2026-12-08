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

Answer all eight questions for the resulting operation. If one does not apply, say why in one line. Complete the first answer last.

### 1. Harness attestation

I reviewed the rules and design principles that apply to this PR and recorded the outcome for each below.

| Applicable rule or principle and source | What I checked | Outcome |
| --- | --- | --- |
| | | |

Use one row per applicable rule or principle. Give “No departure”, or identify the departure, its location, and what compliance would have cost. Mark an incomplete check “Unverified” and explain why. Refer to another numbered answer where it supplies the evidence.

### 2. Review scope

Which affected operation did you inspect from entry point to result and consumers? What did you find along that path, including inherited code? Explain each known defect you left in place.

### 3. Dictionaries and mappings

Does any affected public parameter, return value, or model field expose a mapping, including through an alias? For each use, who chooses the keys? Why would named fields or a domain model be a worse design?

### 4. Plain strings

Do any of those public contracts use plain strings? For each distinct use, why would a richer type be worse? Identify any caller that already holds the domain value and converts it back to text.

### 5. Tables without schemas

Do any of those public contracts expose a DataFrame without a declared schema? For each one, what varies and what valid use would a schema prevent or complicate?

### 6. External inputs

Where does each raw external input become a validated domain value? Name the adapter, the type it hands off, and the first internal operation that uses it. Explain any delay in decoding.

### 7. Kedro-Viz and previews

Which affected pipelines did you open in Kedro-Viz? Give the local command to reproduce each view from this checkout. Could you follow the operation from inputs to result? Did you inspect a faithful preview for every dataset type in each pipeline? Identify missing previews and stand-ins. Prefer an actual example and explain any redistribution restriction.

### 8. Backward compatibility

What did you keep solely for compatibility, and who needs it? For unpublished interfaces, including forecasts, why would updating our callers and removing the old path be worse? For Power Flow 🍣, Critical Elements ⚡️, or the Ghost blog, identify the affected public URL, embed, or behavior you checked and what you observed.

<!-- Reviewer: copy these boxes into your own submitted review. Examine the affected work,
challenge omissions and exceptions, and tick each answer you independently accept.
- [ ] 1. Harness attestation
- [ ] 2. Review scope
- [ ] 3. Dictionaries and mappings
- [ ] 4. Plain strings
- [ ] 5. Tables without schemas
- [ ] 6. External inputs
- [ ] 7. Kedro-Viz and previews
- [ ] 8. Backward compatibility
-->
