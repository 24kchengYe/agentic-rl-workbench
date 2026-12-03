#!/usr/bin/env python3
"""Standard-library downloader: release volumes -> one verified TAR, with resume."""
import argparse
import base64
import concurrent.futures
import contextlib
import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_MANIFEST = "https://github.com/24kchengYe/agentic-rl-workbench/releases/download/offline-kit-v1/manifest.json"
BLOCK = 32 * 1024 * 1024


class RangeTransport:
    def __init__(self, proxy=None):
        self.proxy = proxy
        self.cache, self.lock = {}, threading.Lock()
        self.local = threading.local()

    def opener(self):
        if not hasattr(self.local, "opener"):
            handler = (urllib.request.ProxyHandler({}) if self.proxy is False else
                       urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy}) if self.proxy else urllib.request.ProxyHandler())
            self.local.opener = urllib.request.build_opener(handler)
        return self.local.opener

    def resolve(self, url):
        with self.lock:
            cached = self.cache.get(url)
            if cached and cached[1] > time.monotonic():
                return cached[0]
        separator = "&" if "?" in url else "?"
        request = urllib.request.Request(url + separator + "kit_nonce=" + str(time.time_ns()),
                                         headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"})
        with self.opener().open(request, timeout=90) as response:
            direct = response.geturl()
            response.read(1)
        with self.lock:
            self.cache[url] = (direct, time.monotonic() + 600)
        return direct

    def fetch(self, url, start, length, total):
        if not length:
            return b""
        last = start + length - 1
        for attempt in range(6):
            try:
                request = urllib.request.Request(self.resolve(url), headers={
                    "Range": f"bytes={start}-{last}", "Accept-Encoding": "identity"})
                with self.opener().open(request, timeout=120) as response:
                    if response.status == 206:
                        if response.headers.get("Content-Range") != f"bytes {start}-{last}/{total}":
                            raise ValueError("Unexpected Content-Range")
                    elif not (response.status == 200 and start == 0 and length == total):
                        raise ValueError("The server did not return the requested byte range")
                    data = response.read(length + 1)
                if len(data) != length:
                    raise ValueError("Incomplete range response")
                return data
            except Exception:
                with self.lock:
                    self.cache.pop(url, None)
                if attempt == 5:
                    raise RuntimeError("Range transfer failed; rerun the same command to resume") from None
                time.sleep(min(2 ** attempt, 15))


def region_hash(path, offset, length):
    digest = hashlib.sha256()
    with Path(path).open("rb") as reader:
        reader.seek(offset)
        while length:
            data = reader.read(min(4 * 1024 * 1024, length))
            if not data:
                raise ValueError("The partial archive is truncated")
            digest.update(data)
            length -= len(data)
    return digest


def validate_manifest(manifest):
    if manifest.get("format") not in ("single-tar-split-v1", "single-tar-segments-v2") or not manifest.get("verified"):
        raise ValueError("This archive has not passed its publishing audit")
    offset, names = 0, set()
    for part in manifest["parts"]:
        if part["offset"] != offset or part["bytes"] <= 0 or part["name"] in names:
            raise ValueError("Missing, duplicated or overlapping volumes")
        if not re.fullmatch(r"[0-9a-f]{64}", part.get("sha256", "")):
            raise ValueError("A volume checksum is missing")
        if 'data' in part:
            literal = base64.b64decode(part['data'], validate=True)
            if len(literal) != part['bytes'] or hashlib.sha256(literal).hexdigest() != part['sha256']:
                raise ValueError('An embedded TAR header differs from its checksum')
        elif (not isinstance(part.get('url'), str) or part.get('source_offset', 0) < 0 or
              part.get('source_offset', 0) + part['bytes'] > part.get('source_bytes', part['bytes'])):
            raise ValueError('A source segment is invalid')
        names.add(part["name"])
        offset += part["bytes"]
    if offset != manifest["archive_bytes"] or not re.fullmatch(r"[0-9a-f]{64}", manifest.get("archive_sha256", "")):
        raise ValueError("Archive size or checksum is invalid")


@contextlib.contextmanager
def exclusive_download(path):
    """Keep a reusable lock file; the OS releases the lock after a crash."""
    with Path(str(path) + ".lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Another downloader is already writing this output") from None
        yield


def download_archive(manifest, output, transport=None, workers=4, block_bytes=BLOCK):
    validate_manifest(manifest)
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    transport = transport or RangeTransport()
    with exclusive_download(output):
        if output.exists():
            if output.stat().st_size == manifest["archive_bytes"] and region_hash(output, 0, manifest["archive_bytes"]).hexdigest() == manifest["archive_sha256"]:
                print("Already verified: " + str(output))
                return output
            raise FileExistsError("Existing output differs and will not be overwritten")
        partial = Path(str(output) + ".downloading")
        journal = Path(str(output) + ".resume.jsonl")
        identity = {"archive_sha256": manifest["archive_sha256"], "archive_bytes": manifest["archive_bytes"]}
        latest = {}
        if partial.exists():
            if not journal.is_file() or partial.stat().st_size != manifest["archive_bytes"]:
                raise FileExistsError("Unrecognized partial file is preserved")
            lines = journal.read_text(encoding="utf-8").splitlines()
            if not lines or json.loads(lines[0]) != identity:
                raise ValueError("Resume journal belongs to a different archive")
            for line in lines[1:]:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue  # A crash can interrupt the final append.
                if "part" in row:
                    latest[row["part"]] = row
        else:
            if journal.exists():
                raise FileExistsError("An existing resume journal is preserved")
            with journal.open("x", encoding="utf-8", newline="\n") as writer:
                writer.write(json.dumps(identity) + "\n")
            with partial.open("xb") as writer:
                writer.truncate(manifest["archive_bytes"])
        journal_lock = threading.Lock()

        def checkpoint(index, count, digest, done=False):
            row = {"part": index, "bytes": count, "prefix_sha256": digest.hexdigest(), "done": done}
            with journal_lock, journal.open("a", encoding="utf-8", newline="\n") as writer:
                # Leading newline isolates an incomplete previous write after a crash.
                writer.write("\n" + json.dumps(row) + "\n")

        def transfer(index):
            part = manifest["parts"][index]
            literal = base64.b64decode(part['data']) if 'data' in part else None
            previous = latest.get(index, {})
            have = previous.get("bytes", 0)
            digest = hashlib.sha256()
            if not 0 <= have <= part["bytes"]:
                have = 0
            if have:
                digest = region_hash(partial, part["offset"], have)
                if digest.hexdigest() != previous.get("prefix_sha256") or (have == part["bytes"] and digest.hexdigest() != part["sha256"]):
                    have, digest = 0, hashlib.sha256()
            with partial.open("r+b") as writer:
                writer.seek(part["offset"] + have)
                while have < part["bytes"]:
                    length = min(block_bytes, part["bytes"] - have)
                    data = (literal[have:have + length] if literal is not None else
                            transport.fetch(part['url'], part.get('source_offset', 0) + have,
                                            length, part.get('source_bytes', part['bytes'])))
                    if len(data) != length:
                        raise ValueError('A TAR segment is incomplete')
                    writer.write(data)
                    writer.flush()
                    digest.update(data)
                    have += length
                    checkpoint(index, have, digest)
                if digest.hexdigest() != part["sha256"]:
                    raise ValueError("Volume checksum mismatch; partial archive and journal retained")
                checkpoint(index, have, digest, done=True)
            if literal is None:
                print(f"Verified segment {index + 1}/{len(manifest['parts'])}: {part.get('display_name', part['name'])}", flush=True)

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(transfer, range(len(manifest["parts"]))))
        print("Checking complete archive SHA-256...", flush=True)
        if region_hash(partial, 0, manifest["archive_bytes"]).hexdigest() != manifest["archive_sha256"]:
            raise ValueError("Whole-archive checksum mismatch; partial archive retained")
        if output.exists():
            raise FileExistsError("An output appeared during transfer and is preserved")
        partial.rename(output)
        print("Complete: " + str(output), flush=True)
        return output


def main():
    parser = argparse.ArgumentParser(description="Download and merge the complete offline kit into one TAR")
    parser.add_argument("--output", default="agentic-rl-offline-kit.tar")
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST, help="Published HTTPS manifest URL or a local JSON file")
    parser.add_argument("--proxy", help="Optional HTTP proxy URL")
    parser.add_argument("--workers", type=int, choices=range(1, 17), default=4)
    args = parser.parse_args()
    transport = RangeTransport(args.proxy)
    if args.manifest.startswith(("https://", "http://")):
        with transport.opener().open(args.manifest + ("&" if "?" in args.manifest else "?") + "kit_nonce=" + str(time.time_ns()), timeout=60) as response:
            data = response.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError('The published manifest exceeds its supported size')
            manifest = json.loads(data)
    else:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    download_archive(manifest, args.output, transport, args.workers)


if __name__ == "__main__":
    main()
