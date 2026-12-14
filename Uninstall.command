#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
name='Open in Google for macOS'
app="$HOME/Applications/$name.app"
bin="$app/Contents/MacOS/OpenInGoogle"
if [[ ! -e "$app" ]]; then echo "Not installed / 未安装 $app"; exit 0; fi
if [[ -L "$app" || ! -x "$bin" ]] ||
    [[ "$(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist")" != io.github.open-in-google-macos.launcher ]]; then
    echo "Unexpected app. Nothing changed. / 同名应用不匹配，未作更改。"; exit 1
fi
codesign --verify --strict "$app"
"$bin" --status
echo "Restore defaults still pointing to this app and move it to Trash?"
echo "恢复仍关联本应用的原默认程序，并将下列应用移入废纸篓？"
echo "$app"
echo "$HOME/Library/Services/Open in Google.workflow"
echo 'Google files, local originals and account settings will stay in place.'
echo '云端文件、本地原件及本机账号设置都会保留。'
read -r -p '[y/N] ' answer
if [[ "$answer" != y && "$answer" != Y ]]; then exit 0; fi
if ! "$bin" --restore; then
    echo 'Restore incomplete. Choose another default in Finder → Get Info and retry.'
    echo '恢复未完成。请在访达「显示简介」里另选默认应用后重试。'
    exit 1
fi
"$bin" --trash-quick-action
/System/Library/CoreServices/pbs -update || true
"$bin" --trash-installed-app
echo 'Uninstalled / 卸载完成'
echo 'To disconnect, revoke access in Google and remove this private settings folder:'
echo '如需断开账号，请在 Google 中撤销授权，并移除以下本机私有设置目录。'
echo "$HOME/Library/Application Support/$name"
