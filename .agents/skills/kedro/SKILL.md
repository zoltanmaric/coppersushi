---
name: kedro
description: Design, implement, debug and review data pipelines with Kedro. Use for workflow boundaries, dataset storage, run tracing and Kedro-Viz previews, even when the request does not name Kedro.
---

# Kedro

Use `llm-wiki` recall to open the [Kedro guide](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/index.md).
In a consuming repository, verify the installed Zaprega pin before using the guide.
Follow the links below for the decision at hand.

## Design the executable graph

Start with what callers run together. Compose related nodes in a pipeline.
Use tags for overlapping selections, namespaces for hierarchy or reuse, and
Viz layers to show dataset stages. [Choosing a grouping](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/pipelines.md#how-to-design-a-kedro-project)

Keep each graph with its owning component. In an explicit registry, build
each pipeline once and map aliases to the named pipeline. Keep registry-only
names there and shared names in the owning component. Keep discovery factories
named `create_pipeline()`. [Registration and discovery](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/pipelines.md#organising-public-pipelines)

Read the collapsed graph as a public API. Name a dedicated stage factory and
namespace after the stage. Preserve that name across workflows and show the
caller’s role in the enclosing namespace. Expand the operation and check that
callers execute the steps shown. Make hidden decisions visible when a reader
needs to follow them. [Sharing graphs](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/pipelines.md#sharing-functions-and-composing-graphs)

Read the function name, input and result types and output dataset name together.
Say what one item or row represents. Check that qualifiers hold beyond today’s
data. Show which inputs change a shared operation’s behavior. When proposing
a rename, specify the callable, namespace or dataset.
[Naming a public step](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/pipelines.md#naming-a-public-step)

## Connect inputs and outputs

Trace public parameters through the registered pipeline. Decode values after
configuration overrides and pass domain types to every consumer. Exercise
defaults and supported overrides through the real configuration boundary.
Inspect the values that reach the node.
[Effective configuration](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/projects.md#which-configuration-did-the-run-see)

Type every node input and output. Use a named Pandera schema for each table
and a Pydantic model for each structured record. Validate incoming data and
new results at runtime. Reuse unchanged validated values. Check the actual
path through a node or catalog, including paths that bypass the catalog.

Choose the contract from what one value represents. Prefer a Pandera-typed
pandas frame and Parquet for rows of the same kind, even when the source
keys them by ID. Keep the ID as a column. Prefer Pydantic and JSON for a
single document. Use a typed reference for an external input in its original
format. Declare each result the node produces in its return type and graph.

For multiple outputs, prefer a `TypedDict` over a positional tuple. Map its
keys to dataset names in `outputs`. Each value is a primitive, a Pandera-typed
frame or a Pydantic model. Leave the mapping itself unwrapped.
[Typed outputs and runtime checks](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/catalog.md#type-the-values-of-a-multi-output-node)

Use a Pydantic reference for a native file in that mapping.
Keep a rich report in its native format. If the worker’s files
are temporary, publish the report with its assets before handing off a reference.
[Table and report example](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/catalog.md#keep-a-report-alongside-a-table) · [Task boundaries](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/deployment.md#choose-and-validate-task-boundaries)

Prefer a stock `kedro-datasets` adapter that preserves the required value.
Check the resolved catalog entry and version. Keep transformations in named
nodes and use hooks for observation. If a validation failure must prevent a
write, make that write depend on the validated output.
[Choosing an extension](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/development.md#choosing-an-extension) · [Catalog and validation](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/catalog.md)

## Verify a handoff or diagnose a run

For a separate worker or restart, identify the inputs that cross the boundary.
Reopen saved outputs at the intended versions with a fresh catalog. Check the
values and types the next reader receives. Before reusing an existing result,
check which inputs and settings produced it.
[Partial runs and stale results](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/execution.md) · [Partitions and checkpoints](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/partitions.md)

For a specific run, distinguish declared dependencies from what ran. Follow a
result through its record keys and input revisions. When debugging, reproduce
the failed step with those inputs.
[Tracing a result](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/tracing.md) · [Debugging](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/development.md#debugging-from-a-real-input)

## Verify public dataset previews

For run inspection, preview each saved intermediate directly. A later report
can omit rows or never arrive. Verify that a fresh load preserves the logical
type. For example, restore a Pydantic model from decoded JSON before passing
it to a consumer that expects the model.

Check preview support separately from storage. In CI, reopen promised previews
with their configured `preview_args` in a fresh catalog.
[Saved preview checks](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/previews.md#check-saved-previews-in-ci)

For a product graph, rebuild the versioned example from the branch and compare
rendered previews with the publication build for the same source. For a run
inspector, start a fresh Viz process bound to the selected run. Inspect every
dataset on the collapsed public graph. Check sample and full counts separately.
Distinguish empty results from unavailable previews.
[Product examples and run inspection](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/knowledge/kedro/previews.md) · [Why check every dataset](../../../apm_modules/zoltanmaric/zaprega/zaprega-wiki/sources/rule-provenance.md#kedro-viz-dataset-previews)

For review, open the product graph at the reviewed revision. Trace a record
through downstream readers, including forks. Give the reviewer the graph link,
visible operation and dataset names and a question the trace answers. If the
view is missing or stale, identify the revision and report what the registered
pipeline establishes.
