"""Resumable acquisition. Existing mismatched files are never overwritten."""

import json
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .core import safe_path, sha256, utc_now


def _range_download(item, path, proxy=None, chunk_size=32 * 1024 * 1024, workers=4):
    import requests
    size = item["bytes"]
    folder = Path(str(path) + ".segments")
    folder.mkdir(parents=True, exist_ok=True)
    proxies = {"http": proxy, "https": proxy} if proxy else None
    direct = [None]
    refresh_lock = threading.Lock()

    def resolve_url():
        with refresh_lock:
            for attempt in range(6):
                try:
                    with requests.get(item["url"], params={"arw_nonce": str(time.time_ns())},
                                      headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
                                      proxies=proxies, stream=True, timeout=(30, 60)) as response:
                        response.raise_for_status()
                        if response.status_code != 206:
                            raise RuntimeError("Large artifact server does not honor byte ranges")
                        direct[0] = response.url
                        next(response.iter_content(1), None)
                    return direct[0]
                except requests.RequestException:
                    if attempt == 5:
                        raise
                    time.sleep(min(2 ** attempt, 15))

    resolve_url()

    def segment(index):
        first = index * chunk_size
        last = min(size, first + chunk_size) - 1
        expected = last - first + 1
        final = folder / (str(index).zfill(6) + ".chunk")
        partial = Path(str(final) + ".partial")
        if final.exists():
            if final.stat().st_size != expected:
                raise RuntimeError("Existing segment size differs; retained for inspection")
            return final
        for attempt in range(8):
            have = partial.stat().st_size if partial.exists() else 0
            if have == expected:
                partial.rename(final)
                return final
            if have > expected:
                raise RuntimeError("Oversize partial segment; retained for inspection")
            begin = first + have
            try:
                with requests.get(direct[0], headers={"Range": f"bytes={begin}-{last}",
                                                    "Accept-Encoding": "identity"},
                                  proxies=proxies, stream=True, timeout=(30, 90)) as response:
                    if response.status_code in (401, 403):
                        resolve_url()
                        raise RuntimeError("Refreshing an expired download URL")
                    response.raise_for_status()
                    if response.status_code != 206 or not response.headers.get("Content-Range", "").startswith(f"bytes {begin}-{last}/"):
                        raise RuntimeError("Unexpected segment response")
                    with partial.open("ab" if have else "wb") as stream:
                        for chunk in response.iter_content(1024 * 1024):
                            if chunk:
                                stream.write(chunk)
                if partial.stat().st_size != expected:
                    raise RuntimeError("Incomplete segment response")
                partial.rename(final)
                return final
            except Exception:
                if attempt == 7:
                    raise
                time.sleep(min(2 ** attempt, 15))

    count = (size + chunk_size - 1) // chunk_size
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending = [executor.submit(segment, i) for i in range(count)]
        completed = 0
        for future in as_completed(pending):
            future.result()
            completed += 1
            if completed % 32 == 0 or completed == count:
                print(json.dumps({"id": item["id"], "status": "range_progress",
                                  "segments_complete": completed, "segments_total": count}), flush=True)
    partial = Path(str(path) + ".part")
    if partial.exists():
        partial.rename(partial.with_name(partial.name + ".saved-" + str(time.time_ns())))
    with partial.open("xb") as output:
        for i in range(count):
            with (folder / (str(i).zfill(6) + ".chunk")).open("rb") as source:
                for block in iter(lambda: source.read(4 * 1024 * 1024), b""):
                    output.write(block)
    if partial.stat().st_size != size or (item.get("sha256") and sha256(partial) != item["sha256"]):
        raise RuntimeError("Assembled artifact checksum mismatch; segments retained")
    partial.rename(path)


def _http_download(item, path, proxy=None):
    try:
        import requests
    except ImportError as error:
        raise RuntimeError("Install the download extra: python -m pip install -e '.[download]'") from error
    partial = Path(str(path) + ".part")
    url = item["url"]
    if url.startswith("https://huggingface.co/") and (item.get("bytes") or 0) >= 64 * 1024 * 1024:
        return _range_download(item, path, proxy)
    session = requests.Session()
    if proxy:
        session.proxies.update({"http": proxy, "https": proxy})
    for attempt in range(6):
        start = partial.stat().st_size if partial.exists() else 0
        expected = item.get("bytes")
        if expected is not None and start == expected:
            break
        headers = {"Accept-Encoding": "identity"}
        if start:
            headers["Range"] = "bytes=" + str(start) + "-"
        try:
            params = {"arw_nonce": str(time.time_ns())} if url.startswith("https://huggingface.co/") else None
            with session.get(url, params=params, headers=headers, stream=True, timeout=(30, 90)) as response:
                response.raise_for_status()
                if start and response.status_code != 206:
                    # Preserve the incomplete object rather than deleting or appending a full response.
                    saved = partial.with_name(partial.name + ".saved-" + str(time.time_ns()))
                    partial.rename(saved)
                    start = 0
                if response.status_code == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if not content_range.startswith("bytes " + str(start) + "-"):
                        raise RuntimeError("Server returned an unexpected byte range")
                content_type = response.headers.get("Content-Type", "")
                if "text/html" in content_type and not item.get("allow_html", False):
                    raise RuntimeError("Received an HTML page instead of the requested artifact")
                with partial.open("ab" if start else "wb") as stream:
                    for chunk in response.iter_content(4 * 1024 * 1024):
                        if chunk:
                            stream.write(chunk)
            if expected is not None and partial.stat().st_size != expected:
                raise RuntimeError("Incomplete response: expected " + str(expected) + " bytes")
            break
        except Exception:
            if attempt == 5:
                raise
            time.sleep(min(2 ** attempt, 15))
    if item.get("sha256") and sha256(partial) != item["sha256"]:
        raise RuntimeError("Checksum mismatch; partial file retained for inspection: " + str(partial))
    if path.exists():
        raise FileExistsError("Refusing to replace existing artifact: " + str(path))
    partial.rename(path)


def fetch_one(item, storage, proxy=None):
    path = safe_path(storage, item["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not path.is_file():
            raise RuntimeError("Asset destination is not a file: " + str(path))
        digest = sha256(path)
        if item.get("bytes") is not None and path.stat().st_size != item["bytes"]:
            raise RuntimeError("Existing file size differs; refusing to overwrite " + str(path))
        if item.get("sha256") and digest != item["sha256"]:
            raise RuntimeError("Existing checksum differs; refusing to overwrite " + str(path))
        return {"id": item["id"], "path": item["path"], "bytes": path.stat().st_size,
                "sha256": digest, "status": "present", "checked_at": utc_now()}
    if item.get("transport", "http") == "gdrive":
        try:
            import gdown
        except ImportError as error:
            raise RuntimeError("gdown is required; install the download extra") from error
        partial = Path(str(path) + ".part")
        result = gdown.download(id=item["gdrive_id"], output=str(partial), quiet=True,
                                resume=True, proxy=proxy)
        if result is None or not partial.exists():
            raise RuntimeError("Google Drive did not supply the artifact: " + item["id"])
        with partial.open("rb") as stream:
            beginning = stream.read(512).lstrip().lower()
        if beginning.startswith(b"<!doctype html") or beginning.startswith(b"<html"):
            raise RuntimeError("Google Drive returned an HTML page, not benchmark data")
        if item.get("bytes") is not None and partial.stat().st_size != item["bytes"]:
            raise RuntimeError("Google Drive artifact size mismatch")
        if item.get("sha256") and sha256(partial) != item["sha256"]:
            raise RuntimeError("Google Drive artifact checksum mismatch")
        partial.rename(path)
    else:
        _http_download(item, path, proxy)
    return {"id": item["id"], "path": item["path"], "bytes": path.stat().st_size,
            "sha256": sha256(path), "status": "downloaded", "checked_at": utc_now()}


def fetch_many(items, storage, workers=3, proxy=None):
    ledger = Path(storage) / "acquisition.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    # Resolve/create shared Windows parent directories before threads start.
    for item in items:
        safe_path(storage, item["path"]).parent.mkdir(parents=True, exist_ok=True)
    records = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending = {executor.submit(fetch_one, item, storage, proxy): item for item in items}
        for future in as_completed(pending):
            item = pending[future]
            try:
                record = future.result()
            except Exception as error:
                # Never put URLs with signed query strings or credentials into the ledger.
                record = {"id": item["id"], "status": "failed", "error_type": type(error).__name__,
                          "message": "Acquisition failed; original exception text is omitted to avoid logging signed download URLs.",
                          "checked_at": utc_now()}
            with ledger.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            records.append(record)
            print(json.dumps(record, ensure_ascii=False), flush=True)
    return records

