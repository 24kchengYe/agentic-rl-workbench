"""Acquire additional public source artifacts without changing earlier releases."""
import concurrent.futures
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.download_kit import RangeTransport
from scripts.unified_release import selected_tag
from workbench.core import read_json, repository_root, utc_now, write_json
from workbench.unified import iter_window, plan_digest, VerifiedVolumeReader

PART_BYTES = 1792 * 1024 * 1024


def rate_wait(error):
    remaining = error.headers.get('X-RateLimit-Remaining')
    retry = error.headers.get('Retry-After')
    if error.code == 429 or error.code == 403 and (remaining == '0' or retry):
        seconds = int(retry) if retry and retry.isdigit() else max(5, int(error.headers.get('X-RateLimit-Reset', time.time() + 60)) - int(time.time()) + 2)
        while seconds > 0:
            take = min(30, seconds)
            print(json.dumps({'waiting_for_github_rate_limit_seconds': seconds}), flush=True)
            time.sleep(take)
            seconds -= take
        return True
    return False


def api(method, path, payload=None, missing_ok=False):
    data = json.dumps(payload).encode() if payload is not None else None
    for attempt in range(8):
        request = urllib.request.Request('https://api.github.com/repos/' + os.environ['GH_REPO'] + path,
                    data=data, method=method, headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                    'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404 and missing_ok:
                return None
            if rate_wait(error):
                continue
            if error.code < 500:
                raise RuntimeError('GitHub API operation rejected: HTTP ' + str(error.code)) from None
        except Exception:
            pass
        if attempt < 7:
            time.sleep(min(2 ** attempt, 15))
    raise RuntimeError('GitHub API operation could not complete')


def handles(tag=None):
    return selected_tag(tag).startswith(("expanded-raw-", "expanded-probe-", "expanded-images-"))


def load_plan(tag):
    if tag.startswith("expanded-raw-"):
        return read_json(repository_root() / "manifests" / (tag + ".json"))
    if tag.startswith("expanded-probe-"):
        return read_json(repository_root() / 'manifests' / (tag + '.json'))
    if tag.startswith('expanded-images-'):
        return read_json(repository_root() / 'manifests' / (tag + '.json'))
    raise ValueError("No frozen acquisition plan for this tag")


def raw_jobs(plan):
    if plan.get('group_small_assets'):
        pieces = [{'asset': asset, 'number': number} for asset in plan['assets']
                  for number in range(math.ceil(asset['bytes'] / PART_BYTES))]
        return [{'pieces': pieces[first:first + 8]} for first in range(0, len(pieces), 8)]
    jobs = []
    for asset in plan["assets"]:
        count = math.ceil(asset["bytes"] / PART_BYTES)
        for start in range(0, count, 8):
            jobs.append({"asset": asset, "first": start, "count": min(8, count - start)})
    return jobs


def indices(tag=None):
    plan = load_plan(selected_tag(tag))
    if plan.get('kind') == 'images':
        return list(range(math.ceil(len(plan['shards']) / plan['shards_per_job'])))
    return list(range(len(plan["jobs"] if plan.get("kind") == "discovery" else raw_jobs(plan))))


def release_info(tag):
    return api("GET", "/releases/tags/" + tag)


def raw_label(asset, number):
    return "expanded-plan=" + plan_digest(asset) + ";part=" + str(number) + ";sha256="


def existing_part(release, asset, number, size):
    prefix = raw_label(asset, number)
    found = [a for a in release["assets"] if a.get("label", "").startswith(prefix)
             and a.get("state") == "uploaded" and a.get("size") == size
             and a.get("digest") == "sha256:" + a["label"][len(prefix):]
             and re.fullmatch("[a-f0-9]{64}", a["label"][len(prefix):])]
    if len({a["digest"] for a in found}) > 1:
        raise ValueError("Conflicting public observations retained for " + asset["id"])
    return found[0] if found else None


def upload_named(tag, name, data, label, cached_release=None):
    """Retain failed upload attempts and reuse identical completed objects."""
    release = cached_release if cached_release is not None else release_info(tag)
    size = len(data) if isinstance(data, bytes) else data.getbuffer().nbytes
    digest = hashlib.sha256(data if isinstance(data, bytes) else data.getbuffer()).hexdigest()
    content = io.BytesIO(data) if isinstance(data, bytes) else data
    for attempt in range(8):
        candidates = [a for a in release['assets'] if a.get('label') == label and a.get('state') == 'uploaded']
        for found in candidates:
            if found.get('digest') == 'sha256:' + digest and found['size'] == size:
                return found
        existing = next((a for a in release['assets'] if a['name'] == name), None)
        upload_name = name
        if existing:
            if existing.get('state') == 'uploaded':
                raise FileExistsError('Existing different asset preserved: ' + name)
            suffix, by_name = 1, {a['name'] for a in release['assets']}
            while name + '.attempt-' + str(suffix) in by_name:
                suffix += 1
            upload_name += '.attempt-' + str(suffix)
        if not release['upload_url'].startswith('https://uploads.github.com/'):
            raise ValueError('Unexpected release upload host')
        url = release['upload_url'].split('{', 1)[0] + '?' + urllib.parse.urlencode({'name': upload_name, 'label': label})
        content.seek(0)
        request = urllib.request.Request(url, data=content, method='POST', headers={
            'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Content-Type': 'application/octet-stream',
            'Content-Length': str(size)})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                found = json.load(response)
            for _ in range(6):
                if found.get('digest') == 'sha256:' + digest and found.get('state') == 'uploaded':
                    release['assets'].append(found)
                    return found
                time.sleep(2)
                found = api('GET', '/releases/assets/' + str(found['id']))
            raise ValueError('Uploaded expanded asset checksum differs')
        except urllib.error.HTTPError as error:
            if not rate_wait(error) and error.code not in (409, 422, 500, 502, 503, 504):
                raise RuntimeError('GitHub asset upload rejected: HTTP ' + str(error.code)) from None
        except ValueError:
            raise
        except Exception:
            if attempt == 7:
                raise RuntimeError('Expanded asset upload failed; existing attempts preserved') from None
            time.sleep(min(2 ** attempt, 15))
        fresh = release_info(tag)
        release['assets'] = fresh['assets']
    raise RuntimeError('Expanded asset upload retries exhausted')


def mirror_raw(index, tag):
    plan = load_plan(tag)
    job = raw_jobs(plan)[index]
    pieces = job.get('pieces') or [{'asset': job['asset'], 'number': number}
                                  for number in range(job['first'], job['first'] + job['count'])]
    release = release_info(tag)
    for piece in pieces:
        asset, number = piece['asset'], piece['number']
        virtual = {"archive_bytes": asset["bytes"], "spans": [{"kind": "remote", "offset": 0,
                   "bytes": asset["bytes"], "url": asset["url"], "source_offset": 0,
                   "source_bytes": asset["bytes"]}]}
        start = number * PART_BYTES
        size = min(PART_BYTES, asset["bytes"] - start)
        if existing_part(release, asset, number, size):
            print(json.dumps({"id": asset["id"], "part": number, "status": "already_published"}), flush=True)
            continue
        # The inventory pins immutable object validators where published.
        if asset.get('etag'):
            import requests
            with requests.get(asset["url"], headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
                              stream=True, timeout=(20, 90)) as response:
                response.raise_for_status()
                if response.headers.get("ETag") != asset["etag"]:
                    raise ValueError("Upstream validator changed after inventory")
        data = io.BytesIO()
        digest = hashlib.sha256()
        for block in iter_window(virtual, start, size, RangeTransport(), workers=4):
            data.write(block)
            digest.update(block)
        if data.tell() != size:
            raise ValueError("Raw artifact chunk is incomplete")
        checksum = digest.hexdigest()
        if size == asset["bytes"] and asset.get("sha256") and checksum != asset["sha256"]:
            raise ValueError("Published source checksum does not match")
        name = "expanded." + asset["id"] + ".part-" + str(number).zfill(5)
        result = upload_named(tag, name, data, raw_label(asset, number) + checksum, cached_release=release)
        print(json.dumps({"id": asset["id"], "part": number, "bytes": size, "sha256": checksum,
                          "asset_name": result["name"]}), flush=True)


def finalize_raw(tag, output):
    plan = load_plan(tag)
    release = release_info(tag)
    base = f"https://github.com/{os.environ['GH_REPO']}/releases/download/{tag}/"
    def audit(asset):
        parts = []
        for number, start in enumerate(range(0, asset["bytes"], PART_BYTES)):
            size = min(PART_BYTES, asset["bytes"] - start)
            found = existing_part(release, asset, number, size)
            if not found:
                raise ValueError("Missing published raw part: " + asset["id"] + " " + str(number))
            parts.append({"name": found["name"], "offset": start, "bytes": size,
                          "url": base + found["name"], "sha256": found["digest"].removeprefix("sha256:")})
        raw = VerifiedVolumeReader(parts, RangeTransport(), workers=4)
        md5 = hashlib.md5()
        source_sha1 = hashlib.sha1() if asset.get('source_sha1') else None
        with io.BufferedReader(raw, 4 * 1024 * 1024) as reader:
            for block in iter(lambda: reader.read(16 * 1024 * 1024), b""):
                md5.update(block)
                if source_sha1 is not None:
                    source_sha1.update(block)
        checksum = raw.archive_digest.hexdigest()
        if raw.position != asset["bytes"] or raw.part_index != len(parts):
            raise ValueError("Raw artifact coverage is incomplete")
        if asset.get("sha256") and checksum != asset["sha256"]:
            raise ValueError("Source SHA-256 differs: " + asset["id"])
        if asset.get("md5") and md5.hexdigest() != asset["md5"]:
            raise ValueError("Source MD5 differs: " + asset["id"])
        if source_sha1 is not None and source_sha1.hexdigest() != asset['source_sha1']:
            raise ValueError('Source SHA-1 differs: ' + asset['id'])
        row = {**asset, "sha256": checksum, "observed_md5": md5.hexdigest(), "parts": parts,
               "verified": True, "checksum_origin": asset.get('checksum_origin') or
                   ("publisher" if asset.get("sha256") else "observed_during_acquisition")}
        if source_sha1 is not None:
            row['observed_sha1'] = source_sha1.hexdigest()
        print(json.dumps({"audited": asset["id"], "bytes": asset["bytes"], "sha256": checksum}), flush=True)
        return row
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        assets = list(pool.map(audit, plan["assets"]))
    result = {"schema_version": 1, "format": "expanded-raw-v1", "release": tag,
              "plan_sha256": plan_digest(plan), "producer_commit": os.environ.get("GITHUB_SHA"),
              "created_at": release["created_at"], "verified": True, "assets": assets,
              "scope": "Additional original datasets and visual resources; earlier fixed versions are preserved"}
    output.mkdir(parents=True, exist_ok=True)
    path = output / "expanded-release-index.json"
    write_json(path, result)
    upload_named(tag, path.name, path.read_bytes(), "verified-expanded-plan=" + plan_digest(plan))
    upload_named(tag, "acquisition-plan.json", (json.dumps(plan, indent=2) + "\n").encode(), "expanded-input=" + plan_digest(plan))
    print(json.dumps({"verified": True, "assets": len(assets), "bytes": sum(x["bytes"] for x in assets)}), flush=True)


def mirror(index, tag, output):
    if tag.startswith("expanded-raw-"):
        mirror_raw(index, tag)
    elif tag.startswith('expanded-images-'):
        from scripts.expanded_images import mirror as images
        images(index, tag, output)
    else:
        from scripts.expansion_discovery import mirror as discover
        discover(index, tag, output)


def finalize(tag, output):
    if tag.startswith("expanded-raw-"):
        finalize_raw(tag, output)
    elif tag.startswith('expanded-images-'):
        from scripts.expanded_images import finalize as images_finish
        images_finish(tag, output)
    else:
        from scripts.expansion_discovery import finalize as finish
        finish(tag, output)
