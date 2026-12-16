#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

python_bin="${PYTHON:-.venv/bin/python}"
qwen_dir="${QWEN_MODEL_PATH:-$PWD/models/qwen3-14b-nf4}"
e5_dir="${E5_MODEL_PATH:-$PWD/models/multilingual-e5-small}"
web_dir="${ONEULEUN_WEB_DIR:-$PWD/experiment_app/build/web}"

if [[ ! -x "$python_bin" ]] && ! command -v "$python_bin" >/dev/null 2>&1; then
  printf 'Python environment not found. Follow the README setup first.\n' >&2
  exit 1
fi
if [[ ! -f "$qwen_dir/config.json" ]]; then
  printf 'Qwen model not found: %s\nRun: %s scripts/download_models.py\n' "$qwen_dir" "$python_bin" >&2
  exit 1
fi
if [[ "${USE_GNN:-1}" == 1 && ! -f "$e5_dir/config.json" ]]; then
  printf 'E5 model not found: %s\nRun: %s scripts/download_models.py --only e5\n' "$e5_dir" "$python_bin" >&2
  exit 1
fi
if [[ ! -f "$web_dir/index.html" ]]; then
  printf 'Web build not found. Run flutter build web in experiment_app first.\n' >&2
  exit 1
fi
if ! "$python_bin" -c 'import torch; raise SystemExit(0 if torch.cuda.is_available() else 1)'; then
  printf 'CUDA GPU is not available. Check the NVIDIA driver and CUDA-enabled PyTorch installation.\n' >&2
  exit 1
fi
exec "$python_bin" -u server_v5.py
