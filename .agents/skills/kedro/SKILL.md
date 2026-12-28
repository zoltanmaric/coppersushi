---
name: kedro
description: Surfaces the Kedro wiki guide during system design and when implementing, reviewing a pull request for, tracing, or visualizing a data pipeline. Applies when the task raises these questions even if nobody names Kedro.
---

# Kedro

Use the `llm-wiki` recall procedure to open `zaprega-wiki/knowledge/kedro/index.md` in Zaprega or its verified dependency copy. Follow the link for the design decision or pipeline change at hand.

Keep each executable workflow graph in the component that owns the workflow. In an explicit registry, make each public name traceable to its factory. Call the factory inline for a single entry or bind the graph once for reuse. Keep a name used only by the registry in the registry. When several callers need the same name, define it in its owning component.

Use the collapsed graph to review the public API. Compose shared operations from the components that own them. When a named pipeline stage has a dedicated factory, use the stage name for its factory and namespace. Keep its name visible across workflows and use the enclosing namespace for the caller’s role. Keep discovery factories named `create_pipeline()`. In review, identify any decision or handoff a reader cannot follow. During implementation, use that evidence to improve the operation and its typed result. Expand the public operation with the same steps its callers execute. Choose detail by the questions a reader needs to answer.

Before implementing a public step, read the function name, input and result types, and output dataset name together. Say what one item or table row represents. Check whether each qualifier describes the domain or only the current data. In rename proposals, identify the callable, namespace, or dataset being renamed. Show which inputs vary a shared operation. Read its collapsed name on its own: can a reader tell what work it may perform?

Trace each public node parameter from configuration through the registered pipeline. Decode serialized values after configuration overrides are applied and pass the domain type to every consumer. Exercise supported defaults and overrides through the real configuration boundary. A type hint alone does not establish the runtime type.

For a product pipeline review, open the product’s graph for the revision under review. Follow the affected operation’s output through its downstream readers, including forks. Give the reviewer the graph link, the dataset and operation names visible there, and one question they can answer by tracing the change. If the view is missing or stale, identify the affected revision and what you could verify from the registered pipeline. Use run-bound evidence for claims about a particular execution.

## Verify public dataset previews

For CI checks of persisted previews, follow “Check saved previews in CI” in the Kedro guide. For a product graph, follow “Reproducible product previews” in the Kedro guide. Rebuild the versioned example from the branch and compare the rendered previews with the publication build for the same source. For a run inspector, start a fresh Viz process bound to the selected run. Inspect the preview for every dataset shown on the collapsed public graph. Trace the example or run through connected datasets. Check sample and full counts separately. Report empty or unavailable previews. Distinguish a dataset with zero records from a preview that failed to load.

In Zaprega, see [why this rule exists](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/sources/rule-provenance.md#kedro-viz-dataset-previews). In a consumer, the same entry is at `apm_modules/zoltanmaric/zaprega/zaprega-wiki/sources/rule-provenance.md#kedro-viz-dataset-previews` in the verified dependency.
