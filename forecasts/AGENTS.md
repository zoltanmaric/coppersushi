# Forecast agent guidelines

- Apply the [Copper Sushi forecast design principles](../coppersushi-wiki/forecasting-system-design.md#how-we-apply-these-principles-in-copper-sushi) when designing or reviewing forecast changes. Before making changes, read the [product overview](../coppersushi-wiki/price-forecasting.md), [DE–LU forecast design](../coppersushi-wiki/price-forecasting/germany-luxembourg.md) and [implemented workflow](README.md).
- Preserve exact input and code provenance; keep forecasts reproducible with one command, as defined in the [infrastructure design](../coppersushi-wiki/price-forecasting/forecast-infrastructure.md#promise).
- Before adding a consumer of existing data, trace one record through its producer, store and reader. Identify the missing handoff before choosing a new source or fetch path. Choose storage from required reads and writes. Add complexity only for a demonstrated requirement.
- Define each normalized input table once in Pandera, reuse the shared timing fields, and derive its storage schema and manifest description from that model.
- Enforce the [point-in-time contract](../coppersushi-wiki/price-forecasting/data-sources.md#point-in-time) in training and prediction; reproducibility alone does not prevent future-data leakage.
- Use the [forecast-experiment skill](../.agents/skills/forecast-experiment/SKILL.md) when proposing, running or evaluating forecast experiments, or reviewing their saved records.

- Make Python modules readable from their public entry points downward: put the main workflow first, then public operations, then `_`-prefixed internal helpers. Use names and explicit stages that expose the data path.
- Annotate function parameters and return values, including internal helpers; let obvious local types be inferred. Give public functions concise contract docstrings, including time cutoffs and side effects where relevant. Use named results for multi-part stage outputs. Parse and validate external representations at the boundary; use domain types (such as dates and validated identifiers) inside the computation, not JSON-shaped dictionaries with annotations. Keep fixed choices as constants, not pretend configuration.
