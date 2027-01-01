"""Synthetic-only tests for bounded native capture and local manifest."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from direct_module.campaign_fresh_capture import (
    API_BASE,
    BoundedClient,
    DraftRejected,
    RawJournalFailure,
    manifest,
    safe_reason,
)
from direct_module.capture_private_files import make_private_dir, write_private


class Journal:
    def __init__(self):
        self.calls = self.total = 0
        self.partial = []

    def interrupted(self, service, params, status, saved, reason):
        self.partial.append((service, params, status, saved, reason))


def client_for(data, *, encoding="identity"):
    seen = []

    def respond(request):
        seen.append((request.method, request.url.path, json.loads(request.content)))
        return httpx.Response(200, headers={"Content-Encoding": encoding},
                              stream=httpx.ByteStream(data))
    return httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=False), seen


def get(client):
    return client.post(API_BASE+"clients", headers={"Authorization": "synthetic"},
                       json={"method": "get", "params": {"FieldNames": ["ClientId"]}})


class FreshTests(unittest.TestCase):
    def test_complete_get_only(self):
        journal = Journal()
        with client_for(b'{"result":{}}')[0] as raw:
            client = BoundedClient(raw, journal)
            self.assertEqual(get(client).content, b'{"result":{}}')
            with self.assertRaises(DraftRejected):
                client.post(API_BASE+"clients", headers={}, json={"method": "add", "params": {}})
            with self.assertRaises(DraftRejected):
                client.post("https://example.invalid/clients", headers={},
                            json={"method": "get", "params": {}})
        self.assertEqual(journal.partial, [])

    def test_size_cap_retains_partial_without_retry(self):
        journal = Journal()
        raw, seen = client_for(b"0123456789")
        with raw, patch("direct_module.campaign_fresh_capture.MAX_BYTES", 5):
            with self.assertRaises(RawJournalFailure):
                get(BoundedClient(raw, journal))
        self.assertEqual(len(seen), 1)
        self.assertEqual(journal.partial[0][3:], (b"01234", "size_limit"))

    def test_call_cap_no_network(self):
        journal = Journal()
        journal.calls = 20
        raw, seen = client_for(b"{}")
        with raw, self.assertRaises(DraftRejected):
            get(BoundedClient(raw, journal))
        self.assertEqual(seen, [])

    def test_encoding_kept_but_no_parse(self):
        journal = Journal()
        with client_for(b"raw-compressed", encoding="gzip")[0] as raw, self.assertRaises(RawJournalFailure):
            get(BoundedClient(raw, journal))
        self.assertEqual(journal.partial[0][3:], (b"raw-compressed", "encoding_unknown"))

    def test_manifest_only_expected_names_and_no_grant(self):
        root = Path("evidence")
        journal = root / "api-raw"
        files = {journal / "001-clients.response.bin": b"{}", journal / "001-clients.meta.json": b"{}",
                 root / "partial-index.json": b"[]"}
        with patch.object(Path, "is_dir", return_value=True), \
             patch.object(Path, "is_symlink", return_value=False), \
             patch.object(Path, "iterdir", lambda p: (k for k in files if k.parent == p)), \
             patch.object(Path, "exists", lambda p: p in files), \
             patch("direct_module.campaign_fresh_capture.read_file", side_effect=lambda p, *a: files[p]):
            m = manifest(root, "blocked", 1)
            self.assertFalse(m["transfer_authorized"])
            self.assertEqual(len(m["files"]), 3)
            self.assertTrue(all(i["sha256"] == hashlib.sha256(files[root / i["name"]]).hexdigest()
                                for i in m["files"]))
            files[journal / "unknown.bin"] = b"unapproved"
            with self.assertRaises(DraftRejected):
                manifest(root, "blocked", 1)

    def test_private_new_files_and_no_replacement(self):
        with tempfile.TemporaryDirectory() as external:
            root = Path(external) / "private"
            make_private_dir(root)
            output = root / "synthetic.bin"
            write_private(output, b"synthetic")
            self.assertEqual(output.read_bytes(), b"synthetic")
            with self.assertRaises((OSError, ValueError)):
                write_private(output, b"must-not-replace")
            self.assertEqual(output.read_bytes(), b"synthetic")

    def test_fixed_reason_no_private_exception(self):
        self.assertEqual(safe_reason(DraftRejected("remote client mismatch")), "client_mismatch")
        self.assertEqual(safe_reason(DraftRejected("arbitrary sensitive data")), "capture_blocked")


if __name__ == "__main__":
    unittest.main()
