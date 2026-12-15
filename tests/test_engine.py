"""Offline tests. No Google account, network access or local Office data required."""

import contextlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import engine


class ImportTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.home = self.root / "Application Support"
        self.config = self.home / "rclone.conf"
        self.stdout = stack.enter_context(contextlib.redirect_stdout(StringIO()))
        self.stderr = stack.enter_context(contextlib.redirect_stderr(StringIO()))
        stack.callback(os.umask, os.umask(0o077))
        stack.enter_context(patch.multiple(engine, HOME=self.home, CONFIG=self.config))
        stack.enter_context(patch.object(engine, "find_rclone", return_value="/fake/rclone"))
        self.browser = stack.enter_context(patch.object(subprocess, "call", return_value=0))
        self.runner = stack.enter_context(patch.object(subprocess, "run", side_effect=self.remote))
        self.listing = []
        self.uploads = []
        self.failure = None
        self.assertEqual(engine.main(["--setup"]), 0)

    def test_validate_without_network(self):
        self.runner.reset_mock()
        self.assertEqual(engine.main(["--check-config"]), 0)
        self.config.write_text("[personal]\ntype=drive\nscope=drive\ntoken=dummy\n")
        self.assertEqual(engine.main(["--check-config"]), 1)
        self.runner.assert_not_called()

    def test_ambiguous_cloud_names(self):
        self.listing = [dict(Name="a.docx", Size=-1, ID=x) for x in ("one","two")]
        with self.assertRaises(engine.ImportFailure):
            engine.lookup("a", ".docx")

    def remote(self, cmd, **kwargs):
        self.assertEqual(cmd[:2], ["/fake/rclone", "--config"])
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertFalse(any(k.startswith("RCLONE_") for k in kwargs["env"]))
        config = Path(cmd[2])
        args = cmd[5:]
        output = b"private-output"
        if args[0] == self.failure:
            return subprocess.CompletedProcess(cmd, 1, output)
        if args[0] == "config":
            self.assertIn("--no-output", args)
            self.assertEqual(args[1:6], ["create", "personal", "drive", "scope", "drive.file"])
            config.write_text("[personal]\ntype = drive\nscope = drive.file\ntoken = dummy\n")
        elif args[0] == "mkdir":
            self.assertEqual(args[1], engine.FOLDER)
        elif args[0] == "lsjson":
            self.assertEqual(args[1:], [engine.FOLDER, "--files-only", "--no-modtime", "--no-mimetype"])
            output = json.dumps(self.listing).encode()
        elif args[0] == "copyto":
            self.assertIn("--immutable", args)
            self.assertIn("--drive-allow-import-name-change", args)
            staged, destination = Path(args[1]), args[2]
            self.assertTrue(destination.startswith(engine.FOLDER + "/"))
            self.uploads.append((staged, staged.read_bytes()))
            suffix = engine.EDITORS[staged.suffix][1]
            self.listing.append({"Name": Path(destination).stem + suffix, "Size": -1,
                                 "ID": f"file-{len(self.uploads)}"})
        else:
            self.fail(f"Unexpected rclone command: {args[0]}")
        return subprocess.CompletedProcess(cmd, 0, output)

    def sample(self, name="报价 ' Q1.CSV"):
        path = self.root / name
        path.write_bytes(b"a,b\n1,2\n")
        return path

    def test_all_routes_and_unchanged_originals(self):
        parts = {"doc": "document", "docx": "document", "csv": "spreadsheets",
                 "xls": "spreadsheets", "xlsx": "spreadsheets",
                 "ppt": "presentation", "pptx": "presentation"}
        paths = [self.sample("test." + ext.upper()) for ext in parts]
        self.assertEqual(engine.main(["--", *map(str, paths)]), 0)
        self.assertEqual(len(self.uploads), len(paths))
        for n, path in enumerate(paths):
            staged, data = self.uploads[n]
            self.assertFalse(staged.exists())
            self.assertEqual(data, path.read_bytes())
            editor = parts[path.suffix.lower()[1:]]
            self.assertEqual(self.browser.call_args_list[n].args[0],
                             ["/usr/bin/open", f"https://docs.google.com/{editor}/d/file-{n+1}/edit"])

    def test_reopen_and_local_change(self):
        path = self.sample()
        args = ["--test", str(path)]
        self.assertEqual(engine.main(args), 0)
        self.assertEqual(engine.main(args), 0)
        self.assertEqual(len(self.uploads), 1)
        path.write_bytes(b"new")
        self.assertEqual(engine.main(args), 0)
        self.assertEqual(len(self.uploads), 2)
        self.assertEqual(self.stdout.getvalue().count("file-1/edit"), 2)
        self.browser.assert_not_called()

    def test_hot_open_avoids_network_staging_and_lock(self):
        path = self.sample()
        self.assertEqual(engine.main([str(path)]), 0)
        self.runner.reset_mock()
        with patch.object(engine, "acquire", side_effect=AssertionError), \
                patch.object(engine.tempfile, "TemporaryDirectory", side_effect=AssertionError):
            self.assertEqual(engine.main(["--progress", "--", str(path)]), 0)
        self.runner.assert_not_called()
        self.assertEqual(self.browser.call_count, 2)
        self.assertEqual(self.stderr.getvalue().splitlines(),
                         ["OIG_PROGRESS checking", "OIG_PROGRESS opening"])
        cache = engine.cache_path()
        self.assertEqual(cache.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("dummy", cache.read_text())
        self.assertNotIn(path.name, cache.read_text())

    def test_refresh_replaces_stale_id(self):
        path = str(self.sample())
        self.assertEqual(engine.main([path]), 0)
        self.listing[0]["ID"] = "replacement"
        self.assertEqual(engine.main(["--refresh", path]), 0)
        self.runner.reset_mock()
        self.assertEqual(engine.main([path]), 0)
        self.runner.assert_not_called()
        self.assertIn("replacement/edit", self.browser.call_args.args[0][1])
        self.assertEqual(len(self.uploads), 1)

    def test_tamper_rejected_and_invalid_id_cannot_redirect(self):
        path = self.sample()
        self.assertEqual(engine.main([str(path)]), 0)
        cache = engine.cache_path()
        cache.write_bytes(cache.read_bytes().replace(b"file-1", b"other-file"))
        self.assertEqual(engine.main([str(path)]), 0)
        self.assertIn("file-1/edit", self.browser.call_args.args[0][1])
        engine.write_cache(engine.check_config(self.config),
                           {engine.snapshot(path): "../evil?redirect"})
        self.assertEqual(engine.main([str(path)]), 0)
        self.assertIn("file-1/edit", self.browser.call_args.args[0][1])

    def test_reauth_and_bad_scope_clear_cache(self):
        path = str(self.sample())
        self.assertEqual(engine.main([path]), 0)
        self.assertEqual(engine.main(["--setup"]), 0)
        self.assertFalse(engine.cache_path().exists())
        self.assertEqual(engine.main([path]), 0)
        self.config.write_text("[personal]\ntype=drive\nscope=drive\ntoken=dummy")
        self.assertEqual(engine.main([path]), 1)
        self.assertFalse(engine.cache_path().exists())

    def test_rotating_access_token_and_switching_account(self):
        def set_tokens(refresh, access):
            token = json.dumps(dict(refresh_token=refresh, access_token=access))
            self.config.write_text("[personal]\ntype=drive\nscope=drive.file\ntoken=" + token)
        path = str(self.sample())
        set_tokens("first", "old")
        self.assertEqual(engine.main([path]), 0)
        set_tokens("first", "new")
        self.runner.reset_mock()
        self.assertEqual(engine.main([path]), 0)
        self.runner.assert_not_called()
        set_tokens("second", "another")
        self.listing.clear()
        self.assertEqual(engine.main([path]), 0)
        self.assertEqual(len(self.uploads), 2)
        self.assertIn("file-2/edit", self.browser.call_args.args[0][1])

    def test_batch_reuses_post_upload_listing(self):
        self.runner.reset_mock()
        paths = [str(self.sample("a.csv")), str(self.sample("b.doc"))]
        self.assertEqual(engine.main(["--progress", *paths]), 0)
        self.assertEqual(self.runner.call_count, 5)
        self.assertEqual(self.stderr.getvalue().count("OIG_PROGRESS uploading"), 2)
        self.assertNotIn("a.csv", self.stderr.getvalue())

    def test_concurrent_writer_double_check(self):
        path = self.sample()
        def concurrent(*args):
            engine.write_cache(engine.check_config(self.config),
                               {engine.snapshot(path): "concurrent"})
        self.runner.reset_mock()
        with patch.object(engine, "acquire", side_effect=concurrent):
            self.assertEqual(engine.main([str(path)]), 0)
        self.runner.assert_not_called()
        self.assertIn("concurrent/edit", self.browser.call_args.args[0][1])

    def test_change_before_upload_stops_transfer(self):
        path = self.sample()
        def update():
            path.write_bytes(b"changed")
            return []
        with patch.object(engine, "list_files", side_effect=update):
            self.assertEqual(engine.main([str(path)]), 1)
        self.assertFalse(self.uploads)

    def test_reject_unsafe_files_but_continue_batch(self):
        safe = self.sample()
        link = self.root / "alias.csv"
        link.symlink_to(safe)
        files = [link, self.sample("~$temp.doc"), self.sample("secret.txt"), self.root, safe]
        self.assertEqual(engine.main(["--", *map(str, files)]), 1)
        self.assertEqual(len(self.uploads), 1)
        self.assertNotIn("secret.txt", self.stderr.getvalue())

    def test_failed_reauth_keeps_config(self):
        self.config.write_text("existing")
        self.failure = "mkdir"
        self.assertEqual(engine.main(["--setup"]), 1)
        self.assertEqual(self.config.read_text(), "existing")
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("private-output", self.stdout.getvalue() + self.stderr.getvalue())

    def test_missing_auth_or_broad_scope_fails_closed(self):
        self.runner.reset_mock()
        self.config.write_text("[personal]\ntype=drive\nscope=drive\ntoken=dummy")
        self.assertEqual(engine.main([str(self.sample())]), 1)
        self.config.unlink()
        self.assertEqual(engine.main([str(self.sample())]), 1)
        self.runner.assert_not_called()

    def test_failed_lookup_never_uploads(self):
        self.failure = "lsjson"
        self.assertEqual(engine.main([str(self.sample())]), 1)
        self.assertFalse(self.uploads)
        self.browser.assert_not_called()

    def test_reject_wrong_type_and_malformed_id(self):
        path = str(self.sample())
        self.assertEqual(engine.main(["--test", path]), 0)
        self.listing[0]["Size"] = 30
        self.assertEqual(engine.main(["--refresh", path]), 1)
        self.listing[0].update(Size=-1, ID="../path?redirect")
        self.assertEqual(engine.main(["--refresh", path]), 1)
        self.browser.assert_not_called()
        self.assertEqual(len(self.uploads), 1)

    def test_browser_failure_is_reported(self):
        self.browser.return_value = 1
        self.assertEqual(engine.main([str(self.sample())]), 1)
        self.assertIn("浏览器", self.stderr.getvalue())

    def test_remote_environment_cannot_change_destination(self):
        with patch.dict(os.environ, {"RCLONE_CONFIG_PERSONAL_TYPE": "local"}):
            self.assertEqual(engine.main(["--test", str(self.sample())]), 0)


if __name__ == "__main__":
    unittest.main()
