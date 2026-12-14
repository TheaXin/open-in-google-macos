"""Import user-selected local files into Google Drive using a private rclone remote."""

import argparse
import configparser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


HOME = Path.home() / "Library/Application Support/Open in Google for macOS"
CONFIG = HOME / "rclone.conf"
FOLDER = "personal:Mac 双击打开"
EDITORS = {
    ".doc": ("document", ".docx"),
    ".docx": ("document", ".docx"),
    ".csv": ("spreadsheets", ".xlsx"),
    ".xls": ("spreadsheets", ".xlsx"),
    ".xlsx": ("spreadsheets", ".xlsx"),
    ".ppt": ("presentation", ".pptx"),
    ".pptx": ("presentation", ".pptx"),
}
FORMATS = ",".join(ext[1:] for ext in EDITORS)
AUTH_ERROR = "Run setup to authorize Google Drive. 请运行设置以授权 Google 云端硬盘。"
DRIVE_ERROR = ("Drive request failed. Check the network, authorization and storage. "
               "云端请求失败，请检查网络、授权和存储空间。")
CONVERSION_ERROR = ("Conversion not verified. Check the Drive folder before retrying. "
                    "未能确认格式转换，请先检查云端文件夹再重试。")


class ImportFailure(Exception):
    """Safe to display. Never expose raw subprocess output or OAuth tokens."""


def find_rclone():
    # Finder typically has a minimal PATH. Avoid resolving relative PATH entries.
    paths = ["/opt/homebrew/bin", "/usr/local/bin", str(HOME / "bin")]
    paths.extend(p for p in os.get_exec_path() if os.path.isabs(p))
    binary = shutil.which("rclone", path=os.pathsep.join(paths))
    if not binary:
        raise ImportFailure("Install rclone first. 请先安装 rclone。")
    return binary


def drive(config, *args, timeout=300):
    # Never let a global rclone environment override the destination or enable dumps.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RCLONE_")}
    cmd = [find_rclone(), "--config", str(config), "--retries", "1", *args]
    try:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ImportFailure("Request timed out. Check Drive before retrying. "
                            "请求超时，请先查看云端文件夹再重试。") from None
    if result.returncode:
        raise ImportFailure(DRIVE_ERROR)
    return result.stdout


def check_config(config):
    parser = configparser.ConfigParser(interpolation=None)
    try:
        if config.is_symlink() or not config.is_file():
            raise ImportFailure(AUTH_ERROR)
        parser.read(config, encoding="utf-8")
        remote = parser["personal"]
        if (remote.get("type") != "drive" or remote.get("scope") != "drive.file"
                or not remote.get("token")):
            raise ImportFailure(AUTH_ERROR)
    except (configparser.Error, KeyError, UnicodeError):
        raise ImportFailure(AUTH_ERROR) from None


def setup():
    # A failed reauthorization must leave any working configuration intact.
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        candidate = Path(tmp) / "rclone.conf"
        drive(candidate, "config", "create", "personal", "drive", "scope", "drive.file",
              "--no-output", "--auto-confirm", timeout=600)
        check_config(candidate)
        drive(candidate, "mkdir", FOLDER)
        candidate.chmod(0o600)
        os.replace(candidate, CONFIG)


def lookup(title, editor, suffix):
    listing = json.loads(drive(CONFIG, "lsjson", FOLDER, "--files-only"))
    if not isinstance(listing, list):
        raise ImportFailure(DRIVE_ERROR)
    # rclone presents native Workspace files as exportable Office files of size -1.
    result = None
    for item in listing:
        if not isinstance(item, dict):
            raise ImportFailure(DRIVE_ERROR)
        if item.get("Name") != title + suffix:
            continue
        file_id = item.get("ID")
        if (item.get("Size") != -1 or not isinstance(file_id, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]+", file_id)):
            raise ImportFailure(CONVERSION_ERROR)
        if result:
            raise ImportFailure("Multiple matching Drive files. Rename extra copies first. "
                                "云端存在多份同名文件，请先为多余副本改名。")
        result = f"https://docs.google.com/{editor}/d/{file_id}/edit"
    return result


def snapshot(source, target):
    """Hash exactly the bytes staged for upload. Never write back to the original."""
    digest = hashlib.sha256(os.fsencode(source) + b"\0")
    with source.open("rb") as src, target.open("xb") as dst:
        before = os.fstat(src.fileno())
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
            dst.write(chunk)
        after = os.fstat(src.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ImportFailure("File changed during import. Try again. 文件读取期间有变动，请重试。")
    return digest.hexdigest()[:16]


def convert(source):
    source = source.absolute()
    ext = source.suffix.lower()
    if (ext not in EDITORS or source.is_symlink() or not source.is_file()
            or source.name.startswith("~$")):
        raise ImportFailure("Choose a regular Word, CSV, Excel or PowerPoint file. "
                            "请选择普通 Word、CSV、Excel 或 PowerPoint 文件。")
    editor, suffix = EDITORS[ext]
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / ("input" + ext)
        key = snapshot(source, staged)
        title = source.stem[:100] + " · " + key
        url = lookup(title, editor, suffix)
        if not url:
            drive(CONFIG, "copyto", str(staged), FOLDER + "/" + title + ext,
                  "--drive-import-formats", FORMATS, "--drive-allow-import-name-change",
                  "--immutable")
            url = lookup(title, editor, suffix)
        if not url:
            raise ImportFailure(CONVERSION_ERROR)
        return url


def open_files(files, test):
    check_config(CONFIG)
    failed = False
    for index, source in enumerate(files, 1):
        try:
            url = convert(source)
            if test:
                print(url)
            elif subprocess.call(["/usr/bin/open", url], stderr=subprocess.DEVNULL):
                raise ImportFailure("Browser launch failed. 无法打开浏览器。")
        except (ImportFailure, OSError, ValueError) as exc:
            message = str(exc) if isinstance(exc, ImportFailure) else (
                "Check file access and Drive availability. 请检查文件权限及云端连接。")
            print(f"[{index}/{len(files)}] {message}", file=sys.stderr)
            failed = True
    return int(failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--setup", action="store_true", help="Authorize Google Drive / 授权")
    options.add_argument("--check-config", action="store_true", help="Validate settings offline / 离线检查设置")
    options.add_argument("--test", action="store_true",
                         help="Import and print edit URLs without opening / 导入后只输出链接")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)
    if (args.setup or args.check_config) == bool(args.files):
        parser.error("Use --setup alone or select files. 请单独运行 --setup 或选择文件。")
    os.umask(0o077)
    try:
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        if HOME.is_symlink() or HOME.stat().st_uid != os.getuid():
            raise ImportFailure(AUTH_ERROR)
        HOME.chmod(0o700)
        with (HOME / "queue").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.check_config:
                check_config(CONFIG)
                return 0
            if args.setup:
                setup()
                return 0
            return open_files(args.files, args.test)
    except ImportFailure as exc:
        print(exc, file=sys.stderr)
    except OSError:
        print("Check local file permissions. 请检查本地文件权限。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
