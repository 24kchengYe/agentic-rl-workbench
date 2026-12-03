import base64
import hashlib
import http.server
import io
import tarfile
import threading
import time
import unittest

from scripts.build_unified_plan import inline
from scripts.download_kit import RangeTransport, download_archive, validate_manifest
from tests.test_unified import MemoryTransport
from workbench.core import repository_root
from workbench.image_archive import ImagePartWriter
from workbench.unified import audit_archive, compile_archive, iter_window, segments_for_plan


class SegmentedArchiveTests(unittest.TestCase):
    def fixture(self, base='memory://fixture/'):
        files = {'a': b'alpha data' * 71, 'b': b'beta data' * 89}
        images = []
        def publish(buffer, summary):
            images.append(buffer.getvalue())
            return summary
        writer = ImagePartWriter({'batch': 0, 'acquisition_round': 0}, publish)
        image = b'original image byte fixture'
        url = 'https://images.example/fixture.jpg'
        key = hashlib.sha256(url.encode()).hexdigest()
        writer.add({'key': key, 'url': url, 'source_position': 0, 'status': 'downloaded',
                    'bytes': len(image), 'sha256': hashlib.sha256(image).hexdigest(), 'usable_image': True,
                    'blob_path': 'webshop-images/' + key + '.jpg'}, image)
        writer.finish()
        files['images'] = images[0]
        raw = files['a'] + files['b']
        members = [inline('kit/README.txt', b'Offline kit framing fixture\n'),
                   {'path': 'kit/original/data.bin', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
                    'sources': [{'url': base + name, 'bytes': len(files[name])} for name in ('a', 'b')]},
                   {'path': 'kit/images.tar', 'bytes': len(files['images']), 'sha256': hashlib.sha256(files['images']).hexdigest(),
                    'kind': 'image_archive', 'sources': [{'url': base + 'images', 'bytes': len(files['images'])}]}]
        plan = compile_archive(members)
        remote = {base + name: data for name, data in files.items()}
        checksums = {url: hashlib.sha256(data).hexdigest() for url, data in remote.items()}
        parts = segments_for_plan(plan, checksums)
        data = b''.join(iter_window(plan, 0, plan['archive_bytes'], MemoryTransport(remote), block_bytes=1237))
        manifest = {'format': 'single-tar-segments-v2', 'verified': True, 'archive_bytes': len(data),
                    'archive_sha256': hashlib.sha256(data).hexdigest(), 'parts': parts}
        return plan, manifest, remote, data

    def test_virtual_source_manifest_builds_one_tar_and_audits_nested_images(self):
        plan, manifest, files, data = self.fixture()
        self.assertTrue(any('data' in part for part in manifest['parts']))
        self.assertTrue(any('url' in part for part in manifest['parts']))
        report = audit_archive(plan, manifest['parts'], MemoryTransport(files), block_bytes=1011)
        self.assertEqual(report['archive_sha256'], manifest['archive_sha256'])
        self.assertEqual(report['image_files_verified'], 1)
        self.assertEqual(report['image_archives_verified'], 1)
        broken = dict(manifest, parts=[dict(p) for p in manifest['parts']])
        broken['parts'][0]['data'] = base64.b64encode(b'invalid header').decode()
        with self.assertRaises(ValueError):
            validate_manifest(broken)

    def test_real_http_source_objects_and_embedded_headers_download_without_reupload(self):
        seen = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                payload = objects['http://127.0.0.1:' + str(server.server_port) + self.path.split('?')[0]]
                first, last = map(int, self.headers['Range'].removeprefix('bytes=').split('-'))
                seen.append(self.path.split('?')[0])
                self.send_response(206)
                self.send_header('Content-Range', f'bytes {first}-{last}/{len(payload)}')
                self.send_header('Content-Length', str(last - first + 1))
                self.end_headers()
                self.wfile.write(payload[first:last + 1])
            def log_message(self, *args):
                pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        plan, manifest, objects, expected = self.fixture(f'http://127.0.0.1:{server.server_port}/')
        folder = repository_root() / '.audit/segmented-tests' / str(time.time_ns())
        folder.mkdir(parents=True)
        try:
            output = download_archive(manifest, folder / 'kit.tar', RangeTransport(False), workers=3, block_bytes=997)
            self.assertEqual(output.read_bytes(), expected)
            with tarfile.open(output) as archive:
                self.assertEqual(archive.getnames(), ['kit/README.txt', 'kit/original/data.bin', 'kit/images.tar'])
            self.assertEqual(set(seen), {'/a', '/b', '/images'})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
