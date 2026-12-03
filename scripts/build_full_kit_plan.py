"""Freeze full-library identities, then add a separately frozen source bundle."""
import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_unified_plan import inline
from workbench.core import read_json, repository_root, write_json
from workbench.unified import compile_archive, plan_digest, segments_for_plan

BASE = 'https://github.com/24kchengYe/agentic-rl-workbench/releases/download/'


def inventory(root, fixture=False):
    members, checksums, registered = [], {}, []

    def source(url, size, digest):
        if url in checksums and checksums[url] != digest:
            raise ValueError('Conflicting published source identity')
        checksums[url] = digest
        return {'url': url, 'bytes': size}

    def add(item, path=None, kind=None):
        pieces = item.get('parts') or [item]
        sources = [source(p['url'], p['bytes'], p['sha256']) for p in pieces]
        member = {'path': path or 'assets/' + item['path'], 'bytes': item['bytes'],
                  'sha256': item['sha256'], 'sources': sources}
        if kind:
            member['kind'] = kind
        members.append(member)
        registered.append({k: v for k, v in item.items() if k != 'parts'})

    original = read_json(root / 'manifests/release-index.json')
    for asset in original['assets']:
        for chunk in asset['chunks']:
            source(BASE + 'assets-2026-12-02/' + chunk['file'], chunk['bytes'], chunk['sha256'])
    for folder in ('wheelhouses', 'extras'):
        for path in sorted((root / 'manifests' / folder).glob('*.bundle.json')):
            for part in read_json(path)['parts']:
                source(BASE + 'assets-2026-12-02/' + part['name'], part['bytes'], part['sha256'])
    old_prefix = 'agentic-rl-offline-kit/'
    for member in read_json(root / 'manifests/unified-plan.json')['members']:
        relative = member['path'].removeprefix(old_prefix)
        if relative in ('README.txt', 'prepare.py', 'source/project.bundle'):
            continue
        if fixture and (member['bytes'] > 512 * 1024 or 'sources' not in member):
            continue
        item = copy.deepcopy(member)
        item['path'] = relative
        members.append(item)

    if not fixture:
        amendment = read_json(root / 'evidence/preparation/expanded-checksum-provenance-amendment-v2.json')
        affected = set(amendment['affected_asset_ids'])
        for tag in ('expanded-raw-v2a', 'expanded-raw-v2b', 'expanded-raw-v2c'):
            published = read_json(root / 'manifests' / (tag + '.release.json'))
            if not published['verified']:
                raise ValueError('A raw acquisition has not passed readback')
            for item in published['assets']:
                item = copy.deepcopy(item)
                if tag == 'expanded-raw-v2b' and item['id'] in affected:
                    item['checksum_origin'] = 'observed_from_pinned_commit_during_inventory'
                    item['provenance_amendment'] = 'expanded-checksum-provenance-amendment-v2.json'
                add(item)
        discovery = read_json(root / 'evidence/preparation/expanded-source-discovery-v2.json')
        for item in discovery['acquired']:
            if item['status'] != 'verified':
                raise ValueError('An author source artifact was not verified')
            path = 'assets/' + item['path'] if 'path' in item else 'assets/downloads/author-sources/' + item['name']
            add(item, path)
        for item in read_json(root / 'evidence/preparation/bamboogle-author-exports-v2.json')['assets']:
            add(item)
        image_inputs = read_json(root / 'manifests/webshop-image-inputs-v2.json')
        for shard in image_inputs['shards']:
            add(shard, 'assets/downloads/webshop/images/url-inventory/' + shard['name'])
        invalid = dict(image_inputs['invalid_references'])
        invalid['url'] = BASE + 'expanded-probe-v2/' + invalid['name']
        add(invalid, 'assets/downloads/webshop/images/url-inventory/' + invalid['name'])

    image_path = root / 'manifests' / ('webshop-image-acquisition-v2-fixture.json' if fixture else
                                     'webshop-image-acquisition-v2.json')
    images = read_json(image_path)
    if (not images['complete_input_accounting'] or images['diagnostic_fixture'] != fixture or
            images['input_urls'] != sum(images['statuses'].values())):
        raise ValueError('Image source accounting is incomplete')
    image_parts = []
    for batch in images['batches']:
        for part in batch['parts']:
            add(part, 'assets/downloads/webshop/images/archives/' + part['name'], 'image_archive')
            image_parts.append(part)
    coverage = {'input_urls': images['input_urls'], 'downloaded': images['downloaded'],
                'usable_images': images['usable_images'], 'statuses': images['statuses'],
                'unavailable': sum(n for state, n in images['statuses'].items() if state.startswith('unavailable_')),
                'archive_files': len(image_parts), 'image_bytes': images['image_bytes']}
    if coverage['downloaded'] + coverage['unavailable'] != coverage['input_urls']:
        raise ValueError('Some image inputs still have no terminal outcome')
    names = [m['path'] for m in members]
    if len(set(names)) != len(names):
        raise ValueError('An expanded asset would overwrite another version')
    # Keep only objects actually referenced by this inventory (fixture filters
    # deliberately omit most of the original resources).
    used = {s['url'] for m in members for s in m.get('sources', [])}
    return {'schema_version': 2, 'format': 'full-library-inputs-v2',
            'diagnostic_fixture': fixture, 'members': members,
            'remote_sha256': {url: checksums[url] for url in sorted(used)},
            'expanded_source_records': registered, 'image_coverage': coverage,
            'scope': 'Unchanged v1 text runtime plus public original QA/author sources, visual assets, '
                     'all catalog image URL outcomes and declared accessible corpus representations'}


def freeze_plan(root, lock, code, release):
    prefix = 'agentic-rl-offline-kit-v2/' if not lock['diagnostic_fixture'] else 'agentic-rl-offline-kit-v2-fixture/'
    instructions = (
        'Agentic RL full offline library: ALFWorld, Search-QA (Search-R1), WebShop\n\n'
        'This is the optional full research library, including large original/visual resources.\n'
        'Normal text Agentic RL experiments do not require all these files or all product images.\n'
        'Versions, source URLs, licenses and terminal image outcomes remain explicit.\n\n'
        'After extracting this TAR, run: python prepare.py\n'
        'On Ubuntu 22.04 x86_64: python prepare.py --install-environments\n'
        'No Internet access is used by prepare.py. The three supplied environments target\n'
        'text interaction. Follow agentic-rl-workbench/docs/offline.md for materialization.\n'
        'See docs/full-library.md for optional original QA, 7-Zip, simulator and image assets.\n'
        'Image TARs contain original bytes and compressed per-URL receipts; raw HTML/images\n'
        'and underlying Wikipedia/product content retain their original rights.\n'
        'See metadata/expanded-exclusions-v2.json for inaccessible originals and version differences.\n'
    ).encode()
    prepare = (root / 'scripts/prepare_unified.py').read_text(encoding='utf-8').replace('__CODE_COMMIT__', code['commit']).encode()
    members = [inline(prefix + 'README.txt', instructions), inline(prefix + 'prepare.py', prepare, 0o755)]
    members.append({'path': prefix + 'source/project.bundle', 'bytes': code['bytes'],
                    'sha256': code['sha256'], 'sources': [{'url': code['url'], 'bytes': code['bytes']}]})
    for item in lock['members']:
        member = copy.deepcopy(item)
        member['path'] = prefix + member['path']
        members.append(member)
    metadata = ['manifests/expanded-assets.lock.json', 'manifests/webshop-image-inputs-v2.json',
                'manifests/webshop-image-acquisition-v2.json', 'manifests/expanded-hf-snapshots-v2.json',
                'evidence/preparation/expanded-exclusions-v2.json',
                'evidence/preparation/expanded-checksum-provenance-amendment-v2.json',
                'evidence/preparation/expanded-source-discovery-v2.json',
                'evidence/preparation/bamboogle-author-exports-v2.json',
                'evidence/preparation/hf-parquet-structure.json',
                'evidence/preparation/original-qa-zip-structure.json',
                'evidence/preparation/wiki2017-mirror-format.json',
                'evidence/preparation/alfred-7z-headers.json',
                'evidence/preparation/metadata-input-lineage-v2.json']
    if lock['diagnostic_fixture']:
        metadata = ['manifests/webshop-image-acquisition-v2-fixture.json']
    for name in metadata:
        members.append(inline(prefix + 'metadata/' + Path(name).name, (root / name).read_bytes()))
    plan = compile_archive(members)
    checksums = dict(lock['remote_sha256'])
    checksums[code['url']] = code['sha256']
    plan.update(release_tag=release, code_commit=code['commit'],
                archive_name=('agentic-rl-offline-kit-v2-fixture.tar' if lock['diagnostic_fixture'] else
                              'agentic-rl-offline-kit-v2.tar'),
                diagnostic_fixture=lock['diagnostic_fixture'], remote_sha256=checksums,
                image_coverage=lock['image_coverage'], scope=lock['scope'])
    parts = segments_for_plan(plan, checksums)
    if len(json.dumps(parts).encode()) > 14 * 1024 * 1024:
        raise ValueError('The frozen segments exceed the downloader manifest budget')
    return plan


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='command', required=True)
    gather = sub.add_parser('inventory')
    gather.add_argument('--fixture', action='store_true')
    gather.add_argument('--output', type=Path, required=True)
    freeze = sub.add_parser('plan')
    freeze.add_argument('--inventory', type=Path, required=True)
    freeze.add_argument('--code', type=Path, required=True, help='Frozen source bundle JSON receipt')
    freeze.add_argument('--release-tag', required=True)
    freeze.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('An existing frozen input is preserved; choose a new version')
    root = repository_root()
    result = (inventory(root, args.fixture) if args.command == 'inventory' else
              freeze_plan(root, read_json(args.inventory), read_json(args.code), args.release_tag))
    write_json(args.output, result)
    print(json.dumps({'members': len(result['members']), 'bytes': sum(m['bytes'] for m in result['members']),
                      'plan_sha256': plan_digest(result)}))


if __name__ == '__main__':
    main()
