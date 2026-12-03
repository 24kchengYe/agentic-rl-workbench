"""Inspect frozen public dataset structures without altering benchmark files.

Install the recorded pyarrow==20.0.0 (Parquet) or ijson==3.3.0 (ZIP) in an audit
environment. Cached observations are reused only for the same source SHA-256.
"""
import argparse
import concurrent.futures
import fnmatch
import hashlib
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pyarrow
import pyarrow.parquet as pq
from scripts.download_kit import RangeTransport

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output-folder', type=Path, required=True)
parser.add_argument('--proxy')
args = parser.parse_args()
destination = args.output_folder.resolve()
destination.mkdir(parents=True, exist_ok=True)
output = destination / 'hf-parquet-structure.json'
if output.exists():
    raise SystemExit('Existing audit is preserved')
index_path = root / 'manifests/expanded-raw-v2b.release.json'
snapshots_path = root / 'manifests/expanded-hf-snapshots-v2.json'
index = json.loads(index_path.read_text(encoding='utf-8'))
snapshots = json.loads(snapshots_path.read_text(encoding='utf-8'))['snapshots']
transport = RangeTransport(args.proxy)


class RemoteFile(io.RawIOBase):
    def __init__(self, item):
        super().__init__()
        self.item, self.position = item, 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.position
    def seek(self, offset, whence=0):
        target = offset + (0 if whence == 0 else self.position if whence == 1 else self.item['bytes'])
        if target < 0: raise ValueError('Negative seek')
        self.position = target
        return target
    def read(self, length=-1):
        length = min(self.item['bytes'] - self.position, length) if length >= 0 else self.item['bytes'] - self.position
        if length <= 0: return b''
        blocks = []
        end = self.position + length
        for part in self.item['parts']:
            left, right = max(self.position, part['offset']), min(end, part['offset'] + part['bytes'])
            if right > left:
                blocks.append(transport.fetch(part['url'], left - part['offset'], right - left, part['bytes']))
        data = b''.join(blocks)
        if len(data) != length: raise ValueError('Incomplete source file coverage')
        self.position += length
        return data


def inspect(item):
    cache = destination / 'parquet-footers'
    cache.mkdir(exist_ok=True)
    checkpoint = cache / (item['id'] + '.json')
    if checkpoint.exists():
        result = json.loads(checkpoint.read_text(encoding='utf-8'))
        if result['sha256'] != item['sha256']:
            raise ValueError('Existing footer checkpoint has another file identity')
        return result
    with RemoteFile(item) as source:
        try:
            parquet = pq.ParquetFile(source)
        except Exception as error:
            print(json.dumps({'metadata_failed': item['id'], 'error_type': type(error).__name__}), flush=True)
            raise
        relative = item['url'].split('/resolve/' + item['source_commit'] + '/', 1)[1]
        result = {'id': item['id'], 'repository': item['source_repository'], 'commit': item['source_commit'],
                  'file': relative, 'sha256': item['sha256'], 'bytes': item['bytes'],
                  'rows': parquet.metadata.num_rows, 'row_groups': parquet.metadata.num_row_groups,
                  'schema': str(parquet.schema_arrow), 'top_level_columns': parquet.schema_arrow.names}
    with checkpoint.open('x', encoding='utf-8') as writer:
        writer.write(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'parquet': item['id'], 'rows': result['rows']}), flush=True)
    return result


items = [item for item in index['assets'] if item['path'].endswith('.parquet')]
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(inspect, items))
checks = []
for snapshot in snapshots:
    card = snapshot['card_data'] or {}
    infos = card.get('dataset_info', [])
    infos = infos if isinstance(infos, list) else [infos]
    configs = {c['config_name']: c for c in card.get('configs', [])}
    own = [r for r in results if r['repository'] == snapshot['repository']]
    if not own: continue
    matched = set()
    if not infos and snapshot['repository'] == 'xanhho/2WikiMultihopQA':
        for result in own:
            stem = Path(result['file']).stem
            expected = 167454 if stem == 'train' else 12576
            if result['rows'] != expected: raise RuntimeError('2Wiki Parquet differs from original author ZIP row denominator')
            checks.append({'repository': snapshot['repository'], 'commit': snapshot['commit'], 'config': 'original',
                           'split': stem, 'files': 1, 'rows': result['rows'], 'reference_rows': expected,
                           'row_reference': 'original_author_zip', 'passed': True})
            matched.add(result['id'])
    for info in infos:
        name = info.get('config_name', 'default')
        config = configs.get(name, {})
        for split in info.get('splits', []):
            split_name = split['name']
            patterns = []
            for group in config.get('data_files', []):
                if group['split'] == split_name:
                    patterns.extend(group['path'] if isinstance(group['path'], list) else [group['path']])
            if not patterns:
                patterns = [name + '/' + split_name + '-*.parquet', 'data/' + split_name + '-*.parquet']
            found = [r for r in own if any(fnmatch.fnmatchcase(r['file'], p) for p in patterns)]
            total = sum(r['rows'] for r in found)
            expected = split.get('num_examples')
            if expected is not None and (total != expected or not found and expected != 0):
                raise RuntimeError('Pinned card and Parquet row count differ: ' + snapshot['repository'] + '/' + name + '/' + split_name)
            matched.update(r['id'] for r in found)
            checks.append({'repository': snapshot['repository'], 'commit': snapshot['commit'], 'config': name,
                           'split': split_name, 'files': len(found), 'rows': total, 'card_rows': expected,
                           'row_count_compared': expected is not None,
                           'source_status': 'published_files' if found else 'card_entry_without_published_files', 'passed': True})
    if matched != {r['id'] for r in own}:
        raise RuntimeError('Unaccounted Parquet files in ' + snapshot['repository'])
report = {'schema_version': 1, 'kind': 'parquet_footer_structure_audit', 'passed': True,
          'pyarrow_version': pyarrow.__version__, 'release_index_sha256': hashlib.sha256(index_path.read_bytes()).hexdigest(),
          'snapshot_manifest_sha256': hashlib.sha256(snapshots_path.read_bytes()).hexdigest(),
          'snapshot_manifest_canonical_sha256': hashlib.sha256(json.dumps(
              json.loads(snapshots_path.read_bytes()), sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
          'scope': 'Footer row counts, row groups and original-field schemas; full-file SHA-256 readback is recorded separately',
          'parquet_files': len(results), 'split_checks': checks, 'files': results}
with output.open('x', encoding='utf-8', newline='\n') as writer:
    writer.write(json.dumps(report, indent=2) + '\n')
print(json.dumps({'output': str(output), 'parquet_files': len(results), 'split_checks': len(checks)}), flush=True)
