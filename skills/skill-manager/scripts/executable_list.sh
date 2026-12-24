#!/usr/bin/env bash
set -euo pipefail

SCRIPT_PATH="${BASH_SOURCE[0]}"
SCRIPT_DIR="${SCRIPT_PATH%/*}"
if [[ "${SCRIPT_DIR}" == "${SCRIPT_PATH}" ]]; then
  SCRIPT_DIR="."
fi
SCRIPT_DIR="$(cd "${SCRIPT_DIR}" && pwd)"
LIB_SCRIPT="${SCRIPT_DIR}/lib/list_data.py"

FULL_MODE=false
for arg in "$@"; do
  case "$arg" in
    --full) FULL_MODE=true ;;
  esac
done

GIT_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"

# list_data.py also imports lib/common.py (tomllib), so pick a 3.11+ interpreter
# the same way as executable_doctor.sh.
PYTHON=""
for candidate in python3 python3.14 python3.13 python3.12 python3.11; do
  if command -v "${candidate}" >/dev/null 2>&1 \
    && "${candidate}" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    PYTHON="$(command -v "${candidate}")"
    break
  fi
done

if [[ -z "${PYTHON}" ]]; then
  printf '%s\n' '{"marketplace_plugins":[],"global_skills":[],"project_skills":[],"codex_marketplaces":[],"codex_plugins":[],"codex_system_skills":[],"skills":[],"collisions":[],"project_root":null,"skill_sources":null,"errors":[{"code":"NO_PYTHON3","path":"","reason":"python3 >= 3.11 (tomllib) not found in PATH; tried python3, python3.14, python3.13, python3.12, python3.11"}]}'
  exit 0
fi

exec "${PYTHON}" "${LIB_SCRIPT}" \
  --full="${FULL_MODE}" \
  --git-root="${GIT_ROOT}"
