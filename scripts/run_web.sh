#!/usr/bin/env bash
# Run the same static workbench and API on one local listener.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
port=${DERMAGUARD_UI_PORT:-8501}
url="http://127.0.0.1:$port"

open_workbench() {
  printf '信肤工作台  %s\n' "$url"
  if [[ "${DERMAGUARD_NO_BROWSER:-0}" != 1 ]] && command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 &
  fi
}

if curl -fsSI --max-time 2 "$url/" 2>/dev/null | rg -qi '^x-xinfu-workspace: static'; then
  open_workbench
  exit 0
fi

if [[ -n "${XINFU_ENV_BIN:-}" ]]; then
  python="$XINFU_ENV_BIN/python"
elif [[ -x "$root/.local/web/bin/python" ]]; then
  python="$root/.local/web/bin/python"
else
  source scripts/runtime_env.sh
  python="$(xinfu_env_bin dermaguard)/python"
fi
node=${XINFU_NODE_BIN:-$(command -v node || true)}
if [[ -z "$node" && -x "$(dirname "$python")/node" ]]; then
  node="$(dirname "$python")/node"
fi
if [[ -z "$node" && -x "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node" ]]; then
  node="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
fi
if [[ ! -x "$python" || ! -x "$node" || ! -f frontend/node_modules/vite/bin/vite.js ]]; then
  printf '%s\n' '请按 README 安装 FastAPI 与前端依赖。' >&2
  exit 1
fi

(cd frontend && "$node" ./node_modules/vite/bin/vite.js build)
"$python" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "$port" &
process=$!
trap 'kill "$process" 2>/dev/null || true' EXIT
for attempt in {1..40}; do
  if curl -fsS --max-time 1 "$url/health" >/dev/null 2>&1; then
    open_workbench
    wait "$process"
    exit
  fi
  kill -0 "$process" 2>/dev/null || break
  sleep .2
done
printf '%s\n' '信肤服务启动失败。' >&2
exit 1
