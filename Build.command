#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
if ! xcode-select -p >/dev/null 2>&1; then
    echo 'Install Command Line Tools first / 请先安装命令行工具'
    echo 'xcode-select --install'
    exit 1
fi

# Installation uses a fresh temporary directory, never a pre-existing app bundle.
out="${1:-build}"
app="$out/Open in Google for macOS.app"
if [[ -L "$app" || -e "$app" ]]; then
    echo "Output exists. Choose a new build directory / 输出已存在，请指定新目录：$app" >&2
    exit 1
fi
plutil -lint src/Info.plist
python3 -I -B -c 'from pathlib import Path; compile(Path("src/engine.py").read_bytes(), "engine.py", "exec")'
test -s assets/AppIcon.icns || { echo 'Missing assets/AppIcon.icns / 找不到图标' >&2; exit 1; }
mkdir -p "$out"
mkdir "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
clang -mmacosx-version-min=12.0 -fobjc-arc -Wall -Wextra -O2 \
    -framework Cocoa -framework UniformTypeIdentifiers src/main.m \
    -o "$app/Contents/MacOS/OpenInGoogle"
cp src/Info.plist "$app/Contents/"
cp src/engine.py assets/AppIcon.icns "$app/Contents/Resources/"
cp -R "Open in Google.workflow" "$app/Contents/Resources/"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
echo "Built / 已构建 $app"
