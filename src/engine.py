"""Import user-selected local files into Google Drive using a private rclone remote."""

import argparse
import configparser
from contextlib import ExitStack, nullcontext
import fcntl
import hashlib
import hmac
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
        # Access tokens rotate. Bind cached IDs to the stable authorization instead.
        token = remote["token"]
        try:
            parsed = json.loads(token)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("refresh_token"), str):
            token = parsed["refresh_token"] or token
        return hmac.digest(token.encode(), b"open-in-google/drive.file/cache-v1", "sha256")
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
        clear_cache()
        os.replace(candidate, CONFIG)


def cache_path():
    return HOME / "links.json"


def clear_cache():
    cache_path().unlink(missing_ok=True)


def read_cache(secret):
    # Only opaque digest -> Drive ID pairs. Never execute a stored URL or command.
    path = cache_path()
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            return {}
        with path.open("rb") as stream:
            signature = stream.readline(66).strip()
            payload = stream.read(1024 * 1024 + 1)
        expected = hmac.new(secret, payload, "sha256").hexdigest().encode()
        if len(payload) <= 1024 * 1024 and hmac.compare_digest(signature, expected):
            entries = json.loads(payload)
            if isinstance(entries, dict):
                return entries
    except (OSError, ValueError):
        pass
    return {}


def write_cache(secret, entries):
    # Publish a complete signed snapshot so readers need not wait on a transfer.
    payload = json.dumps(dict(list(entries.items())[-2048:])).encode()
    signature = hmac.new(secret, payload, "sha256").hexdigest().encode()
    try:
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            new = Path(tmp) / "links.json"
            new.write_bytes(signature + b"\n" + payload)
            new.chmod(0o600)
            os.replace(new, cache_path())
    except OSError:
        # A cache failure must never trigger a second upload.
        print("Could not save links. 未能保存链接缓存。", file=sys.stderr)


def valid_id(file_id):
    return isinstance(file_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,256}", file_id)


def edit_url(editor, file_id):
    if not valid_id(file_id):
        raise ImportFailure(CONVERSION_ERROR)
    return f"https://docs.google.com/{editor}/d/{file_id}/edit"


def list_files():
    listing = json.loads(drive(CONFIG, "lsjson", FOLDER, "--files-only",
                               "--no-modtime", "--no-mimetype"))
    if not isinstance(listing, list):
        raise ImportFailure(DRIVE_ERROR)
    return listing


def lookup(title, suffix, listing=None):
    if listing is None:
        listing = list_files()
    # rclone presents native Workspace files as exportable Office files of size -1.
    result = None
    for item in listing:
        if not isinstance(item, dict):
            raise ImportFailure(DRIVE_ERROR)
        if item.get("Name") != title + suffix:
            continue
        file_id = item.get("ID")
        if item.get("Size") != -1 or not valid_id(file_id):
            raise ImportFailure(CONVERSION_ERROR)
        if result:
            raise ImportFailure("Multiple matching Drive files. Rename extra copies first. "
                                "云端存在多份同名文件，请先为多余副本改名。")
        result = file_id
    return result


def snapshot(source, target=None):
    """Hash exactly the bytes staged for upload. Never write back to the original."""
    digest = hashlib.sha256(os.fsencode(source) + b"\0")
    with source.open("rb") as src, (target.open("xb") if target else nullcontext()) as dst:
        before = os.fstat(src.fileno())
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
            if dst is not None:
                dst.write(chunk)
        after = os.fstat(src.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ImportFailure("File changed during import. Try again. 文件读取期间有变动，请重试。")
    return digest.hexdigest()


def acquire(stack, progress):
    lock = stack.enter_context((HOME / "queue").open("a"))
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        progress("waiting")
        fcntl.flock(lock, fcntl.LOCK_EX)
        progress("checking")


class Batch:
    """Only serialize cloud operations. Reuse verified listings within this batch."""

    def __init__(self, stack, progress, refresh):
        self.stack = stack
        self.progress = progress
        self.refresh = refresh
        self.locked = False
        self.listing = None

    def convert(self, source):
        source = source.absolute()
        ext = source.suffix.lower()
        if (ext not in EDITORS or source.is_symlink() or not source.is_file()
                or source.name.startswith("~$")):
            raise ImportFailure("Choose a regular Word, CSV, Excel or PowerPoint file. "
                                "请选择普通 Word、CSV、Excel 或 PowerPoint 文件。")
        editor, suffix = EDITORS[ext]
        self.progress("checking")
        key = snapshot(source)
        if not self.locked:
            if not self.refresh:
                cached = read_cache(check_config(CONFIG)).get(key)
                if valid_id(cached):
                    return edit_url(editor, cached)
            acquire(self.stack, self.progress)
            self.locked = True
        # A concurrent transfer or setup may have completed while we waited.
        secret = check_config(CONFIG)
        entries = read_cache(secret)
        if not self.refresh and valid_id(entries.get(key)):
            return edit_url(editor, entries[key])
        if self.refresh and key in entries:
            del entries[key]
            write_cache(secret, entries)
        title = source.stem[:100] + " · " + key[:16]
        if self.listing is None:
            self.listing = list_files()
        file_id = lookup(title, suffix, self.listing)
        if not file_id:
            with tempfile.TemporaryDirectory() as tmp:
                staged = Path(tmp) / ("input" + ext)
                if source.is_symlink() or snapshot(source, staged) != key:
                    raise ImportFailure("File changed. Retry. 文件有变动，请重试。")
                self.progress("uploading")
                self.listing = None
                drive(CONFIG, "copyto", str(staged), FOLDER + "/" + title + ext,
                      "--drive-import-formats", FORMATS, "--drive-allow-import-name-change",
                      "--immutable")
            self.listing = list_files()
            file_id = lookup(title, suffix, self.listing)
        if not file_id:
            raise ImportFailure(CONVERSION_ERROR)
        entries[key] = file_id
        write_cache(secret, entries)
        return edit_url(editor, file_id)


def open_files(files, test, batch):
    failed = False
    for index, source in enumerate(files, 1):
        try:
            url = batch.convert(source)
            batch.progress("opening")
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
    parser.add_argument("--refresh", action="store_true", help="Recheck Drive / 重新检查云端")
    parser.add_argument("--progress", action="store_true", help="Report stages / 输出进度")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)
    if (args.setup or args.check_config) == bool(args.files):
        parser.error("Use --setup alone or select files. 请单独运行 --setup 或选择文件。")
    def progress(stage):
        if args.progress:
            print("OIG_PROGRESS", stage, file=sys.stderr, flush=True)

    os.umask(0o077)
    try:
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        if HOME.is_symlink() or HOME.stat().st_uid != os.getuid():
            raise ImportFailure(AUTH_ERROR)
        HOME.chmod(0o700)
        with ExitStack() as stack:
            if args.setup:
                acquire(stack, progress)
                setup()
                return 0
            try:
                check_config(CONFIG)
            except ImportFailure:
                with ExitStack() as retry:
                    acquire(retry, progress)
                    try:
                        check_config(CONFIG)
                    except ImportFailure:
                        clear_cache()
                        raise
            if args.check_config:
                return 0
            return open_files(args.files, args.test, Batch(stack, progress, args.refresh))
    except ImportFailure as exc:
        print(exc, file=sys.stderr)
    except OSError:
        print("Check local file permissions. 请检查本地文件权限。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
