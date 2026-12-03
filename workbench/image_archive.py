"""Anonymous image acquisition with bounded concurrency and auditable TAR parts."""
from collections import deque
import concurrent.futures
import gzip
import hashlib
import io
import ipaddress
import json
import socket
import tarfile
import threading
import time
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET
from .core import safe_path


class ImageFetcher:
    def __init__(self, attempts=3, proxy=None, allow_private=False):
        import requests
        from PIL import Image
        self.requests, self.Image = requests, Image
        self.Image.MAX_IMAGE_PIXELS = None
        self.attempts, self.proxy, self.allow_private = attempts, proxy, allow_private
        self.local, self.hosts, self.lock = threading.local(), set(), threading.Lock()

    def session(self):
        if not hasattr(self.local, 'session'):
            session = self.requests.Session()
            session.trust_env = False
            session.headers.update({'Accept-Encoding': 'identity'})
            if self.proxy:
                session.proxies.update(http=self.proxy, https=self.proxy)
            self.local.session = session
        return self.local.session

    def check_public(self, url):
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Not an anonymous public HTTP URL')
        if self.allow_private:
            return
        with self.lock:
            if parsed.hostname in self.hosts:
                return
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80), type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
            raise ValueError('Nonpublic network address')
        with self.lock:
            self.hosts.add(parsed.hostname)

    def describe(self, data, content_type):
        try:
            with self.Image.open(io.BytesIO(data)) as image:
                fmt, dimensions = image.format, image.size
                image.verify()
            extension = {'JPEG': 'jpg', 'PNG': 'png', 'GIF': 'gif', 'WEBP': 'webp',
                         'TIFF': 'tiff', 'BMP': 'bmp', 'ICO': 'ico', 'AVIF': 'avif'}.get(fmt, 'img')
            return {'usable_image': True, 'image_format': fmt, 'dimensions': list(dimensions), 'extension': extension}
        except Exception:
            if b'<svg' in data[:2048].lower():
                try:
                    root = ET.fromstring(data)
                    if root.tag.rsplit('}', 1)[-1] == 'svg':
                        return {'usable_image': True, 'image_format': 'SVG', 'extension': 'svg'}
                except ET.ParseError:
                    pass
            if content_type.lower().startswith('image/') and not data[:256].lstrip().lower().startswith((b'<html', b'<!doctype html')):
                return {'usable_image': False, 'image_format': 'unrecognized_or_corrupt', 'extension': 'bin'}
            return None

    def __call__(self, item):
        began = time.monotonic()
        attempts = []
        record = {'key': item['key'], 'url': item['url'], 'source_position': item['source_position']}
        for number in range(self.attempts):
            try:
                current, response = item['url'], None
                for redirects in range(7):
                    self.check_public(current)
                    response = self.session().get(current, stream=True, allow_redirects=False, timeout=(10, 25))
                    if response.status_code in (301, 302, 303, 307, 308) and response.headers.get('Location'):
                        next_url = urljoin(current, response.headers['Location'])
                        response.close()
                        current = next_url
                        continue
                    break
                else:
                    raise ValueError('Redirect limit exceeded')
                with response:
                    status = response.status_code
                    attempt = {'attempt': number + 1, 'http_status': status, 'final_host': urlsplit(current).hostname,
                               'content_type': response.headers.get('Content-Type', ''), 'redirects': redirects}
                    attempts.append(attempt)
                    if status == 200:
                        data = response.content
                        declared = response.headers.get('Content-Length')
                        if declared and declared.isdigit() and not response.headers.get('Content-Encoding') and int(declared) != len(data):
                            raise self.requests.ConnectionError('Incomplete response')
                        image = self.describe(data, attempt['content_type'])
                        if image is None:
                            return {**record, 'status': 'unavailable_non_image_response', 'attempts': attempts}, None
                        result = {**record, 'status': 'downloaded', 'bytes': len(data),
                                  'sha256': hashlib.sha256(data).hexdigest(), **image,
                                  'content_type': attempt['content_type'], 'attempts': attempts,
                                  'elapsed_ms': round((time.monotonic() - began) * 1000)}
                        result['blob_path'] = 'webshop-images/' + item['key'][:2] + '/' + item['key'] + '.' + image['extension']
                        return result, data
                    if status in (400, 401, 403, 404, 405, 410, 451):
                        return {**record, 'status': 'unavailable_http', 'http_status': status, 'attempts': attempts}, None
                    wait = response.headers.get('Retry-After', '')
                    delay = int(wait) if wait.isdigit() else min(2 ** number, 8)
                    while delay > 0:
                        pause = min(30, delay)
                        time.sleep(pause)
                        delay -= pause
            except ValueError as error:
                return {**record, 'status': 'unavailable_invalid_public_url', 'reason': str(error), 'attempts': attempts}, None
            except Exception as error:
                attempts.append({'attempt': number + 1, 'error_type': type(error).__name__})
                if number + 1 < self.attempts:
                    time.sleep(min(2 ** number, 5))
        return {**record, 'status': 'retryable_error', 'attempts': attempts}, None


def ordered_fetch(items, fetcher, workers):
    jobs = iter(items)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque()
        for _ in range(workers):
            item = next(jobs, None)
            if item is not None:
                pending.append(pool.submit(fetcher, item))
        while pending:
            result = pending.popleft().result()
            item = next(jobs, None)
            if item is not None:
                pending.append(pool.submit(fetcher, item))
            yield result


def add_bytes(archive, buffer, name, data):
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(data), 0, 0o644
    offset = buffer.tell() + len(info.tobuf(format=tarfile.PAX_FORMAT))
    archive.addfile(info, io.BytesIO(data))
    return offset


class ImagePartWriter:
    def __init__(self, context, publish, target_bytes=1536 * 1024 * 1024):
        self.context, self.publish, self.target_bytes = context, publish, target_bytes
        self.parts, self.records = [], []
        self.buffer = io.BytesIO()
        self.archive = tarfile.open(fileobj=self.buffer, mode='w', format=tarfile.PAX_FORMAT)

    def add(self, record, data):
        if self.records and self.buffer.tell() + (len(data) if data else 0) + 16 * 1024 * 1024 > self.target_bytes:
            self.seal()
        if data is not None:
            if hashlib.sha256(data).hexdigest() != record['sha256'] or len(data) != record['bytes']:
                raise ValueError('Image buffer does not match its receipt')
            add_bytes(self.archive, self.buffer, record['blob_path'], data)
        self.records.append(record)

    def seal(self):
        if not self.records:
            return
        receipt = gzip.compress(''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in self.records).encode(), mtime=0)
        offset = add_bytes(self.archive, self.buffer, '.image-receipts.jsonl.gz', receipt)
        summary = {**self.context, 'part': self.context.get('part_start', 0) + len(self.parts), 'records': len(self.records),
                   'downloaded': sum(r['status'] == 'downloaded' for r in self.records),
                   'unusable_downloaded': sum(r['status'] == 'downloaded' and not r.get('usable_image', False) for r in self.records),
                   'pending': sum(r['status'] == 'retryable_error' for r in self.records),
                   'unavailable': sum(r['status'].startswith('unavailable_') for r in self.records),
                   'image_bytes': sum(r.get('bytes', 0) for r in self.records if r['status'] == 'downloaded'),
                   'receipt_offset': offset, 'receipt_bytes': len(receipt), 'receipt_sha256': hashlib.sha256(receipt).hexdigest()}
        add_bytes(self.archive, self.buffer, '.image-summary.json', (json.dumps(summary, sort_keys=True) + '\n').encode())
        self.archive.close()
        summary['archive_bytes'] = self.buffer.tell()
        summary['archive_sha256'] = hashlib.sha256(self.buffer.getbuffer()).hexdigest()
        result = self.publish(self.buffer, summary)
        self.parts.append(result)
        self.records = []
        self.buffer = io.BytesIO()
        self.archive = tarfile.open(fileobj=self.buffer, mode='w', format=tarfile.PAX_FORMAT)

    def finish(self):
        self.seal()
        self.archive.close()
        return self.parts


def audit_image_tar(source, parent_digest=None):
    """Verify each nested image against the receipts while reading only once."""
    class Tee(io.RawIOBase):
        def readable(self):
            return True
        def readinto(self, target):
            data = source.read(len(target))
            if parent_digest is not None:
                parent_digest.update(data)
            target[:len(data)] = data
            return len(data)
    blobs, records, summary = {}, None, None
    with io.BufferedReader(Tee(), 1024 * 1024) as reader:
        with tarfile.open(fileobj=reader, mode='r|', bufsize=1024 * 1024) as archive:
            for member in archive:
                if not member.isfile():
                    raise ValueError('Nonregular member in image archive')
                safe_path('.', member.name)
                with archive.extractfile(member) as item:
                    if member.name == '.image-receipts.jsonl.gz':
                        if records is not None:
                            raise ValueError('Duplicate image receipt manifest')
                        records = [json.loads(line) for line in gzip.decompress(item.read()).splitlines() if line]
                    elif member.name == '.image-summary.json':
                        if summary is not None:
                            raise ValueError('Duplicate image summary')
                        summary = json.load(item)
                    elif member.name.startswith('webshop-images/') and member.name not in blobs:
                        digest = hashlib.sha256()
                        for block in iter(lambda: item.read(1024 * 1024), b''):
                            digest.update(block)
                        blobs[member.name] = {'bytes': member.size, 'sha256': digest.hexdigest()}
                    else:
                        raise ValueError('Unexpected or duplicate image archive member')
        while reader.read(1024 * 1024):
            pass
    if records is None or summary is None or len(records) != summary['records']:
        raise ValueError('Incomplete image receipts')
    expected = {row['blob_path']: {'bytes': row['bytes'], 'sha256': row['sha256']}
                for row in records if row['status'] == 'downloaded'}
    if expected != blobs or len(expected) != summary['downloaded']:
        raise ValueError('Image bytes do not match per-image receipts')
    if sum(r['status'] == 'retryable_error' for r in records) != summary['pending']:
        raise ValueError('Image pending denominator differs')
    if sum(r['status'].startswith('unavailable_') for r in records) != summary['unavailable']:
        raise ValueError('Image exclusion denominator differs')
    if summary['records'] != summary['downloaded'] + summary['unavailable'] + summary['pending']:
        raise ValueError('Image record accounting is incomplete')
    return summary
