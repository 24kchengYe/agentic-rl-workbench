#!/usr/bin/env bash
set -euo pipefail
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
asset_root="${1:?Usage: install_linux_online.sh /absolute/asset/root}"
env_root="${ARW_ENV_ROOT:-${HOME}/.cache/agentic-rl-workbench/envs}"
runtime_root="${ARW_RUNTIME_ROOT:-${HOME}/.cache/agentic-rl-workbench/runtime}"
export UV_HTTP_TIMEOUT=30 UV_HTTP_RETRIES=2
export PATH="${HOME}/.local/bin:${PATH}"
bash "${repo_root}/scripts/prepare_linux_runtime.sh" "${asset_root}"
mkdir -p "${env_root}"
uv venv --python "${runtime_root}/python/bin/python3.10" "${env_root}/alfworld"
uv pip install --python "${env_root}/alfworld/bin/python" --index-url https://pypi.org/simple -r "${repo_root}/environments/alfworld/requirements.in"
uv pip install --python "${env_root}/alfworld/bin/python" --no-deps -e "${repo_root}/third_party/alfworld"
uv pip freeze --python "${env_root}/alfworld/bin/python" > "${asset_root}/alfworld-environment.freeze.txt"
printf 'ALFWorld environment: %s\n' "${env_root}/alfworld"

