import os
import stat
import time
from dataclasses import replace
from unittest.mock import patch

from fixtures import Sandbox, rules, wd


class Rules(Sandbox):
    def test_temp_is_direct_and_extension_limited(self):
        allowed = [self.file(self.temp / name) for name in ("old.TmP", "旧 件.temp")]
        for name in ("note.txt", "note.tmp.pdf", "draft.docx", "dir/test.tmp", "a.bat", ".tmp"):
            self.file(self.temp / name)
        self.file(self.local / "Downloads" / "old.tmp")
        self.file(self.temp / "too-new.tmp", age=2)
        self.file(self.temp / "future.tmp", age=-1)
        self.file(self.temp / "zero.tmp", data=b"")
        self.assertCountEqual([i.path for i in self.snapshot().items], allowed)

    def test_root_temp_age_and_scope(self):
        chosen = self.file(self.d.root / "Temp" / "sample.tmp", 32)
        self.file(self.d.root / "Tmp" / "recent.temp", 27)
        self.file(self.d.root / "Projects" / "Temp" / "backup.tmp")
        self.file(self.d.root / "Temp" / "nested" / "backup.tmp")
        self.file(self.d.root / "Windows" / "Temp" / "old.tmp")
        g = self.snapshot("drive-temp", self.d, 7)
        self.assertEqual(g.days, 30)
        self.assertEqual([i.path for i in g.items], [chosen])
        self.assertFalse(self.snapshot("drive-temp", self.c).items)
        self.assertFalse(self.snapshot("drive-temp", self.d, 90).items)

    def test_hard_links_and_readonly_are_never_candidates(self):
        target = self.file(self.temp / "hard.tmp")
        os.link(target, self.local / "work.docx")
        self.assertFalse(self.snapshot().items)
        if os.name == "nt":
            locked = self.file(self.temp / "read-only.tmp")
            os.chmod(locked, stat.S_IREAD)
            self.addCleanup(os.chmod, locked, stat.S_IWRITE)
            self.assertFalse(self.snapshot().items)

    def test_skips_reparse_point_at_intermediate_component(self):
        outside = self.root / "other-user"
        self.file(outside / "Temp" / "x.tmp")
        link = self.c.root / "redirect"
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
            self.addCleanup(os.rmdir, link)
        else:
            link.symlink_to(outside, target_is_directory=True)
        g = rules.snapshot(self.c, link, "user-temp", 14)
        self.assertFalse(g.items)
        self.assertGreater(g.skipped, 0)

    def test_skips_reparse_point_in_cache_tree(self):
        outside = self.root / "other-profile"
        self.file(outside / "Cache" / "Cache_Data" / "f_abcdef")
        link = self.local / "Google" / "Chrome" / "User Data" / "Default"
        link.parent.mkdir(parents=True)
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
            self.addCleanup(os.rmdir, link)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertFalse(self.snapshot("browser-cache").items)

    def test_browser_payloads_only(self):
        chosen = []
        for profile in ("Google/Chrome/User Data/Default", "Microsoft/Edge/User Data/Profile 3"):
            p = self.local / profile
            cache = p / "Cache" / "Cache_Data"
            for name in ("f_aa22f1", "ab" * 8 + "_0"):
                chosen.append(self.file(cache / name))
            self.file(cache / "index")
            self.file(cache / "cookies")
            self.file(cache / "f_aa22f1.bak")
            self.file(p / "History")
            self.file(p / "Network" / "Cookies")
            self.file(p / "Login Data")
            self.file(p / "Session Storage" / "f_aa22f1")
        self.assertCountEqual([i.path for i in self.snapshot("browser-cache").items], chosen)

    def test_pip_only_accepts_correct_hash_layout(self):
        cache = self.local / "pip" / "Cache"
        digest = "123ef" + "0" * 51
        p = cache / "http-v2" / "1/2/3/e/f"
        wanted = self.file(p / (digest + ".body"))
        self.file(p / "copy.zip")
        self.file(p / ("f" * 56))
        self.file(cache / "wheels" / digest)
        self.assertEqual([i.path for i in self.snapshot("pip-http").items], [wanted])

    def test_npm_and_dumps_restrict_names(self):
        logs = self.local / "npm-cache" / "_logs"
        dumps = self.local / "CrashDumps"
        log = self.file(logs / "2025-09-21T13_49_12_144Z-debug-0.log")
        dump = self.file(dumps / "app.exe.1234.dmp")
        self.file(logs / "company.log")
        self.file(dumps / "archive.dmp")
        self.file(dumps / "new.exe.24.dmp", age=20)
        self.assertEqual([i.path for i in self.snapshot("npm-logs").items], [log])
        self.assertEqual([i.path for i in self.snapshot("crash-dumps").items], [dump])

    def test_read_only_media_cannot_issue_codes(self):
        self.file(self.temp / "test.tmp")
        for volume in (replace(self.c, kind="removable"), replace(self.c, fs="exFAT")):
            g = self.snapshot(drive=volume)
            self.assertEqual(len(g.items), 1)
            self.assertIsNone(g.code())

    def test_budget_blocks_partial_groups(self):
        for name in ("x.tmp", "y.tmp"):
            self.file(self.temp / name)
        with patch.object(rules, "MAX_ENTRIES", 1):
            g = self.snapshot()
        self.assertTrue(g.incomplete)
        self.assertIsNone(g.code())

    def test_ignores_environment_and_outside_root(self):
        external = self.root / "outsider"
        self.file(external / "Temp" / "x.tmp")
        with patch.dict(os.environ, {"TEMP": str(external), "LOCALAPPDATA": str(external)}):
            self.assertFalse(self.snapshot().items)
            self.assertFalse(rules.snapshot(self.c, external, "user-temp", 7).items)
        self.assertFalse(rules.safe_directory(self.c.root / ".." / "outsider", self.c))


class Approval(Sandbox):
    def setUp(self):
        super().setUp()
        self.target = self.file(self.temp / "sample.tmp")
        self.code = self.snapshot().code()

    def check(self, *codes):
        return rules.recheck(list(codes), self.volumes, self.local)

    def test_stable_recheck_uses_frozen_cutoff(self):
        self.file(self.temp / "more-recent.tmp", age=13.999)
        with patch.object(time, "time", return_value=time.time() + 120):
            group = self.check(self.code)[0]
        self.assertEqual([i.path for i in group.items], [self.target])

    def test_changed_file_blocks_cleanup(self):
        self.target.write_bytes(b"different data")
        with self.assertRaises(ValueError):
            self.check(self.code)

    def test_added_matching_file_blocks_cleanup(self):
        self.file(self.temp / "extra.tmp")
        with self.assertRaises(ValueError):
            self.check(self.code)

    def test_removed_file_blocks_cleanup(self):
        self.target.unlink()
        with self.assertRaises(ValueError):
            self.check(self.code)

    def test_different_machine_or_volume_rejected(self):
        self.volumes = [replace(self.c, serial=self.c.serial + 1)]
        with self.assertRaises(ValueError):
            self.check(self.code)

    def test_expired_future_modified_or_duplicate_codes(self):
        for delta in (-20, 1800, 5000):
            with patch.object(time, "time", return_value=time.time() + delta):
                with self.assertRaises(ValueError):
                    self.check(self.code)
        for wrong in (
            "*",
            self.code.replace(".C.", ".D."),
            self.code + "0",
            self.code.replace("user-temp", "drive-temp"),
            self.code.replace(".14.", ".7."),
        ):
            with self.assertRaises(ValueError):
                self.check(wrong)
        with self.assertRaises(ValueError):
            self.check(self.code, self.code)
