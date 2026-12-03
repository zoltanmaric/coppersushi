# Kedro-MLflow 2.0.3 dataset API

The [dataset API](https://kedro-mlflow.readthedocs.io/en/latest/source/05_API/01_python_objects/01_Datasets.html) documents `MlflowArtifactDataset`. It wraps a Kedro dataset and logs its artifact to MLflow when saved. A read-only pipeline input never triggers that save. The API also documents model tracking datasets, which address model artifacts separately.

Used in [forecast infrastructure](../price-forecasting/forecast-infrastructure.md#plugins). The forecast environment was not used to test the plugin.
