# Kedro AzureML Pipeline package description

The [public package description for 0.1.0a2](https://pypi.org/project/kedro-azureml-pipeline/0.1.0a2/#description) documents named jobs in `azureml.yml`, with pipeline, compute and workspace settings that can be used for manual and scheduled runs. The plugin maps each Kedro node to an Azure ML pipeline step and exposes `compile`, `run` and `schedule` commands.

Used in [forecast infrastructure](../price-forecasting/forecast-infrastructure.md#plugins). The package description establishes the design. Cloud execution and the behavior of later command options were not tested.
