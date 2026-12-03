#!/usr/bin/env bash
set -euo pipefail
asset_root="${1:?Usage: install_linux_offline.sh /absolute/asset/root alfworld|webshop|retriever}"
environment="${2:?environment required}"
case "${environment}" in alfworld|webshop|retriever) ;; *) printf 'Unknown environment\n' >&2; exit 2;; esac
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
runtime_root="${ARW_RUNTIME_ROOT:-${HOME}/.cache/agentic-rl-workbench/runtime}"
env_root="${ARW_ENV_ROOT:-${HOME}/.cache/agentic-rl-workbench/envs}"
bash "${repo_root}/scripts/prepare_linux_runtime.sh" "${asset_root}"
folder="${asset_root}/offline/${environment}"
test -f "${folder}/requirements.lock.txt"
mkdir -p "${env_root}"
if [ ! -x "${env_root}/${environment}/bin/python" ]; then
  "${runtime_root}/python/bin/python3.10" -m venv "${env_root}/${environment}"
fi
py="${env_root}/${environment}/bin/python"
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
"${py}" -m pip install --no-index --find-links "${folder}/wheels" --no-deps \
  'pip==23.3.2' 'setuptools==69.5.1' 'wheel==0.38.4'
# The initial wheel bundles record this repository's distribution in their lock.
# Build that small package from the transferred source; no network is required.
"${py}" -m pip install --no-index --find-links "${folder}/wheels" --no-deps --no-build-isolation "${repo_root}"
"${py}" -m pip install --no-index --find-links "${folder}/wheels" --no-deps -r "${folder}/requirements.lock.txt"
"${py}" -m pip check
printf 'Environment ready: %s\nJava 11: %s\n' "${env_root}/${environment}" "${runtime_root}/java11"
