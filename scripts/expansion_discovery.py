"""Anonymous source discovery and exhaustive full-catalog image enumeration."""
import concurrent.futures
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from urllib.parse import urlsplit
import zipfile

from scripts.download_kit import RangeTransport
from scripts.expanded_release import release_info, upload_named
from workbench.core import read_json, repository_root, utc_now, write_json
from workbench.unified import VerifiedVolumeReader, plan_digest
from workbench.webshop_index import iter_json_array

URLS_PER_SHARD = 32768


def normalized_image_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if value.startswith('//'):
        value = 'https:' + value
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            return None
    except ValueError:
        return None
    return value


def image_references(value, field='', image_field=False):
    """Include gallery, variant thumbnails and embedded catalog image URLs."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from image_references(item, field + '.' + key, image_field or 'image' in key.lower())
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from image_references(item, field + '[' + str(index) + ']', image_field)
    elif image_field:
        yield field, value
    elif isinstance(value, str):
        for match in re.finditer(r'https?://(?:m\.media-amazon\.com|images-na\.ssl-images-amazon\.com)/images/[^\s\"\'<>]+', value):
            yield field, match.group()


def enumerate_image_urls(products, connection, invalid):
    connection.execute('CREATE TABLE images (key TEXT PRIMARY KEY, url TEXT NOT NULL UNIQUE)')
    connection.execute('PRAGMA journal_mode=OFF')
    products_count = references = invalid_references = 0
    for product in products:
        products_count += 1
        for field, original in image_references(product):
            references += 1
            url = normalized_image_url(original)
            if not url:
                invalid.write(json.dumps({'asin': product.get('asin'), 'field': field,
                                          'reason': 'invalid_or_empty_url', 'value': original}) + '\n')
                invalid_references += 1
                continue
            key = hashlib.sha256(url.encode('utf-8')).hexdigest()
            connection.execute('INSERT OR IGNORE INTO images VALUES (?, ?)', (key, url))
        if products_count % 10000 == 0:
            connection.commit()
        if products_count % 100000 == 0:
            print(json.dumps({'catalog_products_scanned': products_count, 'image_references_seen': references}), flush=True)
    connection.commit()
    unique = connection.execute('SELECT count(*) FROM images').fetchone()[0]
    return {'products': products_count, 'image_references': references,
            'invalid_image_references': invalid_references, 'unique_public_url_candidates': unique}


def enumerate_webshop(tag, output):
    output.mkdir(parents=True, exist_ok=True)
    release = release_info(tag)
    if any(x['name'] == 'webshop-image-inventory.json' and x['state'] == 'uploaded' for x in release['assets']):
        print('Completed full-catalog image inventory is already published', flush=True)
        return
    index = read_json(repository_root() / 'manifests/release-index.json')
    source = next(a for a in index['assets'] if a['id'] == 'webshop-products-full')
    offset = 0
    parts = []
    base = 'https://github.com/' + os.environ['GH_REPO'] + '/releases/download/' + index['release'] + '/'
    for part in source['chunks']:
        parts.append({'name': part['file'], 'url': base + part['file'], 'offset': offset,
                      'bytes': part['bytes'], 'sha256': part['sha256']})
        offset += part['bytes']
    raw = VerifiedVolumeReader(parts, RangeTransport(), workers=4)
    database = sqlite3.connect(output / ('image-urls-' + str(time.time_ns()) + '.sqlite'))
    invalid_path = output / 'webshop-invalid-image-references.jsonl.gz'
    with invalid_path.open('wb') as binary:
        with gzip.GzipFile(filename='', fileobj=binary, mode='wb', mtime=0) as compressed:
            with io.TextIOWrapper(compressed, encoding='utf-8') as invalid:
                with io.TextIOWrapper(io.BufferedReader(raw, 4 * 1024 * 1024), encoding='utf-8') as text:
                    counts = enumerate_image_urls(iter_json_array(text), database, invalid)
    if raw.position != source['bytes'] or raw.archive_digest.hexdigest() != source['sha256']:
        raise ValueError('Full original WebShop catalog checksum mismatch')
    shards = []
    cursor = database.execute('SELECT key, url FROM images ORDER BY key')
    while True:
        rows = cursor.fetchmany(URLS_PER_SHARD)
        if not rows:
            break
        name = 'webshop-image-urls-' + str(len(shards)).zfill(4) + '.jsonl.gz'
        content = ''.join(json.dumps({'key': key, 'url': url}, separators=(',', ':')) + '\n' for key, url in rows).encode()
        data = gzip.compress(content, mtime=0)
        found = upload_named(tag, name, data, 'image-input-catalog=' + source['sha256'])
        shards.append({'name': found['name'], 'urls': len(rows), 'bytes': len(data),
                       'sha256': hashlib.sha256(data).hexdigest(),
                       'url': 'https://github.com/' + os.environ['GH_REPO'] + '/releases/download/' + tag + '/' + found['name']})
    database.close()
    invalid_data = invalid_path.read_bytes()
    upload_named(tag, invalid_path.name, invalid_data, 'image-input-catalog=' + source['sha256'])
    result = {'schema_version': 1, 'status': 'enumerated_not_downloaded', 'source_catalog_sha256': source['sha256'],
              'source_catalog_bytes': source['bytes'], 'source_catalog_verified': True,
              'created_at': release['created_at'], **counts, 'shards': shards,
              'invalid_references': {'name': invalid_path.name, 'bytes': len(invalid_data),
                                     'sha256': hashlib.sha256(invalid_data).hexdigest()},
              'normalization': 'Trim surrounding whitespace, resolve protocol-relative HTTPS URLs; original catalog is preserved',
              'image_scope': 'All gallery images, customization option thumbnails and embedded Amazon image URLs in every full-catalog product',
              'rights': 'Image URLs originate in WebShop; images and product content retain their original third-party rights'}
    write_json(output / 'webshop-image-inventory.json', result)
    upload_named(tag, 'webshop-image-inventory.json', (output / 'webshop-image-inventory.json').read_bytes(),
                 'image-input-catalog=' + source['sha256'])
    print(json.dumps({k: v for k, v in result.items() if k not in ('shards',)}), flush=True)


def probe_sources(tag, output):
    import requests
    if any(x['name'] == 'expanded-source-discovery.json' and x['state'] == 'uploaded' for x in release_info(tag)['assets']):
        print('Completed anonymous source discovery is already published', flush=True)
        return
    plan = read_json(repository_root() / 'manifests' / (tag + '.json'))
    output.mkdir(parents=True, exist_ok=True)
    local = threading.local()
    def probe(item):
        if not hasattr(local, 'session'):
            local.session = requests.Session()
            local.session.trust_env = False
        attempts = []
        for attempt in range(2):
            try:
                with local.session.get(item['url'], headers={'Range': 'bytes=0-0', 'Accept-Encoding': 'identity'},
                                       stream=True, timeout=(12, 25)) as response:
                    row = {'http_status': response.status_code, 'content_type': response.headers.get('Content-Type'),
                           'content_range': response.headers.get('Content-Range'), 'content_length': response.headers.get('Content-Length'),
                           'etag': response.headers.get('ETag'), 'last_modified': response.headers.get('Last-Modified'),
                           'publisher_hash': response.headers.get('x-goog-hash'), 'prefix_hex': next(response.iter_content(32), b'').hex()}
                    attempts.append(row)
                    if response.status_code not in (429, 500, 502, 503, 504):
                        break
            except Exception as error:
                attempts.append({'error_type': type(error).__name__})
            if attempt == 0:
                time.sleep(3)
        result = {**item, 'anonymous': True, 'attempts': attempts}
        print(json.dumps({'probed': item['id'], 'result': attempts[-1]}), flush=True)
        return result
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        probes = list(pool.map(probe, plan['urls']))
    acquired, unavailable = [], []
    for source in plan['source_archives']:
        record = dict(source)
        try:
            url = 'https://codeload.github.com/' + source['repository'] + '/zip/' + source['commit']
            response = requests.get(url, timeout=(20, 120))
            response.raise_for_status()
            data = response.content
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                expected = {x['path']: x for x in source['tree'] if x['type'] == 'blob'}
                seen = set()
                for entry in archive.infolist():
                    if entry.is_dir():
                        continue
                    relative = entry.filename.split('/', 1)[1]
                    if relative not in expected:
                        raise ValueError('Unexpected source archive member')
                    item = expected[relative]
                    digest = hashlib.sha1(('blob ' + str(entry.file_size) + '\0').encode())
                    with archive.open(entry) as reader:
                        for block in iter(lambda: reader.read(1024 * 1024), b''):
                            digest.update(block)
                    if digest.hexdigest() != item['sha'] or entry.file_size != item['size']:
                        raise ValueError('Source Git blob identity differs')
                    seen.add(relative)
                if seen != set(expected):
                    raise ValueError('Source archive omits tracked files')
            name = source['repository'].replace('/', '--') + '-' + source['commit'] + '.zip'
            found = upload_named(tag, name, data, 'source-commit=' + source['commit'])
            record = {k: v for k, v in source.items() if k != 'tree'}
            record.update(status='verified', name=found['name'], bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                          url='https://github.com/' + os.environ['GH_REPO'] + '/releases/download/' + tag + '/' + found['name'],
                          upstream_url=url, tracked_files_verified=len(seen), format='zip')
            acquired.append(record)
        except Exception as error:
            record = {k: v for k, v in source.items() if k != 'tree'}
            record.update(status='failed', error_type=type(error).__name__)
            unavailable.append(record)
        print(json.dumps({k: v for k, v in record.items() if k != 'tree'}), flush=True)
    for item in plan.get('gdrive_files', []):
        import gdown
        record = dict(item)
        destination = output / item['filename']
        try:
            result = gdown.download(id=item['gdrive_id'], output=str(destination), quiet=True,
                                    use_cookies=False, resume=True)
            if not result or not destination.is_file():
                raise RuntimeError('Anonymous Drive download did not supply a file')
            members = []
            if item.get('format', 'zip') == 'zip':
                with zipfile.ZipFile(destination) as archive:
                    bad = archive.testzip()
                    if bad:
                        raise ValueError('ZIP CRC failed')
                    members = [{'path': x.filename, 'bytes': x.file_size} for x in archive.infolist() if not x.is_dir()]
                record['zip_crc_verified'] = True
            elif item['format'] == 'jsonl':
                records = 0
                with destination.open(encoding='utf-8') as reader:
                    for line in reader:
                        if not line.strip():
                            continue
                        if not isinstance(json.loads(line), dict):
                            raise ValueError('Expected original JSONL object records')
                        records += 1
                if not records:
                    raise ValueError('Original JSONL file is empty')
                record['jsonl_records'] = records
            from scripts.expanded_release import PART_BYTES
            total, digest, parts = 0, hashlib.sha256(), []
            with destination.open('rb') as reader:
                while True:
                    data = reader.read(PART_BYTES)
                    if not data:
                        break
                    name = item['filename'] if destination.stat().st_size <= PART_BYTES else item['filename'] + '.part-' + str(len(parts)).zfill(4)
                    found = upload_named(tag, name, data, 'public-drive-id=' + item['gdrive_id'])
                    parts.append({'name': found['name'], 'offset': total, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                                  'url': 'https://github.com/' + os.environ['GH_REPO'] + '/releases/download/' + tag + '/' + found['name']})
                    digest.update(data)
                    total += len(data)
            record.update(status='verified', bytes=total, sha256=digest.hexdigest(), parts=parts, members=members)
            acquired.append(record)
        except Exception as error:
            record.update(status='unavailable_anonymously_or_transient', error_type=type(error).__name__)
            unavailable.append(record)
        print(json.dumps({k: v for k, v in record.items() if k != 'members'}), flush=True)
    result = {'schema_version': 1, 'created_at': utc_now(), 'plan_sha256': plan_digest(plan),
              'producer_commit': os.environ.get('GITHUB_SHA'), 'probes': probes,
              'acquired': acquired, 'unavailable': unavailable,
              'note': 'Network failures are not automatically classified as access restrictions; public mirrors must be checked'}
    path = output / 'expanded-source-discovery.json'
    write_json(path, result)
    upload_named(tag, path.name, path.read_bytes(), 'source-inventory-plan=' + plan_digest(plan))


def mirror(index, tag, output):
    plan = read_json(repository_root() / 'manifests' / (tag + '.json'))
    job = plan['jobs'][index]
    if job == 'urls':
        probe_sources(tag, output)
    elif job == 'webshop-images':
        enumerate_webshop(tag, output)
    else:
        raise ValueError('Discovery job is outside frozen enumeration')


def finalize(tag, output):
    release = release_info(tag)
    names = {x['name'] for x in release['assets'] if x['state'] == 'uploaded'}
    plan = read_json(repository_root() / 'manifests' / (tag + '.json'))
    expected = {'urls': 'expanded-source-discovery.json', 'webshop-images': 'webshop-image-inventory.json'}
    if not {expected[job] for job in plan['jobs']}.issubset(names):
        raise ValueError('Discovery outputs are incomplete')
    print(json.dumps({'discovery_complete': True, 'release': tag}), flush=True)
