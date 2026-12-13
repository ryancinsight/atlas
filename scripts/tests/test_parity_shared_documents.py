"""One parity load parses each document once, and a changed byte is always parsed afresh."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest

import pytest

import atlas_parity
import atlas_parity_schema
from atlas_parity_schema import ParityError, read_json, shared_documents

ROOT = Path(__file__).resolve().parents[2] / 'docs/parity'


class SharedDocumentTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'document.json'

    def test_one_load_shares_a_document_while_its_bytes_are_unchanged(self):
        self.path.write_text('{"rows": [1, 2]}\n')
        with shared_documents():
            first = read_json(self.path)
            self.assertIs(read_json(self.path), first)
            self.path.write_text('{"rows": [1, 3]}\n')
            changed = read_json(self.path)
            self.assertIsNot(changed, first)
            self.assertEqual(changed, {'rows': [1, 3]})

    def test_reads_outside_a_load_are_never_shared(self):
        self.path.write_text('{"rows": [1, 2]}\n')
        with shared_documents():
            inside = read_json(self.path)
        self.assertIsNone(atlas_parity_schema._DOCUMENTS.get())
        self.assertIsNot(read_json(self.path), read_json(self.path))
        self.assertIsNot(read_json(self.path), inside)

    def test_hash_and_duplicate_key_checks_still_run_on_every_read(self):
        self.path.write_text('{"a": 1}\n')
        with shared_documents():
            read_json(self.path)
            with self.assertRaisesRegex(ParityError, 'drift'):
                read_json(self.path, sha256='0' * 64, hash_error='drift')
            self.path.write_text('{"a": 1, "b": 2, "a": 3}\n')
            with self.assertRaisesRegex(ParityError, 'duplicate JSON key a'):
                read_json(self.path)
            with self.assertRaisesRegex(ParityError, 'duplicate JSON key a'):
                read_json(self.path)

    def test_carriage_returns_decode_as_they_did_through_read_text(self):
        self.path.write_bytes(b'{"a":\r\n 1,\r "b": 2}\r\n')
        self.assertEqual(read_json(self.path), {'a': 1, 'b': 2})
        self.path.write_bytes(b'{"a": "\xff"}')
        with self.assertRaisesRegex(ParityError, 'utf-8'):
            read_json(self.path)

    @pytest.mark.slow
    def test_no_validator_changes_a_document_it_shares(self):
        captured = {}
        original = atlas_parity.shared_documents

        @contextmanager
        def recording():
            with original() as documents:
                captured['documents'] = documents
                yield documents

        atlas_parity.shared_documents = recording
        try:
            atlas_parity.load(ROOT)
        finally:
            atlas_parity.shared_documents = original
        documents = captured['documents']
        self.assertGreater(len(documents), 300)
        for (path, _), document in documents.items():
            with self.subTest(path=path):
                self.assertEqual(document, json.loads(Path(path).read_text(encoding='utf-8')))



if __name__ == '__main__':
    unittest.main()
