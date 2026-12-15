<img src="assets/icon.png" width="92" alt="纸张与箭头">

# Open in Google for macOS

[English](README.md) · [MIT 许可证](LICENSE) · macOS 12 及以上

在访达右键点选文档，选择 **快速操作 → Open in Google**，浏览器就会打开转换后的云端副本。安装不会修改双击时使用的默认应用。

![操作示意：从访达打开 Sales.csv，在浏览器编辑表格](assets/demo.gif)

*动图为流程示意。实际转换时间取决于网络和文件大小。*

| 本地文件 | 在线编辑器 |
| --- | --- |
| Word · .doc、.docx | Google 文档 |
| CSV · .csv 和 Excel · .xls、.xlsx | Google 表格 |
| PowerPoint · .ppt、.pptx | Google 幻灯片 |

**凡是交给本应用打开的文件，都可能自动上传。** 请只打开允许存入所连接 Google 账号的文件。在线修改只保存在云端，本地原件不会随之改变。

## 安装

1. 准备 macOS 12 或更高版本、苹果命令行工具和近期版本的 [rclone](https://rclone.org/downloads/)。缺少命令行工具时，在终端运行 `xcode-select --install` 并等待安装完成。rclone 应位于 `/opt/homebrew/bin` 或 `/usr/local/bin`。已装 Homebrew 的用户可运行 `brew install rclone`，或按安装脚本提示安装。
2. 下载源码压缩包并解压，检查脚本后双击 **Install.command**，也可以在解压目录的终端运行 `bash Install.command`。安装程序会为当前 Mac 编译应用并在本地签名。此源码版未经苹果公证，没有开发者 ID 签名。
3. 在浏览器里选定 Google 账号，授予 rclone 有限的 `drive.file` 文件权限。打开在线文件时，请在浏览器使用相同账号。
4. 在访达用不含敏感信息的样本试开，右键选择 **快速操作 → Open in Google**。若未显示，请查看「服务」或自定义快速操作。也可用「打开方式 → Open in Google for macOS」。安装不会修改默认打开方式。

## 再次打开会发生什么？

转换后的文件保存在云端硬盘的 **Mac 双击打开** 文件夹。云端名称由原文件主名的前 100 个字符及短校验值组成，校验值根据本地绝对路径和内容计算。同一路径下内容不变的文件会复用匹配的云端副本，保留在线修改。修改或移动本地原件可能产生新副本。应用不会在后台同步。

### v1.1.0 快速打开

首次打开会检查云端，必要时上传并核实转换。再次打开相同文件时，本机校验路径和内容后直接打开之前的编辑链接。浏览器仍需联网加载。菜单栏会显示检查、排队、上传和打开等阶段。一次选中多个文件时可以共用云端查询结果。

应用在私有设置目录的 `links.json` 中保存最多 2,048 条文件摘要与云端文件 ID 的对应关系。缓存有完整性校验，未加密，不含原文件名或文档内容。重新授权会清空缓存。云端文件被删除或权限变化时，旧链接可能失效。要重新查询，可在终端运行下方命令并替换示例路径。若查不到对应副本，此操作会重新上传。

```sh
/usr/bin/python3 -I -B "$HOME/Applications/Open in Google for macOS.app/Contents/Resources/engine.py" --refresh -- "/path/to/file.docx"
```

## 隐私和常见问题

- 应用读取临时副本进行上传，不监控文件夹，不主动创建公开链接，也不向开发者发送文件。使用前请检查目标文件夹的共享权限。
- 本地授权配置以未加密文件保存于 `~/Library/Application Support/Open in Google for macOS/`，仅限当前用户访问。请勿分享该目录。切换浏览器账号不会改变已授权的上传账号。
- 格式转换可能改变字体、版式、公式、日期和数字前导零。重要数据请与原件对照。加密文档可能转换失败。请勿使用符号链接或 Office 临时锁文件。
- 授权失效或云端文件夹丢失时，在解压目录运行 `bash Install.command --reconnect`。请求超时后请先检查云端，再决定是否重试。rclone 的共享接口配额可能影响速度。
- 快速操作位于 `~/Library/Services/Open in Google.workflow`。如已有不同内容的同名工作流，安装程序会保留原件。

## 原地升级和卸载

解压新版本，运行 **Install.command** 即可。已有有效配置会直接复用，无需先卸载或重新授权。升级前旧应用会压缩备份到 `~/Library/Application Support/Open in Google for macOS/Backups/`。再次运行同一版本会跳过重复安装。

运行 **Uninstall.command**，确认后将快速操作和应用移到废纸篓。如曾手动把本应用设为默认，请先在访达「显示简介 → 打开方式 → 全部更改」另选应用。

本地原件、云端副本和账号配置会保留。若要彻底断开连接，请检查 [Google 账号关联](https://myaccount.google.com/connections)，并将上述设置目录移到废纸篓。撤销 rclone 权限可能影响同一账号的其他 rclone 配置。

## 构建和测试

```sh
/usr/bin/python3 -I -B -m unittest discover -s tests -v
./Build.command
```

请使用新的构建目录。离线测试会模拟云端操作。手动使用引擎的 `--test` 参数会**实际上传文件**并输出编辑链接。

本项目原创代码和图标、动图按 [MIT 许可证](LICENSE) 开放使用。[rclone](https://rclone.org/licence/) 另行安装，遵循其自身许可。本项目独立开发，与 Google 和苹果公司无隶属关系。Google 和相关产品名称为 Google LLC 的商标。macOS 和 Finder 为 Apple Inc. 的商标。
