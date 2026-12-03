"""Mirror all enumerated anonymous WebShop image resources in resumable batches."""
from collections import Counter
import gzip
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from scripts.download_kit import RangeTransport
from scripts.expanded_release import api, load_plan, release_info, upload_named
from workbench.core import read_json, repository_root, write_json
from workbench.image_archive import ImageFetcher, ImagePartWriter, ordered_fetch
from workbench.unified import plan_digest


def ensure_dependencies():
    try:
        version = importlib.metadata.version('Pillow')
    except importlib.metadata.PackageNotFoundError:
        version = None
    if version != '12.0.0':
        subprocess.run([sys.executable, '-m', 'pip', 'install', 'Pillow==12.0.0'], check=True)


def parse_label(value):
    fields = value.split(';')
    if fields[0] != 'image-v1':
        return None
    return dict(field.split('=', 1) for field in fields[1:])


def part_label(summary):
    return ('image-v1;input=' + summary['input_sha256'] + ';batch=' + str(summary['batch']) +
            ';a=' + str(summary['acquisition_round']) + ';p=' + str(summary['part']) +
            ';meta=' + str(summary['receipt_offset']) + ':' + str(summary['receipt_bytes']) +
            ';rs=' + summary['receipt_sha256'])


def read_receipts(asset, transport):
    label = parse_label(asset.get('label') or '')
    if label is None:
        raise ValueError('Missing image archive identity')
    offset, size = map(int, label['meta'].split(':'))
    if offset < 0 or size < 0 or offset + size > asset['size'] or size > 64 * 1024 * 1024:
        raise ValueError('Invalid image receipt byte range')
    data = transport.fetch(asset['browser_download_url'], offset, size, asset['size'])
    if hashlib.sha256(data).hexdigest() != label['rs']:
        raise ValueError('Published image receipts checksum differs')
    return [json.loads(line) for line in gzip.decompress(data).splitlines() if line]


def ensure_bucket(name, plan):
    found = api('GET', '/releases/tags/' + name, missing_ok=True)
    marker = 'catalog-sha256=' + plan['source_catalog_sha256']
    if found is None:
        try:
            found = api('POST', '/releases', {'tag_name': name, 'target_commitish': os.environ['GITHUB_SHA'],
                  'name': 'WebShop original image archives ' + name,
                  'prerelease': True, 'draft': False,
                  'body': 'Anonymous WebShop gallery and option image archives. Original third-party image rights and attribution are retained. '
                          'Per-URL outcomes and image SHA-256 receipts are embedded in each TAR.\n\n' + marker})
        except RuntimeError:
            # Two independent matrix jobs may create the same bucket together.
            found = api('GET', '/releases/tags/' + name)
    if marker not in found.get('body', ''):
        raise ValueError('Image archive bucket belongs to a different catalog')
    return found


def load_shard(shard, transport):
    data = transport.fetch(shard['url'], 0, shard['bytes'], shard['bytes'])
    if hashlib.sha256(data).hexdigest() != shard['sha256']:
        raise ValueError('Frozen image URL shard checksum differs')
    rows = [json.loads(line) for line in gzip.decompress(data).splitlines() if line]
    if len(rows) != shard['urls']:
        raise ValueError('Frozen image URL shard denominator differs')
    previous = None
    for row in rows:
        if row['key'] != hashlib.sha256(row['url'].encode()).hexdigest() or previous and row['key'] <= previous:
            raise ValueError('Image URLs are duplicated or differ from their identities')
        previous = row['key']
    return rows


def batch_identity(rows, plan):
    return plan_digest({'catalog_sha256': plan['source_catalog_sha256'],
                        'rows': [{'key': row['key'], 'url': row['url']} for row in rows]})


def acquire_batch(batch, rows, plan, bucket, transport, fetcher):
    identity = batch_identity(rows, plan)
    expected = {row['key']: {**row, 'source_position': index} for index, row in enumerate(rows)}
    states, parts = {}, []
    existing = []
    for asset in bucket['assets']:
        label = parse_label(asset.get('label') or '')
        if (label and label['input'] == identity and int(label['batch']) == batch and asset['state'] == 'uploaded'
                and re.fullmatch(r'sha256:[a-f0-9]{64}', asset.get('digest') or '')):
            existing.append((int(label['a']), int(label['p']), asset))
    for attempt, number, asset in sorted(existing):
        receipts = read_receipts(asset, transport)
        for row in receipts:
            if (row['key'] not in expected or row['url'] != expected[row['key']]['url']
                    or row['source_position'] != expected[row['key']]['source_position']):
                raise ValueError('Resumed image receipt has an unknown input')
            prior = states.get(row['key'])
            if prior and prior['status'] != 'retryable_error' and prior.get('sha256') != row.get('sha256'):
                raise ValueError('Conflicting completed image observations preserved')
            states[row['key']] = row
        parts.append({'name': asset['name'], 'url': asset['browser_download_url'], 'bytes': asset['size'],
                      'sha256': asset['digest'].removeprefix('sha256:'), 'label': asset['label']})
    for attempt in range(plan['max_rounds']):
        pending = [row for key, row in expected.items() if key not in states or
                   states[key]['status'] == 'retryable_error' and states[key]['acquisition_round'] < attempt]
        if not pending:
            continue
        if attempt:
            wait = plan['round_delay_seconds']
            while wait > 0:
                pause = min(30, wait)
                time.sleep(pause)
                wait -= pause
        part_start = 1 + max((number for round_number, number, _ in existing if round_number == attempt), default=-1)
        context = {'schema_version': 1, 'batch': batch, 'input_sha256': identity,
                   'acquisition_round': attempt, 'part_start': part_start,
                   'source_catalog_sha256': plan['source_catalog_sha256']}
        def publish(buffer, summary):
            name = 'webshop-images-batch-' + str(batch).zfill(5) + '-a' + str(attempt) + '-p' + str(summary['part']).zfill(3) + '.tar'
            found = upload_named(bucket['tag_name'], name, buffer, part_label(summary), cached_release=bucket)
            row = {'name': found['name'], 'url': found['browser_download_url'], 'bytes': found['size'],
                   'sha256': found['digest'].removeprefix('sha256:'), 'label': found['label']}
            print(json.dumps({'image_part_published': found['name'], 'batch': batch,
                              'downloaded': summary['downloaded'], 'unavailable': summary['unavailable'], 'pending': summary['pending']}), flush=True)
            return row
        writer = ImagePartWriter(context, publish, plan['archive_target_bytes'])
        count = 0
        for row, data in ordered_fetch(pending, fetcher, plan['workers']):
            row['acquisition_round'] = attempt
            if row['status'] == 'retryable_error' and attempt + 1 == plan['max_rounds']:
                row['status'] = 'unavailable_after_retries'
            states[row['key']] = row
            writer.add(row, data)
            count += 1
            if count % 1024 == 0:
                print(json.dumps({'image_batch': batch, 'round': attempt, 'processed_this_round': count, 'round_total': len(pending)}), flush=True)
        parts.extend(writer.finish())
    if set(states) != set(expected) or any(row['status'] == 'retryable_error' for row in states.values()):
        raise ValueError('Image input accounting is incomplete')
    statuses = Counter(row['status'] for row in states.values())
    codes = Counter(str(row['http_status']) for row in states.values() if row.get('http_status'))
    key_digest = hashlib.sha256('\n'.join(sorted(expected)).encode()).hexdigest()
    usable = sum(row['status'] == 'downloaded' and row.get('usable_image', False) for row in states.values())
    return {'batch': batch, 'input_sha256': identity, 'input_urls': len(rows), 'terminal_urls': len(states),
            'input_key_sha256': key_digest, 'terminal_key_sha256': hashlib.sha256('\n'.join(sorted(states)).encode()).hexdigest(),
            'downloaded': statuses['downloaded'], 'usable_images': usable, 'statuses': dict(statuses), 'http_failures': dict(codes),
            'downloaded_image_bytes': sum(row.get('bytes', 0) for row in states.values() if row['status'] == 'downloaded'),
            'parts': parts}


def mirror(index, tag, output):
    plan = load_plan(tag)
    release = release_info(tag)
    name = 'image-job-' + str(index).zfill(4) + '.json'
    label = 'image-job-plan=' + plan_digest(plan) + ';job=' + str(index)
    if any(asset['name'] == name and asset.get('label') == label and asset['state'] == 'uploaded' for asset in release['assets']):
        print('Completed image job is already published: ' + str(index), flush=True)
        return
    ensure_dependencies()
    transport = RangeTransport()
    fetcher = ImageFetcher(attempts=plan['attempts_per_round'])
    buckets, batches = {}, []
    first = index * plan['shards_per_job']
    for shard_number in range(first, min(first + plan['shards_per_job'], len(plan['shards']))):
        rows = load_shard(plan['shards'][shard_number], transport)
        if plan.get('fixture_limit'):
            rows = rows[:plan['fixture_limit']]
        for position in range(0, len(rows), plan['batch_urls']):
            batch = shard_number * (plan['urls_per_shard'] // plan['batch_urls']) + position // plan['batch_urls']
            bucket_name = plan['bucket_prefix'] + '-' + str(batch // plan['batches_per_bucket']).zfill(3)
            if bucket_name not in buckets:
                buckets[bucket_name] = ensure_bucket(bucket_name, plan)
            batches.append(acquire_batch(batch, rows[position:position + plan['batch_urls']], plan, buckets[bucket_name], transport, fetcher))
    result = {'schema_version': 1, 'complete': True, 'job': index, 'plan_sha256': plan_digest(plan),
              'producer_commit': os.environ.get('GITHUB_SHA'), 'created_at': release['created_at'],
              'diagnostic_fixture': bool(plan.get('fixture_limit')), 'batches': batches,
              'input_urls': sum(row['input_urls'] for row in batches), 'downloaded': sum(row['downloaded'] for row in batches),
              'usable_images': sum(row['usable_images'] for row in batches)}
    if plan.get('fixture_limit') and result['usable_images'] == 0:
        raise RuntimeError('Real transport fixture did not obtain any usable images; full acquisition is gated')
    data = (json.dumps(result, indent=2) + '\n').encode()
    upload_named(tag, name, data, label, cached_release=release)
    print(json.dumps({k: v for k, v in result.items() if k != 'batches'}), flush=True)


def finalize(tag, output):
    plan = load_plan(tag)
    release = release_info(tag)
    by_name = {asset['name']: asset for asset in release['assets'] if asset['state'] == 'uploaded'}
    transport, batches = RangeTransport(), []
    jobs = (len(plan['shards']) + plan['shards_per_job'] - 1) // plan['shards_per_job']
    for number in range(jobs):
        asset = by_name.get('image-job-' + str(number).zfill(4) + '.json')
        if not asset:
            raise ValueError('Image job is missing: ' + str(number))
        data = transport.fetch(asset['browser_download_url'], 0, asset['size'], asset['size'])
        if asset['digest'] != 'sha256:' + hashlib.sha256(data).hexdigest():
            raise ValueError('Image job report checksum differs')
        report = json.loads(data)
        if not report['complete'] or report['plan_sha256'] != plan_digest(plan):
            raise ValueError('Image job report does not belong to this plan')
        batches.extend(report['batches'])
    if len({row['batch'] for row in batches}) != len(batches):
        raise ValueError('Duplicate logical image batch')
    expected = (sum(min(shard['urls'], plan['fixture_limit']) for shard in plan['shards']) if plan.get('fixture_limit')
                else sum(shard['urls'] for shard in plan['shards']))
    if sum(row['input_urls'] for row in batches) != expected:
        raise ValueError('Image source denominator differs')
    assets = {}
    for row in batches:
        if row['terminal_urls'] != row['input_urls'] or row['terminal_key_sha256'] != row['input_key_sha256']:
            raise ValueError('Image terminal coverage differs from the frozen input')
        for part in row['parts']:
            bucket = part['url'].split('/releases/download/', 1)[1].split('/', 1)[0]
            if bucket not in assets:
                assets[bucket] = {a['name']: a for a in release_info(bucket)['assets']}
            found = assets[bucket].get(part['name'])
            if not found or found['state'] != 'uploaded' or found['size'] != part['bytes'] or found.get('digest') != 'sha256:' + part['sha256']:
                raise ValueError('Published image archive identity differs')
    statuses, codes = Counter(), Counter()
    for row in batches:
        statuses.update(row['statuses'])
        codes.update(row['http_failures'])
    result = {'schema_version': 1, 'format': 'webshop-image-archives-v1', 'complete_input_accounting': True,
              'diagnostic_fixture': bool(plan.get('fixture_limit')), 'plan_sha256': plan_digest(plan),
              'source_catalog_sha256': plan['source_catalog_sha256'], 'created_at': release['created_at'],
              'input_urls': expected, 'downloaded': statuses['downloaded'], 'usable_images': sum(row['usable_images'] for row in batches),
              'statuses': dict(statuses), 'http_failures': dict(codes), 'batches': sorted(batches, key=lambda row: row['batch']),
              'image_bytes': sum(row['downloaded_image_bytes'] for row in batches),
              'post_publication_byte_audit': 'Pending whole-kit readback; this index first verifies source accounting and server asset digests'}
    output.mkdir(parents=True, exist_ok=True)
    path = output / 'webshop-image-acquisition-index.json'
    write_json(path, result)
    upload_named(tag, path.name, path.read_bytes(), 'image-accounting-plan=' + plan_digest(plan))
    print(json.dumps({k: v for k, v in result.items() if k != 'batches'}), flush=True)
