#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin
umask 077
name='Open in Google for macOS'
app="$HOME/Applications/$name.app"
bin="$app/Contents/MacOS/OpenInGoogle"
config="$HOME/Library/Application Support/$name/rclone.conf"
if (( EUID == 0 )); then echo 'Run as your own user / 请勿用 sudo 运行'; exit 1; fi
if (( $(sw_vers -productVersion | cut -d. -f1) < 12 )); then
    echo 'Requires macOS 12 or later / 需要 macOS 12 或更高版本'; exit 1
fi
if ! xcode-select -p >/dev/null 2>&1; then
    echo 'Install Command Line Tools and rerun / 请先安装命令行工具再重试'
    echo 'xcode-select --install'
    exit 1
fi
if [[ ! -x /opt/homebrew/bin/rclone && ! -x /usr/local/bin/rclone ]]; then
    if ! command -v brew >/dev/null 2>&1; then
        echo 'Install rclone in /opt/homebrew/bin or /usr/local/bin and rerun.'
        echo '请先将 rclone 安装到上述目录，再重新运行。'
        exit 1
    fi
    read -r -p 'Install rclone via Homebrew? / 通过 Homebrew 安装 rclone？ [y/N] ' answer
    if [[ "$answer" != y && "$answer" != Y ]]; then exit 1; fi
    (umask 022; brew install rclone)
fi

if [[ -e "$app" || -L "$app" ]]; then
    if [[ -L "$app" || ! -x "$bin" ]] ||
        [[ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" != io.github.open-in-google-macos.launcher ]]; then
        echo "Refusing to replace another app / 已有同名应用，未覆盖 $app"; exit 1
    fi
    codesign --verify --strict "$app"
    echo 'Reusing installed version. To upgrade, uninstall first.'
    echo '将重新配置已安装的版本。如需升级，请先卸载。'
else
    mkdir -p "$HOME/Applications"
    staging=$(mktemp -d "$HOME/Applications/.open-in-google.XXXXXXXX")
    /bin/bash ./Build.command "$staging"
    mv -n "$staging/$name.app" "$app"
    rmdir "$staging"
fi

echo 'Opening a file with this app uploads it to Google Drive. Edits stay in the cloud.'
echo '使用本应用打开文件会自动上传到 Google 云端硬盘，编辑仅保存在云端。'
if [[ ! -s "$config" ]]; then
    /usr/bin/python3 -I -B "$app/Contents/Resources/engine.py" --setup
else
    read -r -p 'Reconnect Google account? / 重新授权 Google 账号？ [y/N] ' reconnect
    if [[ "$reconnect" == y || "$reconnect" == Y ]]; then
        /usr/bin/python3 -I -B "$app/Contents/Resources/engine.py" --setup
    fi
fi

/usr/bin/python3 -I -B "$app/Contents/Resources/engine.py" --check-config
service="$HOME/Library/Services/Open in Google.workflow"
mkdir -p "$HOME/Library/Services"
if [[ -e "$service" || -L "$service" ]]; then
    if [[ -L "$service" ]] || ! diff -qr "Open in Google.workflow" "$service"; then
        echo 'Existing Quick Action differs. Left untouched. / 已有同名快速操作，未覆盖。'
        exit 1
    fi
else
    cp -R "Open in Google.workflow" "$service"
fi
/System/Library/CoreServices/pbs -update || true
echo 'Right-click → Quick Actions → Open in Google. Default applications unchanged.'
echo '右键 → 快速操作 → Open in Google。原默认应用保持不变。'
