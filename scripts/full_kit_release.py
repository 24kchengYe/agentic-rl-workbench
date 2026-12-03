"""Audit a single TAR backed by existing immutable public release objects."""
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.download_kit import RangeTransport, validate_manifest
from scripts.expanded_release import release_info, upload_named
from scripts.unified_release import selected_tag
from workbench.core import read_json, repository_root, write_json
from workbench.unified import audit_archive, plan_digest, segments_for_plan


def handles(tag=None):
    return selected_tag(tag).startswith('offline-kit-v2')


def load_plan(tag=None):
    version = selected_tag(tag).removeprefix('offline-kit-')
    if not version.startswith('v2') or '/' in version or '\\' in version:
        raise ValueError('Unsupported full-kit version')
    return read_json(repository_root() / 'manifests' / ('full-kit-plan-' + version + '.json'))


def indices():
    return [0]


def check_release(tag, plan):
    release = release_info(tag)
    if tag != plan['release_tag'] or ('plan-sha256=' + plan_digest(plan)) not in release.get('body', ''):
        raise ValueError('The release does not declare this frozen full-kit plan')
    return release


def mirror(index, tag):
    if index != 0:
        raise ValueError('A segmented package has one preflight job')
    plan = load_plan(tag)
    check_release(tag, plan)
    parts = segments_for_plan(plan, plan['remote_sha256'])
    # This job only validates the frozen layout. The workflow finalizer has the
    # longer runner budget and streams every source byte before publication.
    print(json.dumps({'preflight': True, 'plan_sha256': plan_digest(plan),
                      'members': len(plan['members']), 'segments': len(parts),
                      'archive_bytes': plan['archive_bytes']}), flush=True)


def make_manifest(plan, parts, result, release_created_at):
    coverage = plan['image_coverage']
    if (not result['verified'] or result['members_verified'] != len(plan['members']) or
            result['image_archives_verified'] != coverage['archive_files'] or
            result['image_files_verified'] != coverage['downloaded']):
        raise ValueError('The readback does not cover the frozen image archive denominator')
    if result['image_unavailable_records'] != coverage['unavailable']:
        raise ValueError('The image exclusion denominator differs from the acquisition index')
    manifest = {'schema_version': 2, 'format': 'single-tar-segments-v2',
                'archive_name': plan['archive_name'], 'parts': parts,
                'release': plan['release_tag'], 'code_commit': plan['code_commit'],
                'producer_commit': os.environ.get('GITHUB_SHA'),
                'producer_run_id': os.environ.get('GITHUB_RUN_ID'),
                'plan_sha256': plan_digest(plan), 'created_at': release_created_at,
                'members': [{k: m[k] for k in ('path', 'bytes', 'sha256', 'kind') if k in m}
                            for m in plan['members']],
                'image_coverage': coverage, 'diagnostic_fixture': plan.get('diagnostic_fixture', False),
                'audit_scope': 'Every source object, every outer TAR member and every nested image blob '
                               'was streamed and SHA-256 checked against the frozen inventories and receipts',
                **result}
    validate_manifest(manifest)
    return manifest


def finalize(tag, output):
    plan = load_plan(tag)
    release = check_release(tag, plan)
    parts = segments_for_plan(plan, plan['remote_sha256'])
    result = audit_archive(plan, parts, RangeTransport(), workers=8)
    manifest = make_manifest(plan, parts, result, release['created_at'])
    output.mkdir(parents=True, exist_ok=True)
    path = output / 'manifest.json'
    write_json(path, manifest)
    script = (repository_root() / 'scripts/download_kit.py').read_text(encoding='utf-8')
    script = script.replace('/offline-kit-v1/manifest.json', '/' + tag + '/manifest.json')
    script = script.replace('default="agentic-rl-offline-kit.tar"',
                            'default=' + json.dumps(plan['archive_name']))
    label = 'verified-plan=' + plan_digest(plan)
    for name, data in [('manifest.json', path.read_bytes()), ('download_kit.py', script.encode())]:
        upload_named(tag, name, data, label, cached_release=release)
    print(json.dumps({'release': tag, 'manifest_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                      **result}), flush=True)
