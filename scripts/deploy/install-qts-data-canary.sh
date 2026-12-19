#!/bin/bash
# Validate both sources before updating the on-disk copies. Never call launchctl.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
LAUNCHER=qts-data-canary-launcher.py
PLIST=com.user.qts-data-canary.plist

python3 -c 'import pathlib, sys; p = pathlib.Path(sys.argv[1]); compile(p.read_bytes(), str(p), "exec")' "$HERE/$LAUNCHER"
plutil -lint "$HERE/$PLIST"

mkdir -p "$HOME/.local/bin" "$HOME/Library/LaunchAgents"
install -m 755 "$HERE/$LAUNCHER" "$HOME/.local/bin/$LAUNCHER"
install -m 644 "$HERE/$PLIST" "$HOME/Library/LaunchAgents/$PLIST"
echo '已更新数据源金丝雀部署副本，未操作 launchd。plist 变更须在维护窗口重新载入；kickstart 不重载配置。'
