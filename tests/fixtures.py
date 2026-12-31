"""Synthetic drives. Never dispatch cleanup to the developer's actual profile."""
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "skills" / "all-drive-cleanup" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import candidates as rules
import cleanup
import win_drives as wd


class Sandbox(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.gettempdir()).resolve()
        tmp = tempfile.TemporaryDirectory(prefix="adc sandbox ", dir=base)
        self.root = Path(tmp.name).resolve()
        self.assertEqual(self.root.parent, base)
        self.assertTrue(self.root.name.startswith("adc sandbox "))
        self.addCleanup(tmp.cleanup)
        self.c = self.make_drive("C")
        self.d = self.make_drive("D")
        self.local = self.c.root / "Users" / "阿明" / "AppData" / "Local"
        self.local.mkdir(parents=True)
        self.temp = self.local / "Temp"
        self.temp.mkdir()
        self.volumes = [self.c, self.d]

    def make_drive(self, name, kind="fixed", fs="NTFS", reason=""):
        path = self.root / name
        path.mkdir()
        return wd.Drive(
            name + ":",
            path,
            kind,
            fs,
            os.lstat(path).st_dev & 0xFFFFFFFF,
            128 * 2**30,
            12 * 2**30,
            reason,
        )

    def file(self, path, age=45, data=b"test payload"):
        self.assertIn(self.root, path.resolve().parents)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        timestamp = time.time() - age * 86400
        os.utime(path, (timestamp, timestamp))
        return path

    def snapshot(self, category="user-temp", drive=None, days=14):
        return rules.snapshot(drive or self.c, self.local, category, days)

    def cli(self, *args):
        output, error = io.StringIO(), io.StringIO()
        with patch.object(wd, "drives", return_value=self.volumes), patch.object(
            wd, "local_app_data", return_value=self.local
        ), redirect_stdout(output), redirect_stderr(error):
            try:
                rc = cleanup.main(list(args))
            except SystemExit as exc:
                rc = exc.code
        return rc, output.getvalue(), error.getvalue()
