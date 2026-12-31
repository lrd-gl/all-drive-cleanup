from dataclasses import replace
import json
import os
import time
import unittest
from unittest.mock import patch

from fixtures import Sandbox, cleanup, rules, wd
import report
import usage


class Interface(Sandbox):
    def test_preview_only_and_no_details_by_default(self):
        p = self.file(self.temp / "旧的.tmp")
        with patch.object(wd, "remove_verified") as remove:
            rc, text, err = self.cli()
            self.assertEqual((rc, err), (0, ""))
            self.assertIn("只读预览", text)
            self.assertNotIn(p.name, text)
            rc, result, _ = self.cli("scan", "--json")
            self.assertEqual(rc, 0)
            data = json.loads(result)
            self.assertEqual(data["eligible_bytes"], p.stat().st_size)
            self.assertEqual(data["drives"][0]["eligible_bytes"], p.stat().st_size)
            self.assertEqual(data["drives"][1]["eligible_bytes"], 0)
            self.assertNotIn("files", data["groups"][0])
            code = data["groups"][0]["code"]
            rc, out, _ = self.cli("review", code, "--json")
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out)["groups"][0]["files"][0]["path"], str(p))
            remove.assert_not_called()
        self.assertTrue(p.exists())

    def test_invalid_or_ambiguous_flags_rejected_before_mutation(self):
        p = self.file(self.temp / "old.tmp")
        code = self.snapshot().code()
        examples = [
            ["clean"],
            ["clean", "--approve", code],
            ["clean", "--permanent"],
            ["clean", "--approve", code, "--perm"],
            ["clean", "--approve", "*", "--permanent"],
            ["clean", "--approve", code, "--permanent", "--drive", "C:"],
            ["scan", "--drive", ".."],
            ["scan", "--drive", "D:\\Downloads"],
            ["scan", "--drive", "\\\\host\\share"],
            ["scan", "--days", "0"],
            ["scan", "--days", "5000"],
            ["scan", "--category", "everything"],
            ["scan", "--permanent"],
        ]
        with patch.object(wd, "remove_verified") as remove:
            for args in examples:
                with self.subTest(command=args[0]):
                    self.assertEqual(self.cli(*args)[0], 2)
            remove.assert_not_called()
        self.assertTrue(p.exists())

    def test_all_groups_checked_before_any_changes(self):
        p = self.file(self.temp / "sample.tmp")
        q = self.file(self.d.root / "Temp" / "another.tmp")
        code, changed = self.snapshot().code(), self.snapshot("drive-temp", self.d).code()
        q.write_bytes(b"edited")
        rc, out, _ = self.cli(
            "clean", "--approve", code, "--approve", changed, "--permanent", "--json"
        )
        self.assertEqual(rc, 2)
        self.assertIn("error", json.loads(out))
        self.assertTrue(p.is_file())
        self.assertTrue(q.is_file())

    def test_category_and_age_filters_are_respected(self):
        self.file(self.temp / "a.tmp", 21)
        self.file(self.temp / "b.tmp", 31)
        self.file(self.d.root / "Temp" / "other.tmp")
        rc, out, _ = self.cli(
            "scan",
            "--days",
            "30",
            "--category",
            "user-temp",
            "--category",
            "user-temp",
            "--json",
            "--details",
        )
        self.assertEqual(rc, 0)
        groups = json.loads(out)["groups"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["count"], 1)
        self.assertTrue(groups[0]["files"][0]["path"].endswith("b.tmp"))

    def test_no_selection_returns_nonzero(self):
        self.volumes = [replace(self.d, reason="volume-unavailable")]
        rc, out, _ = self.cli("scan", "--json")
        self.assertEqual(rc, 2)
        data = json.loads(out)
        self.assertEqual(data["groups"], [])
        self.assertEqual(data["drives"][0]["reason"], "volume-unavailable")

    def test_english_and_chinese_capacity(self):
        rc, en, _ = self.cli("drives", "--lang", "en")
        self.assertEqual(rc, 0)
        self.assertIn("116.00 GiB", en)
        self.assertIn("12.00 GiB", en)
        self.assertIn("可用", self.cli("drives")[1])
        self.assertEqual(cleanup.letter("d:\\"), "D:")
        self.assertEqual(cleanup.letter("c"), "C:")

    def test_read_errors_are_reported(self):
        with patch.object(os, "scandir", side_effect=PermissionError):
            g = self.snapshot()
            self.assertGreater(g.restricted, 0)
            self.assertIsNone(g.code())

    def test_graceful_partial_failure(self):
        self.file(self.temp / "a.tmp")
        self.file(self.temp / "b.tmp")
        code = self.snapshot().code()
        with patch.object(wd, "remove_verified", side_effect=[PermissionError(), None]) as remove:
            rc, out, _ = self.cli("clean", "--approve", code, "--permanent", "--json")
        self.assertEqual(rc, 3)
        r = json.loads(out)["results"][0]
        self.assertEqual(r["failed_count"], 1)
        self.assertEqual(r["deleted_count"], 1)
        self.assertEqual(remove.call_count, 2)

    def test_expiry_during_execution_skips_remaining(self):
        path = self.file(self.temp / "target.tmp")
        g = self.snapshot()
        g.issued = int(time.time()) - rules.VALID_SECONDS
        result = cleanup.execute([g])
        self.assertEqual(result["results"][0]["failures"], {"expired": 1})
        self.assertTrue(path.is_file())


class AnalysisAndReports(Sandbox):
    def test_large_files_are_ranked_but_never_approved(self):
        p = self.file(self.d.root / "Downloads" / "saved.iso", data=b"x" * 2**20)
        self.file(self.d.root / "Projects" / "large.tgz", data=b"z" * 2**21)
        self.file(self.d.root / "Windows" / "hidden.bin", data=b"t" * 2**22)
        self.file(self.d.root / "$Recycle.Bin" / "r", data=b"x")
        rc, out, _ = self.cli("scan", "--deep", "--large-mib", "1", "--top", "1", "--json")
        self.assertEqual(rc, 0)
        data = json.loads(out)
        a = data["drives"][1]["analysis"]
        self.assertEqual(a["files"], 2)
        self.assertEqual(a["logical_bytes"], 3 * 2**20)
        self.assertEqual(len(a["large_files"]), 1)
        self.assertTrue(a["large_files"][0]["path"].endswith("large.tgz"))
        self.assertEqual(a["excluded"], 2)
        self.assertEqual(data["eligible_bytes"], 0)
        self.assertTrue(p.exists())

    def test_entry_and_time_budgets_report_partial_status(self):
        for name in ("a", "b", "c"):
            self.file(self.d.root / name)
        a = usage.analyze(self.d, max_entries=1)
        self.assertEqual(a["entries"], 1)
        self.assertEqual(a["stopped_by"], "entries")
        with patch.object(time, "monotonic", side_effect=[0, 5]):
            self.assertEqual(usage.analyze(self.d, seconds=1)["stopped_by"], "time")

    def test_does_not_follow_directory_links_or_loops(self):
        link = self.d.root / "redirect"
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(self.c.root), str(link))
            self.addCleanup(os.rmdir, link)
        else:
            link.symlink_to(self.c.root, target_is_directory=True)
        self.file(self.c.root / "secret")
        a = usage.analyze(self.d)
        self.assertEqual(a["files"], 0)
        self.assertEqual(a["excluded"], 1)

    def test_offline_html_escapes_names_and_omits_approval_codes(self):
        self.file(self.temp / "private.tmp")
        data = cleanup.preview(
            cleanup.arguments(["scan", "--deep", "--details"]), self.volumes, self.local
        )
        data["version"] = cleanup.VERSION
        row = {"path": "<script>alert('path')</script>\u202e", "bytes": 2**20}
        data["drives"][0]["analysis"]["large_files"].append(row)
        doc = report.html(data, "zh")
        self.assertIn("只读预览", doc)
        self.assertNotIn(data["groups"][0]["code"], doc)
        self.assertNotIn("private.tmp", doc)
        self.assertNotIn("<script", doc.lower())
        self.assertNotIn("\u202e", doc)
        self.assertIn("&lt;script&gt;", doc)
        self.assertIn("default-src 'none'", doc)
        self.assertIn("116.00 GiB", doc)
        self.assertIn("Storage rankings", report.html(data, "en"))
        self.assertEqual(report.plain("a\x1bb"), "a\\u001bb")

    def test_html_requires_new_file(self):
        dst = self.root / "report.html"
        rc, _, _ = self.cli("scan", "--html", str(dst))
        self.assertEqual(rc, 0)
        original = dst.read_bytes()
        self.assertIn("磁盘空间报告", original.decode())
        self.assertEqual(self.cli("scan", "--html", str(dst))[0], 2)
        self.assertEqual(original, dst.read_bytes())
        self.assertEqual(self.cli("scan", "--html", str(dst.with_suffix(".txt")))[0], 2)


@unittest.skipUnless(os.name == "nt", "Requires real Win32 handles")
class NativeSafety(Sandbox):
    def test_end_to_end_only_one_approved_group(self):
        keep = [
            self.file(self.temp / "other-drive.tmp"),
            self.file(self.d.root / "Downloads" / "project.tmp"),
            self.file(self.d.root / "Temp" / "nested" / "a.tmp"),
            self.file(self.d.root / "Temp" / "memo.docx"),
            self.file(self.d.root / "Temp" / "recent.tmp", 3),
        ]
        approved = [
            self.file(self.d.root / "Temp" / "试 验.tmp"),
            self.file(self.d.root / "Tmp" / "old.temp"),
        ]
        expected = sum(p.stat().st_size for p in approved)
        code = self.snapshot("drive-temp", self.d).code()
        rc, out, _ = self.cli("clean", "--approve", code, "--permanent", "--json")
        self.assertEqual(rc, 0, out)
        data = json.loads(out)
        self.assertEqual(data["results"][0]["deleted_logical_bytes"], expected)
        self.assertEqual(len(data["measurements"]), 1)
        self.assertTrue(all(p.is_file() for p in keep))
        self.assertFalse(any(p.exists() for p in approved))
        self.assertEqual(self.cli("clean", "--approve", code, "--permanent")[0], 2)

    def test_lowercase_temp_folder(self):
        target = self.file(self.d.root / "temp" / "old.tmp")
        code = self.snapshot("drive-temp", self.d).code()
        rc, out, _ = self.cli("clean", "--approve", code, "--permanent", "--json")
        self.assertEqual(rc, 0, out)
        self.assertFalse(target.exists())

    def test_handle_refuses_replacement_with_same_name_size_and_time(self):
        target = self.file(self.temp / "original.tmp")
        item = self.snapshot().items[0]
        target.rename(self.temp / "kept.txt")
        target.write_bytes(b"test payload")
        os.utime(target, ns=(item.mtime_ns, item.mtime_ns))
        with self.assertRaises(OSError):
            wd.remove_verified(self.c, item)
        self.assertTrue(target.exists())

    def test_handle_refuses_hard_link_added_after_scan(self):
        target = self.file(self.temp / "single.tmp")
        item = self.snapshot().items[0]
        os.link(target, self.local / "other.tmp")
        with self.assertRaises(OSError):
            wd.remove_verified(self.c, item)
        self.assertTrue(target.exists())

    def test_handle_refuses_parent_junction_swap(self):
        import _winapi

        target = self.file(self.temp / "x.tmp")
        item = self.snapshot().items[0]
        relocated = self.c.root / "elsewhere"
        self.temp.rename(relocated)
        _winapi.CreateJunction(str(relocated), str(self.temp))
        self.addCleanup(os.rmdir, self.temp)
        with self.assertRaises(OSError):
            wd.remove_verified(self.c, item)
        self.assertTrue((relocated / target.name).exists())

    def test_locked_file_cannot_be_removed(self):
        target = self.file(self.temp / "busy.tmp")
        g = self.snapshot()
        with target.open("rb"):
            result = cleanup.execute([g])
        self.assertEqual(result["results"][0]["failed_count"], 1)
        self.assertTrue(target.exists())

    def test_out_of_volume_path_is_refused(self):
        target = self.file(self.temp / "different-volume.tmp")
        with self.assertRaises(OSError):
            wd.remove_verified(self.d, self.snapshot().items[0])
        self.assertTrue(target.exists())
