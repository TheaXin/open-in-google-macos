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
            engine.lookup("a", "document", ".docx")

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
            self.assertEqual(args[1:], [engine.FOLDER, "--files-only"])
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
        self.assertEqual(engine.main([path]), 1)
        self.listing[0].update(Size=-1, ID="../path?redirect")
        self.assertEqual(engine.main([path]), 1)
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
