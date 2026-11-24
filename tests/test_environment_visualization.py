"""Regression checks for source updates, vector reuse and the exported atlas."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from urllib.request import urlopen

import numpy as np

from src.analysis.embedding import EmbeddingConfig, LocalEncoder, cached_embeddings
from src.analysis.envs import collect_environments, embedding_text
from src.analysis.visualize_envs import AtlasBuilder, AtlasServer, project_environments, render_html


class FakeEncoder:
    def __init__(self):
        self.config = EmbeddingConfig(model="test-local-model")
        self.calls = []

    def encode(self, texts):
        self.calls.append(texts)
        vectors = np.asarray([[len(value), value.count("a") + 1, value.count("e") + 1] for value in texts], dtype=np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors, [len(value.split()) for value in texts]


class EnvironmentVisualizationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "envs/tools").mkdir(parents=True)
        (self.root / "envs/sketches").mkdir()
        self.registry, self.ecosystems = self.root / "registry.json", self.root / "ecosystems.json"
        self.registry.write_text(json.dumps({key: {"path": f"envs/tools/{key}.py"} for key in ["Mail", "Calendar"]}))
        self.ecosystems.write_text(json.dumps({"Office": {"environments": ["Mail", "Calendar"]}}))
        self.write_env("Mail", "Send a message.")
        self.write_env("Calendar", "Arrange an event.")
        self.encoder = FakeEncoder()

    def tearDown(self):
        self.temp.cleanup()

    def write_env(self, key, operation):
        (self.root / f"envs/tools/{key}.py").write_text(
            'raise RuntimeError("Collector must never import this module")\n'
            f'class {key}:\n    @tool\n    def act(self, name: str):\n'
            f'        """{operation}\n\n        Args:\n            name: Target name.\n        """\n        pass\n')
        (self.root / f"envs/sketches/{key}.json").write_text(json.dumps({"description": key + " workspace", "tools": []}))

    def collect(self):
        return collect_environments(self.root, self.registry, self.ecosystems, None)[0]

    def test_input_uses_name_summary_and_current_public_tools(self):
        self.write_env("Unregistered", "Must not be counted.")
        rows = self.collect()
        self.assertEqual(len(rows), 2)
        mail = next(row for row in rows if row["key"] == "Mail")
        self.assertIn("Name: Mail", mail["embedding_text"])
        self.assertIn("Mail workspace", mail["embedding_text"])
        self.assertIn("act: Send a message.", mail["embedding_text"])
        self.assertNotIn("Args:", mail["embedding_text"])
        self.assertNotIn("Office", mail["embedding_text"])
        self.write_env("Mail", "Read a message.")
        updated = next(row for row in self.collect() if row["key"] == "Mail")
        self.assertNotEqual(mail["embedding_text"], updated["embedding_text"])

    def test_cache_updates_changed_inputs_and_invalidates_changed_model(self):
        rows = self.collect()
        vectors, stats = cached_embeddings(rows, self.encoder, self.root / "output")
        self.assertEqual(stats["encoded"], 2)
        reused, stats = cached_embeddings(rows, self.encoder, self.root / "output")
        np.testing.assert_array_equal(vectors, reused)
        self.assertEqual(stats["encoded"], 0)
        self.write_env("Mail", "Read a message.")
        changed, stats = cached_embeddings(self.collect(), self.encoder, self.root / "output")
        self.assertEqual((stats["encoded"], stats["reused"]), (1, 1))
        np.testing.assert_array_equal(changed[0], vectors[0])
        self.encoder.config = replace(self.encoder.config, model="another-local-model")
        _, stats = cached_embeddings(self.collect(), self.encoder, self.root / "output")
        self.assertEqual(stats["encoded"], 2)
        _, stats = cached_embeddings(self.collect()[:1], self.encoder, self.root / "output")
        self.assertEqual((stats["encoded"], stats["reused"]), (0, 1))

    def test_joint_projection_and_high_dimensional_neighbors(self):
        rows = [{"id": value} for value in ["a", "b", "c"]]
        vectors = np.array([[1, 0, 0], [.8, .6, 0], [0, 0, 1]], dtype=np.float32)
        result, metadata = project_environments(rows, vectors)
        self.assertEqual(result[0]["neighbors"][0]["id"], "b")
        self.assertAlmostEqual(result[0]["neighbors"][0]["similarity"], .8, places=6)
        self.assertEqual(metadata["fit_count"], 3)
        self.assertTrue(np.isfinite([row["pca"] for row in result]).all())
        self.assertEqual(len(result[0]["neighbors"]), 2)

    def test_low_precision_model_outputs_are_normalized_in_float32(self):
        encoder = LocalEncoder(EmbeddingConfig())
        encoder.model = SimpleNamespace(tokenizer=SimpleNamespace(encode=lambda value: value.split()),
                                        max_seq_length=100,
                                        encode=lambda *args, **kwargs: np.array([[.801, .603]], dtype=np.float32))
        vectors, _ = encoder.encode(["short input"])
        self.assertAlmostEqual(float(np.linalg.norm(vectors[0])), 1, places=6)
        encoder.model.max_seq_length = 1
        with self.assertRaisesRegex(ValueError, "exceeds model context"):
            encoder.encode(["longer input"])

    def test_live_data_export_and_failed_refresh_keep_last_complete_result(self):
        output = self.root / "output"
        builder = AtlasBuilder(self.root, self.registry, self.ecosystems, None, output, self.encoder)
        first = builder.refresh()
        self.assertIsNone(builder.refresh())
        self.assertTrue((output / "environment-atlas.html").exists())
        self.write_env("Mail", "Read a message.")
        updated = builder.refresh()
        self.assertNotEqual(first["updated_at"], updated["updated_at"])
        self.assertEqual(updated["embedding"]["encoded"], 1)
        server = AtlasServer(("127.0.0.1", 0))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            server.publish(phase="ready", data=updated)
            base = f"http://127.0.0.1:{server.server_address[1]}"
            with urlopen(base + "/api/data") as response:
                self.assertEqual(json.load(response)["updated_at"], updated["updated_at"])
            exported = (output / "atlas.json").read_bytes()
            self.registry.write_text('{"partial":')
            with self.assertRaises(json.JSONDecodeError):
                builder.refresh()
            server.publish(phase="error", error="Registry is being written")
            with urlopen(base + "/api/status") as response:
                status = json.load(response)
            self.assertEqual(status["phase"], "error")
            self.assertEqual(status["updated_at"], updated["updated_at"])
            self.assertEqual((output / "atlas.json").read_bytes(), exported)
            with urlopen(base + "/") as response:
                self.assertIn(b"Environment Atlas", response.read())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_documentation_containing_html_is_preserved_in_embedded_json(self):
        data = {"description": "Example: </script><div>hello</div>"}
        html = render_html(data)
        payload = html.split('<script id="atlas-data" type="application/json">')[1].split('</script>')[0]
        self.assertEqual(json.loads(payload), data)
        self.assertNotIn("__ATLAS_DATA__", html)


if __name__ == "__main__":
    unittest.main()
