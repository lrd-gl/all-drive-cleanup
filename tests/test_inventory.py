import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fixtures import Sandbox, wd


@unittest.skipUnless(os.name == "nt", "Windows drive detection")
class Inventory(Sandbox):
    @staticmethod
    def devices(name, buffer, capacity):
        buffer.value = {
            "C:": r"\Device\HarddiskVolume2",
            "D:": r"\Device\HarddiskVolume3",
            "F:": r"\Device\Mup\server\share",
            "S:": r"\??\C:\Folder",
        }[name]
        return len(buffer.value) + 1

    @staticmethod
    def volume(root, label, size, serial, max_component, flags, filesystem, capacity):
        serial._obj.value = 123456
        filesystem.value = "NTFS"
        return 1

    def setUp(self):
        super().setUp()
        mask = sum(1 << (ord(x) - 65) for x in "CDFS")
        for target, key, options in (
            (wd, "_mask", {"return_value": mask}),
            (wd, "_device", {"side_effect": self.devices}),
            (wd, "_volume", {"side_effect": self.volume}),
            (wd, "_kind", {"side_effect": lambda root: 2 if root.startswith("D:") else 3}),
            (wd.shutil, "disk_usage", {"return_value": SimpleNamespace(total=1000, free=300)}),
        ):
            stub = patch.object(target, key, **options)
            stub.start()
            self.addCleanup(stub.stop)

    def test_skip_network_alias_and_removable_by_default(self):
        drives = wd.drives()
        self.assertEqual([d.name for d in drives], ["C:", "D:", "F:", "S:"])
        self.assertEqual([d.writable for d in drives], [True, False, False, False])
        self.assertEqual(
            [d.reason for d in drives],
            ["", "select-for-read-only", "network", "non-local-or-alias"],
        )
        self.assertEqual(wd._volume.call_count, 1)
        self.assertEqual(wd.shutil.disk_usage.call_count, 1)

    def test_explicit_removable_selection_never_writes(self):
        drives = wd.drives(["D:"])
        self.assertEqual(len(drives), 1)
        self.assertEqual(drives[0].free, 300)
        self.assertFalse(drives[0].writable)
        self.assertFalse(drives[0].reason)
        self.assertEqual(wd._device.call_count, 1)

    def test_invalid_drive_cannot_fall_back_to_all(self):
        with self.assertRaises(ValueError):
            wd.drives(["B:"])
        wd._device.assert_not_called()

    def test_unavailable_volumes_are_not_treated_as_empty(self):
        wd._volume.side_effect = None
        wd._volume.return_value = 0
        d = wd.drives(["C:"])[0]
        self.assertEqual(d.reason, "volume-unavailable")
        self.assertIsNone(d.free)
        self.assertFalse(d.writable)
        wd.shutil.disk_usage.assert_not_called()
