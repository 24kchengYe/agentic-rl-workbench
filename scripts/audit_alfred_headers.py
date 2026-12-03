"""Inspect the pinned ALFRED 7z headers without downloading image streams.

Requires py7zr==1.0.0 in an audit environment. Full-file byte readback is a
separate gate; this only checks archive headers, paths and declared sizes.
"""
import argparse
from collections import Counter, OrderedDict
import hashlib
import io
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import py7zr
from scripts.download_kit import RangeTransport
from workbench.core import read_json, repository_root, write_json


class RemoteArchive(io.RawIOBase):
    def __init__(self, item, transport):
        self.item, self.transport, self.position = item, transport, 0
        self.cache = OrderedDict()
        self.block_bytes = 1024 * 1024

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.position

    def seek(self, offset, whence=0):
        target = offset + (0 if whence == 0 else self.position if whence == 1 else self.item['bytes'])
        if target < 0: raise ValueError('Negative archive seek')
        self.position = target
        return target

    def block(self, first):
        if first in self.cache:
            self.cache.move_to_end(first)
            return self.cache[first]
        end = min(first + self.block_bytes, self.item['bytes'])
        data = bytearray()
        for part in self.item['parts']:
            left, right = max(first, part['offset']), min(end, part['offset'] + part['bytes'])
            if right > left:
                data.extend(self.transport.fetch(part['url'], left - part['offset'], right - left, part['bytes']))
        if len(data) != end - first: raise ValueError('Missing archive range')
        self.cache[first] = bytes(data)
        if len(self.cache) > 8: self.cache.popitem(last=False)
        return self.cache[first]

    def read(self, size=-1):
        size = max(0, self.item['bytes'] - self.position) if size < 0 else min(size, max(0, self.item['bytes'] - self.position))
        result = bytearray()
        while len(result) < size:
            first = self.position // self.block_bytes * self.block_bytes
            data = self.block(first)
            offset = self.position - first
            take = min(len(data) - offset, size - len(result))
            if take <= 0: raise ValueError('Archive read did not advance')
            result.extend(data[offset:offset + take])
            self.position += take
        return bytes(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--proxy')
    args = parser.parse_args()
    if args.output.exists(): raise FileExistsError('An existing archive audit is preserved')
    index = repository_root() / 'manifests/expanded-raw-v2a.release.json'
    results, transport = [], RangeTransport(args.proxy)
    for item in read_json(index)['assets']:
        if not item['path'].endswith('.7z'): continue
        with RemoteArchive(item, transport) as source:
            with py7zr.SevenZipFile(source, 'r') as archive:
                files = archive.list()
                encrypted = archive.needs_password()
                if encrypted: raise ValueError('Unexpected encrypted public archive')
        extensions, roots, digest, seen = Counter(), Counter(), hashlib.sha256(), set()
        total, duplicate_paths = 0, 0
        for entry in files:
            if entry.is_directory: continue
            name, size = entry.filename, entry.uncompressed
            extensions[Path(name).suffix.lower() or '(no suffix)'] += 1
            roots['/'.join(name.split('/')[:2])] += 1
            duplicate_paths += name in seen
            seen.add(name)
            total += size
            digest.update((name + '\0' + str(size) + '\n').encode())
        row = {'id': item['id'], 'bytes': item['bytes'], 'sha256': item['sha256'],
               'header_parsed': True, 'header_entries': len(files), 'files': sum(extensions.values()),
               'declared_uncompressed_bytes': total, 'duplicate_file_paths': duplicate_paths,
               'ordered_path_size_sha256': digest.hexdigest(), 'file_extensions': dict(extensions),
               'root_counts': dict(roots)}
        results.append(row)
        print(json.dumps({k: v for k, v in row.items() if k not in ('file_extensions', 'root_counts')}), flush=True)
    write_json(args.output, {'schema_version': 1, 'kind': 'alfred_7z_header_structure_audit',
                            'passed': True, 'py7zr_version': py7zr.__version__,
                            'input_index_sha256': hashlib.sha256(index.read_bytes()).hexdigest(), 'archives': results,
                            'scope': '7z headers, paths and declared uncompressed sizes; content hashes were verified separately'})


if __name__ == '__main__':
    main()
