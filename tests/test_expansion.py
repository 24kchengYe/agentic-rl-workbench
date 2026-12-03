import hashlib
import http.server
import io
import json
import os
import sqlite3
from pathlib import Path
import time
import threading
import unittest
import urllib.parse
import urllib.request
from unittest.mock import patch

from scripts import expanded_release as release
from scripts.expansion_discovery import enumerate_image_urls
from tests.test_unified import MemoryTransport
from workbench.core import repository_root


class ExpansionTests(unittest.TestCase):
    def test_asset_upload_transmits_exact_bytes_and_preserves_failed_attempt(self):
        payload, received = b'public archive fixture bytes' * 100, []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                data = self.rfile.read(int(self.headers['Content-Length']))
                received.append(data)
                result = {'name': query['name'][0], 'label': query['label'][0], 'state': 'uploaded',
                          'size': len(data), 'digest': 'sha256:' + hashlib.sha256(data).hexdigest()}
                body = json.dumps(result).encode()
                self.send_response(201)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        original_urlopen = urllib.request.urlopen
        def local_upload(request, timeout):
            path = urllib.parse.urlsplit(request.full_url)
            self.assertEqual(path.hostname, 'uploads.github.com')
            local = urllib.request.Request(f'http://127.0.0.1:{server.server_port}' + path.path + '?' + path.query,
                      data=request.data, method='POST', headers={'Content-Length': request.headers['Content-length']})
            return original_urlopen(local, timeout=timeout)
        info = {'assets': [{'name': 'source.bin', 'state': 'starter'}],
                'upload_url': 'https://uploads.github.com/repos/fixture/repo/releases/1/assets{?name,label}'}
        try:
            with patch.object(release.urllib.request, 'urlopen', side_effect=local_upload), \
                 patch.dict(os.environ, GH_TOKEN='local-fixture-only'):
                found = release.upload_named('fixture', 'source.bin', io.BytesIO(payload), 'fixture;content=source', cached_release=info)
            self.assertEqual(found['name'], 'source.bin.attempt-1')
            self.assertEqual(received, [payload])
            self.assertEqual(info['assets'][0]['state'], 'starter')
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_image_inventory_includes_option_thumbnails_and_accounts_for_bad_urls(self):
        shared = 'https://m.media-amazon.com/images/I/shared.jpg'
        thumbnail = 'https://m.media-amazon.com/images/I/blue.jpg'
        products = [{'asin': 'a', 'images': [shared, '', None],
                     'customization_options': {'Color': [{'image': thumbnail}]}},
                    {'asin': 'b', 'images': [shared, '//m.media-amazon.com/images/I/blue.jpg']}]
        connection, invalid = sqlite3.connect(':memory:'), io.StringIO()
        counts = enumerate_image_urls(products, connection, invalid)
        self.assertEqual(counts['products'], 2)
        self.assertEqual(counts['image_references'], 6)
        self.assertEqual(counts['invalid_image_references'], 2)
        self.assertEqual(counts['unique_public_url_candidates'], 2)
        self.assertEqual({r[0] for r in connection.execute('SELECT url FROM images')}, {shared, thumbnail})
        self.assertEqual(len(invalid.getvalue().splitlines()), 2)
        connection.close()

    def test_matrix_covers_every_large_source_chunk_once(self):
        assets = [{'id': 'large', 'bytes': release.PART_BYTES * 20 + 1}, {'id': 'small', 'bytes': 33}]
        covered = [(job['asset']['id'], number) for job in release.raw_jobs({'assets': assets})
                   for number in range(job['first'], job['first'] + job['count'])]
        self.assertEqual(covered, [('large', n) for n in range(21)] + [('small', 0)])
        grouped = release.raw_jobs({'assets': assets, 'group_small_assets': True})
        self.assertEqual(len(grouped), 3)
        self.assertEqual([(part['asset']['id'], part['number']) for job in grouped for part in job['pieces']], covered)

    def test_published_audit_checks_source_checksum_before_activation(self):
        payload = b'original public benchmark source bytes\n' * 100
        digest = hashlib.sha256(payload).hexdigest()
        asset = {'id': 'fixture', 'path': 'original/fixture.bin', 'url': 'https://upstream/fixture',
                 'bytes': len(payload), 'md5': hashlib.md5(payload).hexdigest(),
                 'source_sha1': hashlib.sha1(payload).hexdigest(),
                 'checksum_origin': 'observed_from_pinned_commit_during_inventory'}
        entry = {'name': 'expanded.fixture.part-00000', 'size': len(payload), 'state': 'uploaded',
                 'digest': 'sha256:' + digest, 'label': release.raw_label(asset, 0) + digest}
        fake = {'created_at': '2026-12-03T00:00:00Z', 'assets': [entry]}
        output = repository_root() / '.audit/expansion-tests' / str(time.time_ns())
        written = {}
        url = 'https://github.com/fixture/repo/releases/download/expanded-raw-fixture/' + entry['name']
        def save(tag, name, data, label):
            written[name] = data
        with patch.object(release, 'load_plan', return_value={'assets': [asset]}), \
             patch.object(release, 'release_info', return_value=fake), \
             patch.object(release, 'RangeTransport', return_value=MemoryTransport({url: payload})), \
             patch.object(release, 'upload_named', side_effect=save), \
             patch.dict(os.environ, GH_REPO='fixture/repo'):
            release.finalize_raw('expanded-raw-fixture', output)
        result = json.loads(written['expanded-release-index.json'])
        self.assertEqual(result['assets'][0]['sha256'], digest)
        self.assertEqual(result['assets'][0]['checksum_origin'], 'observed_from_pinned_commit_during_inventory')
        self.assertEqual(result['assets'][0]['observed_sha1'], asset['source_sha1'])
        self.assertTrue(result['verified'])
        written.clear()
        with patch.object(release, 'load_plan', return_value={'assets': [asset]}), \
             patch.object(release, 'release_info', return_value=fake), \
             patch.object(release, 'RangeTransport', return_value=MemoryTransport({url: b'!' * len(payload)})), \
             patch.object(release, 'upload_named', side_effect=save), \
             patch.dict(os.environ, GH_REPO='fixture/repo'):
            with self.assertRaises(ValueError):
                release.finalize_raw('expanded-raw-fixture', output / 'corrupt')
        self.assertEqual(written, {})

    def test_conflicting_observations_are_preserved_and_rejected(self):
        asset = {'id': 'fixture', 'bytes': 4}
        rows = [{'state': 'uploaded', 'size': 4, 'digest': 'sha256:' + c * 64,
                 'label': release.raw_label(asset, 0) + c * 64} for c in 'ab']
        with self.assertRaises(ValueError):
            release.existing_part({'assets': rows}, asset, 0, 4)


if __name__ == '__main__':
    unittest.main()
