#!/usr/bin/env bash
set -euo pipefail
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
asset_root="${1:?Usage: prepare_linux_runtime.sh /absolute/asset/root}"
runtime_root="${ARW_RUNTIME_ROOT:-${HOME}/.cache/agentic-rl-workbench/runtime}"
python_archive="${asset_root}/downloads/runtime/python-3.10.20-linux-x64.tar.gz"
jdk_archive="${asset_root}/downloads/runtime/OpenJDK11U-jdk_x64_linux_hotspot_11.0.33.1_1.tar.gz"
python3 - "${repo_root}" "${asset_root}" <<'PY'
import json,hashlib,sys
from pathlib import Path
repo,assets=map(Path,sys.argv[1:])
lock=json.loads((repo/'manifests/runtime-assets.lock.json').read_text())
for item in lock['assets']:
    path=assets/item['path']
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(4*1024*1024),b''):h.update(block)
    if not item.get('sha256') or h.hexdigest()!=item['sha256']:
        raise SystemExit('Runtime checksum mismatch: '+item['id'])
print('Python and JDK archive checksums verified.')
PY
mkdir -p "${runtime_root}/python" "${runtime_root}/java11"
if [[ ! -x "${runtime_root}/python/bin/python3.10" ]]; then
    tar -xzf "${python_archive}" -C "${runtime_root}/python" --strip-components=1 --no-same-owner
fi
if [[ ! -x "${runtime_root}/java11/bin/java" ]]; then
    tar -xzf "${jdk_archive}" -C "${runtime_root}/java11" --strip-components=1 --no-same-owner
fi
"${runtime_root}/python/bin/python3.10" --version
"${runtime_root}/java11/bin/java" -version
printf 'Runtime root: %s\n' "${runtime_root}"

