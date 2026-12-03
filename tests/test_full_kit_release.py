import copy
import unittest

from scripts.full_kit_release import make_manifest
from tests import test_segmented_archive as segmented_fixtures
from tests.test_unified import MemoryTransport
from workbench.unified import audit_archive


class FullKitPublicationTests(unittest.TestCase):
    def test_publication_requires_all_nested_images_and_exclusion_counts(self):
        plan, draft, objects, _ = segmented_fixtures.SegmentedArchiveTests().fixture()
        plan.update(release_tag='offline-kit-v2-fixture', archive_name='fixture.tar',
                    code_commit='fixture-code', image_coverage={'archive_files': 1, 'downloaded': 1,
                                                               'unavailable': 0})
        result = audit_archive(plan, draft['parts'], MemoryTransport(objects))
        published = make_manifest(plan, draft['parts'], result, 'frozen-release-date')
        self.assertEqual(published['image_files_verified'], 1)
        self.assertEqual(published['format'], 'single-tar-segments-v2')
        broken = copy.deepcopy(result)
        broken['image_files_verified'] = 0
        with self.assertRaises(ValueError):
            make_manifest(plan, draft['parts'], broken, 'frozen-release-date')
        broken = copy.deepcopy(result)
        broken['image_unavailable_records'] = 1
        with self.assertRaises(ValueError):
            make_manifest(plan, draft['parts'], broken, 'frozen-release-date')


if __name__ == '__main__':
    unittest.main()
