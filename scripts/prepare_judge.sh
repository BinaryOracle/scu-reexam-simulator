#!/bin/sh
set -eu

project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$#" -gt 0 ]; then
  image=$1
else
  python_bin=${SCU_PYTHON:-"$project_root/.venv/bin/python"}
  if [ ! -x "$python_bin" ]; then
    python_bin=python3
  fi
  image=$("$python_bin" - "$project_root" <<'PY'
import os
from pathlib import Path
import sys
import tomllib
root = Path(sys.argv[1])
path = Path(os.environ.get('SCU_CONFIG', root / 'config.toml'))
if not path.exists():
    if 'SCU_CONFIG' in os.environ:
        raise SystemExit(f'SCU_CONFIG file does not exist: {path}')
    path = root / 'config.example.toml'
with path.open('rb') as source:
    image = tomllib.load(source)['judge']['image']
if not isinstance(image, str) or not image or image.startswith('-') or any(c.isspace() for c in image):
    raise SystemExit('judge.image must be a valid Docker image reference')
print(image)
PY
  )
fi

if ! command -v docker >/dev/null 2>&1; then
  printf '%s\n' 'Docker CLI is required for isolated code execution.' >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  printf '%s\n' 'Cannot connect to Docker Engine as the current user. Check the service and Docker socket permissions, then retry.' >&2
  exit 1
fi

if docker image inspect --format '{{index .Config.Labels "scu.coding.languages"}}' "$image" 2>/dev/null | grep -Fx 'cpp11,cpp20,c,python3' >/dev/null; then
  printf 'Ready: %s (C++11, C++20, C, Python 3)\n' "$image"
  exit 0
fi

docker build -t "$image" "$project_root/judge"
docker image inspect --format '{{index .Config.Labels "scu.coding.languages"}}' "$image" | grep -Fx 'cpp11,cpp20,c,python3' >/dev/null
printf 'Ready: %s (C++11, C++20, C, Python 3)\n' "$image"
