"""A deterministic virtual TAR assembled from already verified release assets."""
import base64
import concurrent.futures
import hashlib
import io
import json
import tarfile
from collections import deque

from .core import safe_path


def compile_archive(members, part_bytes=1900 * 1024 * 1024):
    offset, spans, paths = 0, [], set()

    def add(kind, length, **values):
        nonlocal offset
        if length:
            spans.append({"offset": offset, "bytes": length, "kind": kind, **values})
            offset += length

    for member in members:
        path = member["path"]
        safe_path(".", path)
        if path in paths or member["bytes"] < 0:
            raise ValueError("Duplicate or invalid archive member")
        paths.add(path)
        info = tarfile.TarInfo(path)
        info.size, info.mtime, info.mode = member["bytes"], 0, member.get("mode", 0o644)
        header = info.tobuf(format=tarfile.PAX_FORMAT, encoding="utf-8")
        add("literal", len(header), data=base64.b64encode(header).decode())
        if "data" in member:
            data = base64.b64decode(member["data"], validate=True)
            if len(data) != member["bytes"] or hashlib.sha256(data).hexdigest() != member["sha256"]:
                raise ValueError("Inline archive member differs from its hash")
            add("literal", len(data), data=member["data"])
        else:
            size = 0
            for source in member["sources"]:
                add("remote", source["bytes"], url=source["url"], source_offset=source.get("start", 0),
                    source_bytes=source.get("source_bytes", source["bytes"]))
                size += source["bytes"]
            if size != member["bytes"]:
                raise ValueError("Source pieces omit archive member bytes")
        padding = (-member["bytes"]) % 512
        add("literal", padding, data=base64.b64encode(b"\0" * padding).decode())
    ending = 1024 + (-(offset + 1024)) % tarfile.RECORDSIZE
    add("literal", ending, data=base64.b64encode(b"\0" * ending).decode())
    return {"format": "virtual-tar-v1", "archive_bytes": offset, "part_bytes": part_bytes,
            "members": members, "spans": spans}


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def segments_for_plan(plan, remote_checksums):
    """Reuse existing verified objects; embed only deterministic TAR framing."""
    parts, literal, literal_offset = [], bytearray(), 0
    def flush():
        if literal:
            data = bytes(literal)
            parts.append({'name': 'layout-' + str(len(parts)).zfill(5), 'offset': literal_offset,
                          'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                          'data': base64.b64encode(data).decode()})
            literal.clear()
    for span in plan['spans']:
        if span['kind'] == 'literal':
            if not literal:
                literal_offset = span['offset']
            decoded = base64.b64decode(span['data'], validate=True)
            if len(decoded) != span['bytes']:
                raise ValueError('Literal TAR span has a different size')
            literal.extend(decoded)
        else:
            flush()
            if span['source_offset'] != 0 or span['source_bytes'] != span['bytes']:
                raise ValueError('Whole-object source checksums cannot validate a sliced span')
            digest = remote_checksums.get(span['url'])
            if not digest or len(digest) != 64:
                raise ValueError('A published source object is missing its SHA-256')
            parts.append({'name': 'source-' + str(len(parts)).zfill(5),
                          'display_name': span['url'].rsplit('/', 1)[-1], 'url': span['url'],
                          'offset': span['offset'], 'bytes': span['bytes'], 'sha256': digest})
    flush()
    offset = 0
    for part in parts:
        if part['offset'] != offset:
            raise ValueError('TAR framing leaves a gap or overlap')
        offset += part['bytes']
    if offset != plan['archive_bytes']:
        raise ValueError('TAR framing is incomplete')
    return parts


def windows(plan, start, length, block_bytes):
    end, position = start + length, start
    if start < 0 or length < 0 or end > plan["archive_bytes"]:
        raise ValueError("Archive window is outside the frozen plan")
    for span in plan["spans"]:
        left, right = max(start, span["offset"]), min(end, span["offset"] + span["bytes"])
        if right <= left:
            continue
        if left != position:
            raise ValueError("The archive plan has a gap or overlap")
        while left < right:
            take = min(block_bytes, right - left)
            yield span, left - span["offset"], take
            left += take
            position += take
    if position != end:
        raise ValueError("The archive plan omitted bytes")


def iter_window(plan, start, length, transport, workers=4, block_bytes=32 * 1024 * 1024):
    def read(job):
        span, relative, size = job
        if span["kind"] == "literal":
            return base64.b64decode(span["data"])[relative:relative + size]
        return transport.fetch(span["url"], span["source_offset"] + relative, size, span["source_bytes"])
    jobs = iter(windows(plan, start, length, block_bytes))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque()
        for _ in range(workers):
            job = next(jobs, None)
            if job is not None:
                pending.append(pool.submit(read, job))
        while pending:
            data = pending.popleft().result()
            job = next(jobs, None)
            if job is not None:
                pending.append(pool.submit(read, job))
            yield data


class VerifiedVolumeReader(io.RawIOBase):
    def __init__(self, parts, transport, workers=4, block_bytes=32 * 1024 * 1024):
        self.parts, self.position, self.part_index = parts, 0, 0
        self.archive_digest, self.part_digest = hashlib.sha256(), hashlib.sha256()
        spans, offset = [], 0
        for part in parts:
            if part["offset"] != offset:
                raise ValueError("Volume coverage has a gap or overlap")
            if 'data' in part:
                spans.append({'kind': 'literal', 'offset': offset, 'bytes': part['bytes'], 'data': part['data']})
            else:
                spans.append({"kind": "remote", "offset": offset, "bytes": part["bytes"], "url": part["url"],
                              "source_offset": part.get('source_offset', 0), "source_bytes": part.get('source_bytes', part['bytes'])})
            offset += part["bytes"]
        self.total = offset
        self.blocks = iter(iter_window({"spans": spans, "archive_bytes": offset}, 0, offset,
                                      transport, workers, block_bytes))
        self.current = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, buffer):
        if not self.current:
            self.current = memoryview(next(self.blocks, b""))
        count = min(len(buffer), len(self.current))
        if not count:
            return 0
        data = self.current[:count]
        buffer[:count] = data
        self.current = self.current[count:]
        self.archive_digest.update(data)
        consumed = 0
        while consumed < count:
            part = self.parts[self.part_index]
            end = part["offset"] + part["bytes"]
            take = min(count - consumed, end - self.position)
            self.part_digest.update(data[consumed:consumed + take])
            self.position += take
            consumed += take
            if self.position == end:
                if self.part_digest.hexdigest() != part["sha256"]:
                    raise ValueError("Published volume checksum mismatch: " + part["name"])
                self.part_index += 1
                self.part_digest = hashlib.sha256()
        return count


def audit_archive(plan, parts, transport, workers=4, block_bytes=32 * 1024 * 1024):
    expected, seen = {m["path"]: m for m in plan["members"]}, set()
    image_archives = image_files = image_receipts = unavailable_records = 0
    raw = VerifiedVolumeReader(parts, transport, workers, block_bytes)
    with io.BufferedReader(raw, 4 * 1024 * 1024) as reader:
        with tarfile.open(fileobj=reader, mode="r|", bufsize=4 * 1024 * 1024) as archive:
            for member in archive:
                if not member.isfile() or member.name not in expected or member.name in seen:
                    raise ValueError("Unexpected, duplicated or nonregular TAR member")
                reference = expected[member.name]
                if member.size != reference["bytes"]:
                    raise ValueError("TAR member size mismatch")
                digest = hashlib.sha256()
                with archive.extractfile(member) as source:
                    if reference.get('kind') == 'image_archive':
                        from .image_archive import audit_image_tar
                        nested = audit_image_tar(source, digest)
                        image_archives += 1
                        image_files += nested['downloaded']
                        image_receipts += nested['records']
                        unavailable_records += nested['unavailable']
                    else:
                        for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
                            digest.update(block)
                if digest.hexdigest() != reference["sha256"]:
                    raise ValueError("Original file checksum mismatch: " + member.name)
                seen.add(member.name)
                print(json.dumps({"member_verified": member.name, "bytes": member.size}), flush=True)
        while reader.read(4 * 1024 * 1024):
            pass
        if seen != set(expected) or raw.position != plan["archive_bytes"] or raw.part_index != len(parts):
            raise ValueError("The published archive is incomplete")
        digest = raw.archive_digest.hexdigest()
    return {"verified": True, "archive_sha256": digest, "members_verified": len(seen),
            "archive_bytes": plan["archive_bytes"], "parts_verified": len(parts),
            'image_archives_verified': image_archives, 'image_files_verified': image_files,
            'image_receipts_verified': image_receipts, 'image_unavailable_records': unavailable_records}
