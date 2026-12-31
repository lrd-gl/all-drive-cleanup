import hashlib
from pathlib import Path
import subprocess
import sys
import zipfile

from fixtures import Sandbox, REPO, SCRIPTS

sys.path.insert(0, str(REPO / "tools"))
import build_release


class Release(Sandbox):
    def test_zip_is_deterministic_and_self_contained(self):
        first, digest = build_release.build(self.root / "one")
        second, _ = build_release.build(self.root / "two")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(digest, hashlib.sha256(first.read_bytes()).hexdigest())
        target = self.root / "installed"
        with zipfile.ZipFile(first) as zf:
            for entry in zf.namelist():
                self.assertTrue(entry.startswith("all-drive-cleanup/"))
                self.assertNotIn("..", Path(entry).parts)
                self.assertNotIn("__pycache__", entry)
                self.assertNotIn("tests/", entry)
                self.assertNotIn(".html", entry)
                self.assertNotIn(".json", entry)
            zf.extractall(target)
        skill = target / "all-drive-cleanup"
        self.assertTrue((skill / "SKILL.md").is_file())
        files = list((SCRIPTS).glob("*.py")) + list(SCRIPTS.glob("*.css"))
        for path in files:
            self.assertEqual(
                (skill / "scripts" / path.name).read_bytes(),
                path.read_bytes().replace(b"\r\n", b"\n"),
            )
        result = subprocess.run(
            [sys.executable, "-B", str(skill / "scripts" / "cleanup.py"), "--version"],
            cwd=self.root,
            capture_output=True,
            check=True,
            text=True,
        )
        self.assertIn("v" + result.stdout.strip().split()[-1], first.name)
