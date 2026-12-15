<img src="assets/icon.png" width="92" alt="Paper and an arrow">

# Open in Google for macOS

[简体中文](README.zh-CN.md) · [MIT license](LICENSE) · macOS 12+

Right-click a document in Finder and choose **Quick Actions → Open in Google**. Edit the converted copy in your browser. Installation leaves your double-click defaults unchanged.

![Illustrated workflow from Sales.csv in Finder to an editable spreadsheet](assets/demo.gif)

*Workflow illustration. Conversion time depends on your connection and file size.*

| Local file | Opens in |
| --- | --- |
| Word · .doc, .docx | Google Docs |
| CSV · .csv and Excel · .xls, .xlsx | Google Sheets |
| PowerPoint · .ppt, .pptx | Google Slides |

**Every file opened with this utility can upload automatically.** Use only files you are allowed to put in your connected Google account. Browser edits stay in Drive. Your local original stays unchanged.

## Install

1. Use macOS 12 or later with the Apple Command Line Tools and a recent [rclone](https://rclone.org/downloads/) in `/opt/homebrew/bin` or `/usr/local/bin`. If needed, run `xcode-select --install` and wait for setup to finish. Homebrew users can run `brew install rclone`.
2. Download and extract the source ZIP. Review the scripts and double-click **Install.command**. Alternatively, in Terminal inside the extracted folder, run `bash Install.command`. The installer builds for your Mac and signs the app locally. This source release has no Apple notarization or Developer ID signature.
3. In the browser, authorize rclone for the intended Google account. The app requests the limited `drive.file` scope. Choose the same account in your browser when opening links.
4. Right-click a non-sensitive sample in Finder → **Quick Actions → Open in Google**. If hidden, check **Services** or customize Quick Actions. You can also use **Open With → Open in Google for macOS**. Installation leaves default apps unchanged.

## What happens on a second click?

Drive stores converted copies in **Mac 双击打开**. The name includes the first 100 characters of the file stem and a short hash of its absolute path and bytes. Opening an unchanged file at the same path reuses the matching cloud copy, including your online edits. Changing or moving the local file can produce another copy. There is no background sync.

### Fast reopening in v1.1.0

The first open checks Drive, uploads if needed and verifies conversion. When the path and contents match, subsequent opens use the saved edit link without waiting for a Drive listing. The browser still needs a network connection. Menu bar messages show checking, waiting, uploading and opening. Multiple selections can share Drive listings.

The private settings folder holds up to 2,048 file digests and Drive IDs in `links.json`. This integrity-checked cache is unencrypted and contains no original names or document contents. Reconnecting clears it. If a file was deleted or permissions changed, the saved link may stop working. Replace the example path below to refresh the link. This can upload a new copy if no match is found.

```sh
/usr/bin/python3 -I -B "$HOME/Applications/Open in Google for macOS.app/Contents/Resources/engine.py" --refresh -- "/path/to/file.docx"
```

## Privacy and troubleshooting

- A private temporary copy is read for upload. The app does not monitor folders, create public sharing links or send files to the developer. Check Drive folder permissions before use.
- The local OAuth configuration is a private, unencrypted file under `~/Library/Application Support/Open in Google for macOS/`. Never share this directory. Only the account selected during setup receives uploads, even when a different account is active in the browser.
- Conversion can change fonts, layout, formulas, dates and leading zeros. Check important values against the original. Password-protected files may fail. Avoid symbolic links and Office lock files.
- For authorization errors or a missing Drive folder, run `bash Install.command --reconnect` from the extracted folder. After a timeout, check Drive before retrying. Shared rclone API quotas may slow requests.
- The Quick Action lives in `~/Library/Services/Open in Google.workflow`. If a different workflow already uses this name, the installer leaves it intact.

## Upgrade in place or remove

Extract the new release and run **Install.command**. It reuses a valid configuration and saves the previous app as a ZIP in `~/Library/Application Support/Open in Google for macOS/Backups/`. No uninstall or repeat sign-in is needed. Running the same version again skips the rebuild.

Run **Uninstall.command** to review and move the installed Quick Action and app to Trash. If you manually set this app as a default, first select another app in Finder → Get Info → Open with → Change All.

Local originals, Drive copies and account settings remain. To disconnect fully, review [Google account connections](https://myaccount.google.com/connections) and move the settings folder above to Trash. Revoking rclone access may affect other rclone configurations on that account.

## Build and test

```sh
/usr/bin/python3 -I -B -m unittest discover -s tests -v
./Build.command
```

Use a fresh build directory. Offline tests simulate Drive. The engine's `--test` option performs a **real upload** and prints the edit URL.

[MIT](LICENSE) covers this project's original code and artwork. [rclone](https://rclone.org/licence/) is installed separately under its own license. Independent project, unaffiliated with Google or Apple. Google, Google Drive, Google Docs, Google Sheets and Google Slides are trademarks of Google LLC. macOS and Finder are trademarks of Apple Inc.
