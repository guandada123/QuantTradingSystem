#!/bin/bash
# 把 wb-realtime-signal 调度链（launcher + plist）部署到内置盘并保持可执行（2026-12-13 M4）
#
# 为什么要分两份：
#   · 版本控制需要它在仓库里（QTS scripts/deploy/）
#   · 但**运行**必须在内置盘 ~/.local/bin / ~/Library/LaunchAgents ——
#     ~/.workbuddy 与 ~/WorkBuddy 都是 /Volumes/ZHITAI 的软链，SSD 掉线时
#     软链目标消失，launchd 会 ENOENT 而静默停摆。所以：仓库里是源，
#     内置盘是部署副本；改完源必须跑本脚本同步，否则改了不生效。
#
# 用法：bash scripts/deploy/install-wb-realtime-signal.sh
#
# 说明：
#   · launcher shebang 用 envs/default/bin/python3（软链 → versions/<ver>/bin/python3）
#     而不是 versions/current —— current 只是版本号文本文件，不可作为目录路径。
#   · 本脚本只做「复制 + 校验」，不 touch launchd；如需立即生效请手动 kickstart。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

# 1. launcher → ~/.local/bin
LAUNCHER_SRC="$HERE/wb-realtime-signal-launcher.py"
LAUNCHER_DST="$HOME/.local/bin/wb-realtime-signal-launcher.py"
[ -f "$LAUNCHER_SRC" ] || { echo "源文件不存在: $LAUNCHER_SRC" >&2; exit 1; }
python3 -c "import py_compile,sys; py_compile.compile('$LAUNCHER_SRC', doraise=True)" \
  || { echo "语法检查失败，未部署: $LAUNCHER_SRC" >&2; exit 1; }
mkdir -p "$HOME/.local/bin"
cp "$LAUNCHER_SRC" "$LAUNCHER_DST"
chmod 755 "$LAUNCHER_DST"
echo "已部署: $LAUNCHER_DST ($(stat -f%z "$LAUNCHER_DST") bytes)"

# 2. plist → ~/Library/LaunchAgents（先做 plutil 语法校验，避免部署坏 plist）
PLIST_SRC="$HERE/com.user.wb-realtime-signal.plist"
PLIST_DST="$HOME/Library/LaunchAgents/com.user.wb-realtime-signal.plist"
[ -f "$PLIST_SRC" ] || { echo "源文件不存在: $PLIST_SRC" >&2; exit 1; }
plutil -lint "$PLIST_SRC" >/dev/null || { echo "plist 语法检查失败: $PLIST_SRC" >&2; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents"
cp "$PLIST_SRC" "$PLIST_DST"
echo "已部署: $PLIST_DST"

echo "  如需立即生效:"
echo "    launchctl kickstart -k gui/\$(id -u)/com.user.wb-realtime-signal"
