"""Inspect frozen public dataset structures without altering benchmark files.

Install the recorded pyarrow==20.0.0 (Parquet) or ijson==3.3.0 (ZIP) in an audit
environment. Cached observations are reused only for the same source SHA-256.
"""
import argparse
import concurrent.futures
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ijson
from scripts.download_kit import RangeTransport, download_archive

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output-folder', type=Path, required=True)
parser.add_argument('--proxy')
args = parser.parse_args()
folder = args.output_folder.resolve()
folder.mkdir(parents=True, exist_ok=True)
output = folder / 'original-qa-zip-structure.json'
if output.exists(): raise SystemExit('Existing original QA audit is preserved')
raw = json.loads((root / 'manifests/expanded-raw-v2a.release.json').read_text(encoding='utf-8'))
discovery = json.loads((root / 'evidence/preparation/expanded-source-discovery-v2.json').read_text(encoding='utf-8'))
items = [x for x in raw['assets'] if x['id'] in ('2wiki-data', '2wiki-data-ids', '2wiki-data-ids-april7')]
if not items:
    items = [x for x in raw['assets'] if '2wiki' in x['id'] and x['path'].endswith('.zip') and 'para' not in x['path']]
items += [x for x in discovery['acquired'] if x.get('id') == 'musique-official-data']
if len(items) != 4: raise RuntimeError('Original QA archive denominator differs')


def inspect(item):
    checkpoint = folder / (item['id'] + '-structure.json')
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_text(encoding='utf-8'))
        if saved['sha256'] != item['sha256']: raise ValueError('Source checkpoint identity differs')
        return saved
    destination = folder / item['id'] / Path(item['path']).name
    manifest = {'format': 'single-tar-split-v1', 'verified': True, 'archive_bytes': item['bytes'],
                'archive_sha256': item['sha256'], 'parts': [dict(p) for p in item['parts']]}
    download_archive(manifest, destination, RangeTransport(args.proxy), workers=2)
    members = []
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip() is not None: raise ValueError('Original archive ZIP CRC failed')
        for info in archive.infolist():
            if info.is_dir(): continue
            row = {'path': info.filename, 'bytes': info.file_size, 'compressed_bytes': info.compress_size}
            row['crc_verified'] = True
            is_qa_split = (info.filename.endswith('.jsonl') or
                           Path(info.filename).name in ('train.json', 'dev.json', 'test.json'))
            if is_qa_split and not info.filename.startswith('__MACOSX/'):
                count, with_answer, empty_answers, duplicate_ids, ids, keys = 0, 0, 0, 0, set(), set()
                with archive.open(info) as source:
                    records = (json.loads(line) for line in source if line.strip()) if info.filename.endswith('.jsonl') else ijson.items(source, 'item')
                    for record in records:
                        if not isinstance(record, dict): raise ValueError('QA record is not an object')
                        keys.update(record)
                        key = record.get('_id', record.get('id'))
                        if key is not None:
                            duplicate_ids += key in ids
                            ids.add(key)
                        with_answer += 'answer' in record
                        empty_answers += 'answer' in record and record['answer'] in ('', None, [])
                        count += 1
                row.update(rows=count, unique_ids=len(ids), duplicate_id_records=duplicate_ids, answer_field_records=with_answer,
                           empty_answer_records=empty_answers, fields=sorted(keys), crc_verified=True)
                print(json.dumps({'archive': item['id'], 'member': info.filename, 'rows': count}), flush=True)
                if '2wiki' in item['id']:
                    expected = 167454 if Path(info.filename).name == 'train.json' else 12576
                    if Path(info.filename).name in ('train.json', 'dev.json', 'test.json') and count != expected:
                        raise RuntimeError('Original 2Wiki split count differs from author release')
            members.append(row)
    result = {'id': item['id'], 'bytes': item['bytes'], 'sha256': item['sha256'],
              'whole_archive_sha256_verified': True, 'members': members}
    with checkpoint.open('x', encoding='utf-8') as writer: writer.write(json.dumps(result, indent=2) + '\n')
    return result


with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    results = list(pool.map(inspect, items))
report = {'schema_version': 1, 'kind': 'original_qa_zip_structure_audit', 'passed': True,
          'ijson_version': ijson.__version__, 'archives': results,
          'scope': 'Whole archive SHA-256, ZIP metadata and streamed original split parsing/CRC; versions are retained separately'}
with output.open('x', encoding='utf-8', newline='\n') as writer:
    writer.write(json.dumps(report, indent=2) + '\n')
print(json.dumps({'passed': True, 'archives': len(results), 'output': str(output)}), flush=True)
