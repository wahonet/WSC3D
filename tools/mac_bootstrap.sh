#!/bin/bash
# macOS 启动入口（Windows 用 tools/bootstrap.ps1 与项目自带运行环境；Mac 用本机 Python 建虚拟环境）。
# 用法：tools/mac_bootstrap.sh [local|lan|stop|build|install-ml]
# 双击项目根目录的“启动平台.command”等文件即调用本脚本。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-local}"
cd "$ROOT"

# 局域网口令等个人设置：写在 ~/.config/wsc-unified/env（例：export WSC_WORKSPACE_PASSWORD='至少8位口令'）
[ -f "$HOME/.config/wsc-unified/env" ] && . "$HOME/.config/wsc-unified/env"

# 1. 找 3.11 及以上的 Python（Windows 运行环境为 3.12）
PY=""
for candidate in python3.12 python3.13 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$(command -v "$candidate")"; break
  fi
done
if [ -z "$PY" ]; then
  echo "未找到 Python 3.11 以上版本。请先安装（任选其一）："
  echo "  brew install python@3.12"
  echo "  或从 https://www.python.org/downloads/macos/ 下载安装 3.12"
  exit 1
fi

# 2. 虚拟环境放在用户目录，不进项目、不随 U 盘或 Git 同步
VENV="$HOME/Library/Application Support/WSC-Unified/venv"
REQ="$ROOT/config/environments/mac-requirements.txt"
STAMP="$VENV/.requirements.sha256"
WANT="$(shasum -a 256 "$REQ" | cut -d' ' -f1)"
if [ ! -x "$VENV/bin/python" ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$WANT" ]; then
  echo "首次启动（或依赖有更新）：正在准备 Python 环境，约需几分钟……"
  mkdir -p "$(dirname "$VENV")"
  [ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip -q
  "$VENV/bin/python" -m pip install -r "$REQ"
  echo "$WANT" > "$STAMP"
fi
PYTHON="$VENV/bin/python"

if [ "$MODE" = "install-ml" ]; then
  "$PYTHON" -m pip install -r "$ROOT/config/environments/mac-ml-requirements.txt"
  echo "语义检索依赖已安装。"; exit 0
fi

# 3. 前端：build/web 不在 Git 中。缺失时用本机 Node 构建；没有 Node 就从 Windows 拷贝 build/web
build_frontend() {
  if ! command -v npm >/dev/null 2>&1; then
    echo "缺少前端构建结果 build/web，且本机没有 Node.js。"
    echo "请从 Windows 电脑拷贝 build/web 文件夹到本项目的 build/ 下，或先安装 Node：brew install node"
    exit 1
  fi
  echo "正在构建前端……"
  (cd "$ROOT/src/frontend" && npm ci --no-audit --no-fund && npm run build)
  rm -rf "$ROOT/build/web"; mkdir -p "$ROOT/build"; cp -R "$ROOT/src/frontend/dist" "$ROOT/build/web"
  echo "前端已构建：$ROOT/build/web"
}
if [ "$MODE" = "build" ]; then build_frontend; exit 0; fi
[ -f "$ROOT/build/web/index.html" ] || build_frontend

# 4. 启动 / 停止（与 Windows 共用 tools/launch_unified.py）
export WSC_PYTHON="$PYTHON"
export PYTHONDONTWRITEBYTECODE=1
case "$MODE" in
  local) exec "$PYTHON" -X utf8 -B tools/launch_unified.py ;;
  lan)   exec "$PYTHON" -X utf8 -B tools/launch_unified.py --lan ;;
  stop)  exec "$PYTHON" -X utf8 -B tools/launch_unified.py --stop ;;
  *) echo "未知模式：$MODE（可用 local / lan / stop / build / install-ml）"; exit 2 ;;
esac
