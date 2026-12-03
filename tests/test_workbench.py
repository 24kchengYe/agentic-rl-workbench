import hashlib
import http.server
import io
import json
import os
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench.bundle import pack, unpack
from workbench.core import repository_root, safe_path, sha256, verify_assets, verify_sources, write_json
from workbench.download import _range_download
from workbench.search_qa import SearchQAEnv
from workbench.webshop_index import iter_json_array
from scripts.restore_release import restore, validate_asset


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        # Preserve test artifacts: the workspace owner's policy prohibits unapproved deletion.
        self.folder = repository_root() / ".audit" / "unit-tests" / (self._testMethodName + "-" + str(time.time_ns()))
        self.folder.mkdir(parents=True)

    def test_reject_cross_platform_path_traversal(self):
        for name in ["../escape", "/etc/passwd", "C:/escape", "a/../../b", "a\\..\\b"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_path(self.folder, name)
        self.assertEqual(safe_path(self.folder, "nested/file.bin"), self.folder / "nested" / "file.bin")

    def test_catalog_stream_handles_unicode_boundaries_and_rejects_truncation(self):
        original = [{"asin": "A", "name": "城市 café", "options": ["a,b", "[x]"]}, {"asin": "B", "quote": 'a"b'}]
        text = json.dumps(original, ensure_ascii=False)
        self.assertEqual(list(iter_json_array(io.StringIO(text), block_chars=3)), original)
        for malformed in [text[:-1], '[{"asin":"A"},]', text + " unexpected", "{}"]:
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                list(iter_json_array(io.StringIO(malformed), block_chars=7))

    def test_raw_release_restore_checks_chunks_and_original_file(self):
        raw = b"a real disconnected transfer\n" * 91
        parts = self.folder / "parts"
        parts.mkdir()
        chunks = []
        expected = hashlib.sha256(raw).hexdigest()
        for i, start in enumerate(range(0, len(raw), 200)):
            content = raw[start:start + 200]
            name = f"part-{i}"
            (parts / name).write_bytes(content)
            chunks.append({"file": name, "asset_id": "example", "number": i, "start": start,
                           "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                           "upstream_sha256": expected})
        item = {"id": "example", "path": "downloads/example.bin", "bytes": len(raw), "sha256": expected, "chunks": chunks}
        restore(item, parts, self.folder / "restored")
        self.assertEqual((self.folder / "restored/downloads/example.bin").read_bytes(), raw)
        broken = dict(item, chunks=chunks[1:])
        with self.assertRaises(ValueError):
            validate_asset(broken)
        (parts / "part-0").write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            restore(item, parts, self.folder / "corrupt-destination")
        self.assertFalse((self.folder / "corrupt-destination/downloads/example.bin").exists())

    def test_source_manifest_detects_missing_and_changed_files(self):
        root = self.folder / "repo"
        source = root / "third_party" / "demo" / "source.py"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"original\n")
        write_json(root / "manifests" / "sources.lock.json", {"snapshots": [
            {"id": "demo", "commit": "f" * 40, "files": [
                {"path": "source.py", "bytes": source.stat().st_size, "sha256": sha256(source)},
                {"path": "missing.py", "bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()}]}]})
        source.write_bytes(b"modified\n")
        result = verify_sources(root)[0]
        self.assertFalse(result["complete"])
        self.assertEqual(result["changed"], ["source.py"])
        self.assertEqual(result["missing"], ["missing.py"])

    def test_unlocked_or_missing_assets_do_not_pass_completeness(self):
        (self.folder / "present.bin").write_bytes(b"data")
        manifest = {"assets": [{"id": "a", "path": "present.bin", "bytes": 4, "sha256": None},
                                {"id": "b", "path": "absent.bin", "bytes": 2, "sha256": "0" * 64}],
                    "profiles": {"full": {"asset_ids": ["a", "b"]}}}
        result = verify_assets(manifest, "full", self.folder)
        self.assertFalse(result["complete"])
        self.assertEqual([r["status"] for r in result["assets"]], ["unlocked", "missing"])

    def test_split_bundle_round_trip_and_corruption_detection(self):
        storage = self.folder / "source"
        source = storage / "data" / "payload.bin"
        source.parent.mkdir(parents=True)
        source.write_bytes(bytes(range(256)) * 123)
        records = [{"path": "data/payload.bin", "sha256": sha256(source)}]
        manifest = pack(storage, records, self.folder / "bundle", "test", chunk_bytes=4096)
        result = unpack(manifest, self.folder / "import")
        self.assertTrue(result["verified"])
        self.assertEqual(sha256(self.folder / "import" / "data" / "payload.bin"), sha256(source))
        metadata = json.loads(manifest.read_text())
        self.assertGreater(len(metadata["parts"]), 1)
        with (manifest.parent / metadata["parts"][0]["name"]).open("ab") as stream:
            stream.write(b"corrupt")
        with self.assertRaises(RuntimeError):
            unpack(manifest, self.folder / "corrupt-import")

    def test_bundle_does_not_overwrite_different_user_data(self):
        storage = self.folder / "source"
        storage.mkdir()
        (storage / "file").write_bytes(b"source")
        manifest = pack(storage, [{"path": "file", "sha256": sha256(storage / "file")}],
                        self.folder / "bundle", "conflict", chunk_bytes=4096)
        destination = self.folder / "existing"
        destination.mkdir()
        (destination / "file").write_bytes(b"user data")
        with self.assertRaises(FileExistsError):
            unpack(manifest, destination)
        self.assertEqual((destination / "file").read_bytes(), b"user data")

    def test_range_download_reconstructs_exact_bytes(self):
        content = bytes(range(256)) * 500
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                interval = self.headers.get("Range", "bytes=0-0").split("=", 1)[1]
                first, last = map(int, interval.split("-"))
                body = content[first:last + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {first}-{last}/{len(content)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            item = {"id": "fixture", "url": f"http://127.0.0.1:{server.server_port}/data",
                    "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
            target = self.folder / "ranged.bin"
            with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1,localhost"}):
                _range_download(item, target, chunk_size=8192, workers=3)
            self.assertEqual(target.read_bytes(), content)
        finally:
            server.shutdown()
            server.server_close()

    def test_search_episode_matches_pinned_upstream_exact_match(self):
        env = SearchQAEnv(lambda query: [{"contents": "Paris is the capital of France."}], max_searches=1)
        initial = env.reset({"id": "fixture", "question": "Capital of France", "golden_answers": ["Paris"]})
        self.assertNotIn("golden_answers", initial.info)
        step = env.step("<search>capital France</search>")
        self.assertIn("<information>", step.observation)
        result = env.step("<answer>The Paris!</answer>")
        self.assertEqual(result.reward, 1.0)
        self.assertTrue(result.terminated)
        with self.assertRaises(RuntimeError):
            env.step("<answer>Paris</answer>")

    def test_search_budget_and_wrong_answer(self):
        env = SearchQAEnv(lambda query: [], max_searches=0)
        env.reset({"question": "Question", "golden_answers": ["correct"]})
        self.assertTrue(env.step("<search>query</search>").truncated)
        env.reset({"question": "Question", "golden_answers": ["correct"]})
        self.assertEqual(env.step("<answer>incorrect</answer>").reward, 0)


if __name__ == "__main__":
    unittest.main()

