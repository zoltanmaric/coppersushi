---
name: kedro
description: Surfaces the Kedro wiki guide during system design and when implementing, reviewing a pull request for, tracing, or visualizing a data pipeline. Applies when the task raises these questions even if nobody names Kedro.
---

# Kedro

Use the `llm-wiki` recall procedure to open `zaprega-wiki/knowledge/kedro/index.md` in Zaprega or its verified dependency copy. Follow the link for the design decision or pipeline change at hand.

Trace each public node parameter from configuration through the registered pipeline. Decode serialized values after configuration overrides are applied and pass the domain type to every consumer. Verify the default and an override through the real configuration boundary. A type hint alone does not establish the runtime type.
