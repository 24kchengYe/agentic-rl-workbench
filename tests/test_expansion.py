import hashlib
import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from scripts import expanded_release as release
from tests.test_unified import MemoryTransport
from workbench.core import repository_root


class ExpansionTests(unittest.TestCase):
    def test_matrix_covers_every_large_source_chunk_once(self):
        assets = [{'id': 'large', 'bytes': release.PART_BYTES * 20 + 1}, {'id': 'small', 'bytes': 33}]
        covered = [(job['asset']['id'], number) for job in release.raw_jobs({'assets': assets})
                   for number in range(job['first'], job['first'] + job['count'])]
        self.assertEqual(covered, [('large', n) for n in range(21)] + [('small', 0)])

    def test_published_audit_checks_source_checksum_before_activation(self):
        payload = b'original public benchmark source bytes\n' * 100
        digest = hashlib.sha256(payload).hexdigest()
        asset = {'id': 'fixture', 'path': 'original/fixture.bin', 'url': 'https://upstream/fixture',
                 'bytes': len(payload), 'md5': hashlib.md5(payload).hexdigest()}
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
