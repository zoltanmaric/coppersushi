"""A saved graph must describe the named registration and the verified source."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from forecasts.web import graphs


class GraphTest(unittest.TestCase):
    def test_feature_dataset_feeds_both_registered_consumers(self) -> None:
        result = graphs._named_graphs()
        self.assertEqual(set(result["pipelines"]), set(graphs.NAMES))
        for name, response in result["pipelines"].items():
            self.assertEqual(response["selected_pipeline"], name)
            self.assertTrue(all(not node.get("parameters") for node in response["nodes"]))
        response = result["pipelines"]["backtest"]
        nodes = {node["id"]: node for node in response["nodes"]}
        dataset = next(key for key, node in nodes.items() if node["name"] == "backtest.day_ahead_features")
        consumers = {nodes[edge["target"]]["full_name"].rsplit("__", 1)[0] for edge in response["edges"]
                     if edge["source"] == dataset and nodes[edge["target"]]["type"] == "task"}
        self.assertEqual(consumers, {"train_model_versions.build_training_examples_by_window",
                                     "evaluate_model_versions.forecast_day_ahead_prices.select_evaluation_features"})
        self.assertNotIn(str(graphs.ROOT), json.dumps(result))

    def test_current_graphs_cover_the_public_registry(self) -> None:
        from forecasts.pipeline_registry import register_pipelines

        result = graphs._named_graphs(names=None)
        names = set(register_pipelines()) - {"__default__"}
        self.assertEqual(set(result["pipelines"]), names)
        for name, response in result["pipelines"].items():
            self.assertEqual(response["selected_pipeline"], name)
            self.assertTrue(response["edges"], name)
            self.assertTrue(all(not node.get("parameters") for node in response["nodes"]), name)
        self.assertNotIn(str(graphs.ROOT), json.dumps(result))

    def test_compare_graph_source_including_new_files(self) -> None:
        with TemporaryDirectory() as tmp, patch.object(graphs, "ROOT", Path(tmp)):
            root = Path(tmp)
            git = ["git", "-C", tmp]
            subprocess.run([*git, "init", "-q"], check=True)
            source = root / "forecasts/pipeline_registry.py"
            source.parent.mkdir()
            source.write_text("original")
            subprocess.run([*git, "add", "forecasts"], check=True)
            subprocess.run([*git, "-c", "user.name=Test", "-c", "user.email=test@example.com",
                            "-c", "commit.gpgsign=false", "commit", "-qm", "test"], check=True)
            revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            (root / "README.md").write_text("new")
            self.assertTrue(graphs._matches_source(revision))
            source.write_text("changed")
            self.assertFalse(graphs._matches_source(revision))
            source.write_text("original")
            (source.parent / "new.py").write_text("new")
            self.assertFalse(graphs._matches_source(revision))
            result = graphs.build_graphs("affected-run", "1" * 40, False)
            self.assertEqual(result["run_id"], "affected-run")
            self.assertIn("recorded source", result["reason"])

    def test_export_failure_keeps_diagnostics_local(self) -> None:
        with patch.object(graphs, "_matches_source", return_value=True), \
             patch.object(graphs, "_named_graphs", side_effect=ValueError("private config")), \
             self.assertLogs("forecasts.web.graphs", level="ERROR") as log:
            result = graphs.build_graphs("affected-run", "1" * 40, False)
        self.assertIn("ValueError", result["reason"])
        self.assertNotIn("private config", result["reason"])
        self.assertIn("private config", log.output[0])
