#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin
umask 077
name='Open in Google for macOS'
app="$HOME/Applications/$name.app"
support="$HOME/Library/Application Support/$name"
config="$support/rclone.conf"
service="$HOME/Library/Services/Open in Google.workflow"
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != --reconnect ) ]]; then
    echo 'Usage / 用法: bash Install.command [--reconnect]' >&2; exit 2
fi
if (( EUID == 0 )); then echo 'Run as your own user / 请勿用 sudo 运行'; exit 1; fi
if (( $(sw_vers -productVersion | cut -d. -f1) < 12 )); then
    echo 'Requires macOS 12 or later / 需要 macOS 12 或更高版本'; exit 1
fi
if ! xcode-select -p >/dev/null 2>&1; then
    echo 'Install Command Line Tools and rerun / 请先安装命令行工具再重试'
    echo 'xcode-select --install'
    exit 1
fi
if [[ -L "$support" || -L "$config" || -L "$support/Backups" ]]; then
    echo 'Unexpected settings symlink / 设置目录或文件是符号链接，已停止。'; exit 1
fi
if [[ -L "$service" ]] || { [[ -e "$service" ]] && ! diff -qr "Open in Google.workflow" "$service"; }; then
    echo 'Existing Quick Action differs. Left untouched. / 已有同名快速操作，未覆盖。'
    exit 1
fi
if [[ ! -x "$support/bin/rclone" && ! -x /opt/homebrew/bin/rclone && ! -x /usr/local/bin/rclone ]]; then
    if ! command -v brew >/dev/null 2>&1; then
        echo 'Install rclone in /opt/homebrew/bin or /usr/local/bin and rerun.'
        echo '请先将 rclone 安装到上述目录，再重新运行。'
        exit 1
    fi
    read -r -p 'Install rclone via Homebrew? / 通过 Homebrew 安装 rclone？ [y/N] ' answer
    if [[ "$answer" != y && "$answer" != Y ]]; then exit 1; fi
    (umask 022; brew install rclone)
fi

echo 'Opening a file with this app uploads it to Google Drive. Edits stay in the cloud.'
echo '使用本应用打开文件会自动上传到 Google 云端硬盘，编辑仅保存在云端。'
if [[ -s "$config" && "${1:-}" != --reconnect ]]; then
    /usr/bin/python3 -I -B src/engine.py --check-config
fi

# Keep staging hidden on the destination volume. Only the installed app remains
# discoverable. The rollback archive contains the old app, never account settings.
/usr/bin/python3 -I -B - "$app" "$support" <<'UPGRADE'
import ctypes
import os
from pathlib import Path
import plistlib
from subprocess import run
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

app, support = map(Path, sys.argv[1:])
source = plistlib.loads(Path("src/Info.plist").read_bytes())
upgrade = app.exists()
if app.is_symlink():
    sys.exit("Unexpected app symlink / 应用路径是符号链接，已停止。")
if upgrade:
    old = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if old.get("CFBundleIdentifier") != source["CFBundleIdentifier"]:
        sys.exit("Existing app differs / 同名应用不匹配，未覆盖。")
    run(["codesign", "--verify", "--strict", app], check=True)
    if int(old["CFBundleVersion"]) > int(source["CFBundleVersion"]):
        sys.exit("A newer version is installed / 已安装更高版本，未降级。")
    if old["CFBundleVersion"] == source["CFBundleVersion"]:
        print("Already installed / 已安装当前版本")
        sys.exit(0)

app.parent.mkdir(exist_ok=True)
with TemporaryDirectory(prefix=".oig-", suffix=".noindex", dir=app.parent) as stage:
    run(["/bin/bash", "./Build.command", stage], check=True)
    candidate = Path(stage) / app.name
    if upgrade:
        backups = support / "Backups"
        backups.mkdir(exist_ok=True, mode=0o700)
        with NamedTemporaryFile(prefix="Open-in-Google-", suffix=".zip",
                                dir=backups, delete=False) as dest:
            archive = dest.name
        run(["ditto", "-c", "-k", "--keepParent", app, archive], check=True)
        run(["unzip", "-tqq", archive], check=True)
        print("Backup / 备份", archive, flush=True)

    # macOS renamex_np moves both bundles atomically, or neither on error.
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    swap, exclusive = 2, 4
    def move(origin, target, flags):
        if rename(os.fsencode(origin), os.fsencode(target), flags):
            raise OSError(ctypes.get_errno(), "Could not switch versions / 无法切换版本")
    move(candidate, app, swap if upgrade else exclusive)
    try:
        run(["codesign", "--verify", "--strict", app], check=True)
    except BaseException:
        move(app, candidate, swap if upgrade else exclusive)
        raise
UPGRADE

if [[ ! -s "$config" || "${1:-}" == --reconnect ]]; then
    /usr/bin/python3 -I -B src/engine.py --setup
fi
/usr/bin/python3 -I -B src/engine.py --check-config

if [[ ! -e "$service" && ! -L "$service" ]]; then
    mkdir -p "$HOME/Library/Services"
    cp -R "Open in Google.workflow" "$service"
    /System/Library/CoreServices/pbs -update || true
fi
echo 'Right-click → Quick Actions → Open in Google. Default applications unchanged.'
echo '右键 → 快速操作 → Open in Google。原默认应用保持不变。'
