import base64
import hashlib
import http.server
import importlib.util
import io
import json
import tarfile
import threading
import unittest
from unittest.mock import patch

from scripts.expanded_images import acquire_batch
from tests.test_unified import MemoryTransport
from workbench.image_archive import ImageFetcher, ImagePartWriter, audit_image_tar

GIF = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')


def downloaded(item):
    return {**item, 'status': 'downloaded', 'sha256': hashlib.sha256(GIF).hexdigest(),
            'bytes': len(GIF), 'usable_image': True, 'blob_path': 'webshop-images/' + item['key'] + '.gif'}, GIF


class ImageArchiveTests(unittest.TestCase):
    def test_nested_image_tar_verifies_receipts_and_rejects_changed_image_bytes(self):
        captured = []
        def publish(buffer, summary):
            captured.append(buffer.getvalue())
            return summary
        writer = ImagePartWriter({'batch': 0, 'acquisition_round': 0}, publish)
        row, data = downloaded({'key': 'a' * 64, 'url': 'https://images.example/a.gif', 'source_position': 0})
        writer.add(row, data)
        writer.add({'key': 'b' * 64, 'url': 'https://images.example/missing', 'source_position': 1,
                    'status': 'unavailable_http', 'http_status': 404}, None)
        writer.finish()
        digest = hashlib.sha256()
        result = audit_image_tar(io.BytesIO(captured[0]), digest)
        self.assertEqual(result['downloaded'], 1)
        self.assertEqual(result['unavailable'], 1)
        self.assertEqual(digest.hexdigest(), hashlib.sha256(captured[0]).hexdigest())
        with tarfile.open(fileobj=io.BytesIO(captured[0])) as archive:
            offset = archive.getmembers()[0].offset_data
        damaged = bytearray(captured[0])
        damaged[offset] ^= 1
        with self.assertRaises(ValueError):
            audit_image_tar(io.BytesIO(damaged))

    def test_batch_resume_retains_terminal_images_and_recovers_only_pending_urls(self):
        rows = [{'key': hashlib.sha256(url.encode()).hexdigest(), 'url': url}
                for url in ['https://images.example/a.gif', 'https://images.example/b.gif', 'https://images.example/c.gif']]
        bucket = {'tag_name': 'fixture-bucket', 'assets': []}
        files, calls = {}, []
        plan = {'source_catalog_sha256': 'f' * 64, 'max_rounds': 3, 'round_delay_seconds': 0,
                'workers': 1, 'archive_target_bytes': 16 * 1024 * 1024 + 512}
        def publish(tag, name, buffer, label, cached_release):
            data = buffer.getvalue()
            url = 'memory://image-archive/' + name
            files[url] = data
            asset = {'name': name, 'browser_download_url': url, 'size': len(data), 'state': 'uploaded',
                     'digest': 'sha256:' + hashlib.sha256(data).hexdigest(), 'label': label}
            cached_release['assets'].append(asset)
            return asset
        def interrupted(item):
            if item['key'] == rows[2]['key']:
                raise RuntimeError('Simulated executor interruption')
            if item['key'] == rows[1]['key']:
                return {**item, 'status': 'unavailable_http', 'http_status': 404}, None
            return downloaded(item)
        retried = False
        def resumed(item):
            nonlocal retried
            calls.append(item['key'])
            if item['key'] == rows[1]['key']:
                return {**item, 'status': 'unavailable_http', 'http_status': 404}, None
            if item['key'] == rows[2]['key'] and not retried:
                retried = True
                return {**item, 'status': 'retryable_error', 'attempts': [{'error_type': 'ReadTimeout'}]}, None
            return downloaded(item)
        with patch('scripts.expanded_images.upload_named', side_effect=publish):
            with self.assertRaises(RuntimeError):
                acquire_batch(0, rows, plan, bucket, MemoryTransport(files), interrupted)
            self.assertEqual(len(bucket['assets']), 1)
            result = acquire_batch(0, rows, plan, bucket, MemoryTransport(files), resumed)
        self.assertNotIn(rows[0]['key'], calls)
        self.assertEqual(result['terminal_urls'], 3)
        self.assertEqual(result['downloaded'], 2)
        self.assertEqual(result['http_failures'], {'404': 1})
        self.assertEqual(result['input_key_sha256'], result['terminal_key_sha256'])
        self.assertEqual(len({part['name'] for part in result['parts']}), len(result['parts']))
        for data in files.values():
            audit_image_tar(io.BytesIO(data))

    @unittest.skipUnless(importlib.util.find_spec('requests') and importlib.util.find_spec('PIL'),
                         'Optional image acquisition dependencies are not installed')
    def test_real_http_anonymous_fetch_handles_image_missing_nonimage_and_transient_response(self):
        requests_seen, failures = [], []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests_seen.append(self.headers.get('Authorization'))
                if self.path == '/missing':
                    status, data, kind = 404, b'missing', 'text/plain'
                elif self.path == '/login':
                    status, data, kind = 200, b'<html>Sign in</html>', 'text/html'
                elif self.path == '/retry.gif' and not failures:
                    failures.append(True)
                    status, data, kind = 503, b'retry', 'text/plain'
                else:
                    status, data, kind = 200, GIF, 'image/gif'
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Retry-After', '0')
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            fetcher = ImageFetcher(allow_private=True)
            for position, (path, expected) in enumerate([('/ok.gif', 'downloaded'), ('/missing', 'unavailable_http'),
                                                       ('/login', 'unavailable_non_image_response'), ('/retry.gif', 'downloaded')]):
                url = f'http://127.0.0.1:{server.server_port}' + path
                row, data = fetcher({'key': hashlib.sha256(url.encode()).hexdigest(), 'url': url, 'source_position': position})
                self.assertEqual(row['status'], expected)
                if expected == 'downloaded':
                    self.assertEqual(data, GIF)
                    self.assertTrue(row['usable_image'])
            self.assertTrue(failures)
            self.assertEqual(set(requests_seen), {None})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
