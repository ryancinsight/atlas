"""Behavior tests for source inventory extraction, with no framework runtime."""

import hashlib
import importlib.util
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

SPEC = importlib.util.spec_from_file_location(
    "extract_torch_tensorflow", Path(__file__).with_name("extract_torch_tensorflow.py")
)
EXTRACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXTRACT)


class ReferenceExtractionTests(unittest.TestCase):
    def test_legacy_class_preserves_signature_and_public_symbol(self):
        # TensorFlow 2.21.0 Session.run's golden argument contract.
        source = b'''path: "tensorflow.Session"
tf_class {
  member_method {
    name: "run"
    argspec: "args=['self', 'fetches', 'feed_dict', 'options', 'run_metadata']"
  }
}
'''
        rows = EXTRACT.golden_records("golden/v1/tensorflow.-session.pbtxt", source, "source")
        self.assertEqual([r["symbol"] for r in rows], ["tf.compat.v1.Session", "tf.compat.v1.Session.run"])
        self.assertEqual(rows[1]["kind"], "method")
        self.assertIn("feed_dict", rows[1]["signature"])
        self.assertEqual(rows[1]["stability"], "legacy_compatibility_namespace")

    def test_protocol_fields_keep_serialization_schema(self):
        source = b'''path: "tensorflow.GraphDef"
tf_proto {
  descriptor {
    name: "GraphDef"
    field { name: "node" number: 1 label: LABEL_REPEATED type: TYPE_MESSAGE }
  }
}
'''
        rows = EXTRACT.golden_records("golden/v1/tensorflow.-graph-def.pbtxt", source, "source")
        self.assertEqual(rows[0]["kind"], "protocol_message")
        self.assertEqual(rows[1]["symbol"], "tf.compat.v1.GraphDef.node")
        self.assertEqual(rows[1]["descriptor"]["label"], ["LABEL_REPEATED"])
        self.assertEqual(rows[1]["descriptor"]["number"], ["1"])

    def test_unknown_syntax_does_not_silently_reduce_scope(self):
        with self.assertRaises(ValueError):
            EXTRACT.proto_nodes('path: "tensorflow" @ tf_module {}')

    def test_git_blob_identity_rejects_modified_source(self):
        value = b"public API declaration\n"
        expected = hashlib.sha1(b"blob 23\0" + value).hexdigest()
        self.assertEqual(len(value), 23)
        EXTRACT.verify_git_blob(value, expected)
        with self.assertRaises(ValueError):
            EXTRACT.verify_git_blob(value + b"modified", expected)

    def test_keras_absolute_exports_preserve_aliases(self):
        path = EXTRACT.KERAS_PREFIX + "layers/__init__.py"
        rows = EXTRACT.keras_records(
            path, b'"""Generated exports."""\nfrom keras.src.layers import Dense as Layer\n', "source"
        )
        self.assertEqual([r["symbol"] for r in rows], ["tf.keras.layers", "tf.keras.layers.Layer"])
        self.assertEqual(rows[1]["alias_target"], "keras.src.layers.Dense")

    def test_keras_ambiguous_exports_fail_the_source_inventory(self):
        path = EXTRACT.KERAS_PREFIX + "__init__.py"
        for data in (b"import keras", b"from .layers import Dense", b"from keras import *",
                     b"from keras import dense as X\nfrom keras import layer as X",
                     b"__all__ = ['Dense']", b"from __future__ import annotations"):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, r"__init__\.py:\d+:"):
                EXTRACT.keras_records(path, data, "source")

    def test_source_inventory_rejects_empty_truncated_or_duplicate_tree(self):
        entry = {"path": "source", "type": "blob", "mode": "100644"}
        for tree in ({"truncated": True, "tree": [entry]}, {"truncated": False, "tree": []},
                     {"truncated": False, "tree": [entry, entry]},
                     {"truncated": False, "tree": [dict(entry, mode="120000")]}):
            with self.subTest(tree=tree), self.assertRaises(ValueError):
                EXTRACT.source_entries(tree, "test", lambda path: path == "source")

    def test_shared_reader_preserves_source_order_and_rejects_modified_blobs(self):
        data = b"payload\n"
        sha = hashlib.sha1(b"blob 8\0" + data).hexdigest()
        entries = [{"path": path, "sha": sha} for path in ("b.py", "a.py")]
        args = (SimpleNamespace(read=lambda _: data), 1, "example/project", "rev", entries,
                lambda path, payload, url: [path])
        sources, rows = EXTRACT.extract_git_sources(*args)
        self.assertEqual(rows, ["b.py", "a.py"])
        self.assertEqual([r["url"].rsplit("/", 1)[1] for r in sources], rows)
        self.assertTrue(all(r["sha256"] == hashlib.sha256(data).hexdigest() for r in sources))
        entries[0]["sha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "Git source digest mismatch"):
            EXTRACT.extract_git_sources(*args)

    def test_pytorch_malformed_inventory_fails_at_the_source_line(self):
        header = b"# Sphinx inventory version 2\n# Project: PyTorch\n# Version: 2.14\n# zlib\n"
        data = header + zlib.compress(b"torch.one py:function 1 generated.html -\ninvalid")
        with self.assertRaisesRegex(ValueError, "unparsed inventory entry at line 6"):
            EXTRACT.pytorch(SimpleNamespace(read=lambda _: data))


if __name__ == "__main__":
    unittest.main()
