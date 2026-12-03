import base64
import hashlib
import http.server
import io
import json
import tarfile
import threading
import time
import unittest
from pathlib import Path

from scripts.build_unified_plan import inline
from scripts.download_kit import RangeTransport, download_archive, validate_manifest
from workbench.core import repository_root
from workbench.unified import audit_archive, compile_archive, iter_window


class MemoryTransport:
    def __init__(self, files):
        self.files, self.calls, self.fail_after = files, [], None

    def fetch(self, url, start, length, total):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise RuntimeError("Simulated interrupted transfer")
        self.calls.append((url, start, length))
        if len(self.files[url]) != total:
            raise ValueError("Fixture source size mismatch")
        return self.files[url][start:start + length]


def split_fixture(data, size=4096):
    parts, files = [], {}
    for index, start in enumerate(range(0, len(data), size)):
        raw = data[start:start + size]
        url = "memory://volume/" + str(index)
        files[url] = raw
        parts.append({"name": f"volume-{index}", "offset": start, "bytes": len(raw),
                      "sha256": hashlib.sha256(raw).hexdigest(), "url": url})
    return {"format": "single-tar-split-v1", "verified": True, "archive_bytes": len(data),
            "archive_sha256": hashlib.sha256(data).hexdigest(), "parts": parts}, files


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.folder = repository_root() / ".audit/unified-tests" / str(time.time_ns())
        self.folder.mkdir(parents=True)

    def fixture_archive(self):
        raw = bytes(range(256)) * 81
        a, b = raw[:701], raw[701:]
        members = [inline("kit/说明.txt", "断点续传验证\n".encode()),
                   {"path": "kit/data/payload.bin", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                    "sources": [{"url": "memory://a", "bytes": len(a)}, {"url": "memory://b", "bytes": len(b)}]}]
        plan = compile_archive(members, part_bytes=4096)
        transport = MemoryTransport({"memory://a": a, "memory://b": b})
        data = b"".join(iter_window(plan, 0, plan["archive_bytes"], transport, workers=3, block_bytes=997))
        return plan, data, raw

    def test_virtual_tar_crosses_every_volume_and_source_boundary(self):
        plan, data, original = self.fixture_archive()
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            self.assertEqual(archive.getnames(), ["kit/说明.txt", "kit/data/payload.bin"])
            self.assertEqual(archive.extractfile("kit/data/payload.bin").read(), original)
        manifest, files = split_fixture(data)
        report = audit_archive(plan, manifest["parts"], MemoryTransport(files), workers=2, block_bytes=409)
        self.assertTrue(report["verified"])
        self.assertEqual(report["archive_sha256"], hashlib.sha256(data).hexdigest())
        files[manifest["parts"][1]["url"]] = b"x" * manifest["parts"][1]["bytes"]
        with self.assertRaises(ValueError):
            audit_archive(plan, manifest["parts"], MemoryTransport(files), block_bytes=409)

    def test_pax_header_retains_large_index_size_without_allocating_it(self):
        size = 2 ** 34 + 17
        plan = compile_archive([{"path": "kit/e5_Flat.index", "bytes": size, "sha256": "0" * 64,
                                 "sources": [{"url": "zeros://fixture", "bytes": size}]}])
        class ZeroTransport:
            def fetch(self, url, start, length, total):
                return b"\0" * length
        prefix = b"".join(iter_window(plan, 0, 10240, ZeroTransport(), block_bytes=1024))
        with tarfile.open(fileobj=io.BytesIO(prefix), mode="r|") as archive:
            self.assertEqual(archive.next().size, size)

    def test_direct_archive_download_resumes_and_preserves_existing_user_file(self):
        _, data, _ = self.fixture_archive()
        manifest, files = split_fixture(data)
        output = self.folder / "kit.tar"
        interrupted = MemoryTransport(files)
        interrupted.fail_after = 2
        with self.assertRaises(RuntimeError):
            download_archive(manifest, output, interrupted, workers=1, block_bytes=1024)
        self.assertFalse(output.exists())
        resumed = MemoryTransport(files)
        download_archive(manifest, output, resumed, workers=1, block_bytes=1024)
        self.assertEqual(resumed.calls[0][1], 2048)
        self.assertEqual(output.read_bytes(), data)
        output.write_bytes(b"existing user data")
        with self.assertRaises(FileExistsError):
            download_archive(manifest, output, MemoryTransport(files))
        self.assertEqual(output.read_bytes(), b"existing user data")

    def test_corrupt_volume_is_not_activated_and_can_be_recovered(self):
        _, data, _ = self.fixture_archive()
        manifest, files = split_fixture(data)
        bad = dict(files)
        bad[manifest["parts"][0]["url"]] = b"!" * manifest["parts"][0]["bytes"]
        output = self.folder / "kit.tar"
        with self.assertRaises(ValueError):
            download_archive(manifest, output, MemoryTransport(bad), workers=1, block_bytes=1024)
        self.assertFalse(output.exists())
        download_archive(manifest, output, MemoryTransport(files), workers=1, block_bytes=1024)
        self.assertEqual(output.read_bytes(), data)
        broken = dict(manifest, parts=manifest["parts"][1:])
        with self.assertRaises(ValueError):
            validate_manifest(broken)

    def test_http_ranges_build_a_real_single_archive(self):
        _, data, _ = self.fixture_archive()
        manifest, files = split_fixture(data)
        seen = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                index = int(self.path.split("?")[0].rsplit("/", 1)[-1])
                payload = files["memory://volume/" + str(index)]
                first, last = map(int, self.headers["Range"].removeprefix("bytes=").split("-"))
                seen.append((first, last))
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {first}-{last}/{len(payload)}")
                self.send_header("Content-Length", str(last - first + 1))
                self.end_headers()
                self.wfile.write(payload[first:last + 1])
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for index, part in enumerate(manifest["parts"]):
                part["url"] = f"http://127.0.0.1:{server.server_port}/{index}"
            output = self.folder / "http-kit.tar"
            download_archive(manifest, output, RangeTransport(False), workers=3, block_bytes=1024)
            self.assertEqual(output.read_bytes(), data)
            self.assertTrue(any(first > 0 for first, last in seen))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
