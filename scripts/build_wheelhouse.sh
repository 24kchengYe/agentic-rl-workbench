#!/usr/bin/env bash
set -euo pipefail
environment="${1:?environment required}"
output="${2:?output directory required}"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
folder="${output}/${environment}"
mkdir -p "${folder}/wheels"
# Gym 0.24 and other legacy setup.py packages need compatible build tooling.
python -m pip install 'pip==23.3.2' 'setuptools==69.5.1' 'wheel==0.38.4'
python -m pip wheel --no-deps --wheel-dir "${folder}/wheels" 'pip==23.3.2' 'setuptools==69.5.1' 'wheel==0.38.4'
python -m pip wheel --no-deps --no-build-isolation --wheel-dir "${folder}/wheels" "${repo_root}"
python -m pip wheel --no-build-isolation --extra-index-url https://download.pytorch.org/whl/cpu \
  --wheel-dir "${folder}/wheels" -r "${repo_root}/environments/${environment}/requirements.in"
if [ "${environment}" = alfworld ]; then
  python -m pip wheel --no-deps --no-build-isolation --wheel-dir "${folder}/wheels" "${repo_root}/third_party/alfworld"
fi
python -m venv "${folder}/venv"
"${folder}/venv/bin/python" -m pip install --no-index --find-links "${folder}/wheels" \
  'pip==23.3.2' 'setuptools==69.5.1' 'wheel==0.38.4'
"${folder}/venv/bin/python" -m pip install --no-index --find-links "${folder}/wheels" \
  -r "${repo_root}/environments/${environment}/requirements.in"
"${folder}/venv/bin/python" -m pip install --no-index --no-deps --find-links "${folder}/wheels" agentic-rl-workbench
if [ "${environment}" = alfworld ]; then
  "${folder}/venv/bin/python" -m pip install --no-index --no-deps --find-links "${folder}/wheels" alfworld
fi
"${folder}/venv/bin/python" -m pip check
"${folder}/venv/bin/python" -m pip freeze --all > "${folder}/requirements.lock.txt"
python -c 'import json,platform,sys; print(json.dumps({"python":sys.version,"platform":platform.platform(),"machine":platform.machine()},indent=2))' > "${folder}/build-platform.json"
