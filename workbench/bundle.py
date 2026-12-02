"""Checksummed split archives for disconnected machines and GitHub Releases."""

import hashlib
import io
import json
import shutil
import tarfile
from pathlib import Path

from .core import read_json, safe_path, sha256, utc_now, write_json


class SplitWriter:
    def __init__(self, folder, prefix, chunk_bytes):
        if chunk_bytes < 1024:
            raise ValueError("Archive parts must be at least 1024 bytes")
        self.folder, self.prefix, self.chunk_bytes = Path(folder), prefix, chunk_bytes
        self.folder.mkdir(parents=True, exist_ok=True)
        self.parts, self.stream, self.digest, self.size = [], None, None, 0

    def _open(self):
        name = self.prefix + ".tar.part-" + str(len(self.parts) + 1).zfill(5)
        path = safe_path(self.folder, name)
        self.stream = path.open("xb")
        self.digest = hashlib.sha256()
        self.size = 0
        self.name = name

    def _close(self):
        if self.stream is not None:
            self.stream.close()
            self.parts.append({"name": self.name, "bytes": self.size, "sha256": self.digest.hexdigest()})
            self.stream = None

    def write(self, content):
        content = memoryview(content)
        total = len(content)
        while content:
            if self.stream is None:
                self._open()
            take = min(len(content), self.chunk_bytes - self.size)
            data, content = content[:take], content[take:]
            self.stream.write(data)
            self.digest.update(data)
            self.size += take
            if self.size == self.chunk_bytes:
                self._close()
        return total

    def flush(self):
        if self.stream:
            self.stream.flush()

    def close(self):
        self._close()


class JoinedReader(io.RawIOBase):
    def __init__(self, paths):
        self.paths = iter(paths)
        self.stream = None

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            if self.stream is None:
                try:
                    self.stream = next(self.paths).open("rb")
                except StopIteration:
                    return 0
            count = self.stream.readinto(buffer)
            if count:
                return count
            self.stream.close()
            self.stream = None

    def close(self):
        if self.stream:
            self.stream.close()
        super().close()


def pack(storage, members, output, prefix, chunk_bytes=1900 * 1024 * 1024):
    if not members:
        raise ValueError("Cannot pack an empty profile")
    output = Path(output)
    manifest_path = output / (prefix + ".bundle.json")
    if manifest_path.exists():
        raise FileExistsError("Refusing to overwrite an existing bundle manifest")
    # Validate every required input before creating any archive part.
    inventory = []
    for member in members:
        path = safe_path(storage, member["path"])
        if not path.is_file() or not member.get("sha256"):
            raise RuntimeError("Missing or unlocked asset: " + member["path"])
        if sha256(path) != member["sha256"]:
            raise RuntimeError("Input checksum mismatch: " + member["path"])
        inventory.append({"path": member["path"], "bytes": path.stat().st_size, "sha256": member["sha256"]})
    writer = SplitWriter(output, prefix, chunk_bytes)
    try:
        with tarfile.open(fileobj=writer, mode="w|") as archive:
            for record in inventory:
                archive.add(safe_path(storage, record["path"]), arcname=record["path"], recursive=False)
    finally:
        writer.close()
    metadata = {"schema_version": 1, "prefix": prefix, "created_at": utc_now(),
                "format": "tar-split", "parts": writer.parts, "files": inventory}
    write_json(manifest_path, metadata)
    return manifest_path


def unpack(manifest_path, destination):
    manifest_path = Path(manifest_path)
    metadata = read_json(manifest_path)
    paths = []
    for record in metadata["parts"]:
        path = safe_path(manifest_path.parent, record["name"])
        if not path.is_file() or path.stat().st_size != record["bytes"] or sha256(path) != record["sha256"]:
            raise RuntimeError("Missing or corrupt archive part: " + record["name"])
        paths.append(path)
    expected = {record["path"]: record for record in metadata["files"]}
    if len(expected) != len(metadata["files"]):
        raise ValueError("Duplicate members in bundle manifest")
    # Reject traversal in the inventory before writing any content.
    for name in expected:
        safe_path(destination, name)
    seen = set()
    with io.BufferedReader(JoinedReader(paths)) as joined:
        with tarfile.open(fileobj=joined, mode="r|") as archive:
            for member in archive:
                if not member.isfile() or member.issym() or member.islnk():
                    raise ValueError("Only regular files are accepted in an offline bundle")
                if member.name not in expected or member.name in seen:
                    raise ValueError("Unexpected or duplicate archive member: " + member.name)
                seen.add(member.name)
                record = expected[member.name]
                if member.size != record["bytes"]:
                    raise ValueError("Archive member size mismatch")
                target = safe_path(destination, member.name)
                if target.exists():
                    if target.is_file() and sha256(target) == record["sha256"]:
                        continue
                    raise FileExistsError("Refusing to replace existing file: " + str(target))
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = Path(str(target) + ".importing")
                with archive.extractfile(member) as source, partial.open("xb") as sink:
                    shutil.copyfileobj(source, sink, 4 * 1024 * 1024)
                if sha256(partial) != record["sha256"]:
                    raise RuntimeError("Extracted checksum mismatch; incomplete file retained")
                partial.rename(target)
    if seen != set(expected):
        raise RuntimeError("Archive omitted declared files: " + repr(sorted(set(expected) - seen)))
    return {"imported_files": len(seen), "verified": True}

