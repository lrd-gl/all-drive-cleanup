"""Windows drive discovery and guarded, handle-based file removal.

No shell, elevation, wildcards, recursive deletion or fallback to path deletion.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
from contextlib import contextmanager, ExitStack
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Win32 file attributes. Ignore cloud placeholders as well as reparse points.
DIRECTORY = 0x10
UNSAFE = 0x400 | 0x1000 | 0x40000 | 0x400000
PROTECTED = UNSAFE | 0x01 | 0x02 | 0x04 | 0x4000
READ_ATTRIBUTES = 0x80
DELETE = 0x10000
OPEN_EXISTING = 3
OPEN_REPARSE_POINT = 0x00200000
BACKUP_SEMANTICS = 0x02000000
FILE_DISPOSITION_INFO = 4
FILETIME_EPOCH = 116444736000000000
DRIVE_KINDS = {
    0: "unknown",
    1: "unmounted",
    2: "removable",
    3: "fixed",
    4: "network",
    5: "optical",
    6: "ramdisk",
}


class FileInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", w.DWORD),
        ("created", w.FILETIME),
        ("accessed", w.FILETIME),
        ("modified", w.FILETIME),
        ("serial", w.DWORD),
        ("size_hi", w.DWORD),
        ("size_lo", w.DWORD),
        ("links", w.DWORD),
        ("index_hi", w.DWORD),
        ("index_lo", w.DWORD),
    ]


if os.name == "nt":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell = ctypes.WinDLL("shell32", use_last_error=True)

    def bind(lib, name, ret, *args):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, ret
        return fn

    _mask = bind(kernel, "GetLogicalDrives", w.DWORD)
    _kind = bind(kernel, "GetDriveTypeW", w.UINT, w.LPCWSTR)
    _device = bind(kernel, "QueryDosDeviceW", w.DWORD, w.LPCWSTR, w.LPWSTR, w.DWORD)
    _volume = bind(
        kernel,
        "GetVolumeInformationW",
        w.BOOL,
        w.LPCWSTR,
        w.LPWSTR,
        w.DWORD,
        ctypes.POINTER(w.DWORD),
        ctypes.POINTER(w.DWORD),
        ctypes.POINTER(w.DWORD),
        w.LPWSTR,
        w.DWORD,
    )
    _folder = bind(
        shell,
        "SHGetFolderPathW",
        w.LONG,
        w.HWND,
        ctypes.c_int,
        w.HANDLE,
        w.DWORD,
        w.LPWSTR,
    )
    _open = bind(
        kernel,
        "CreateFileW",
        w.HANDLE,
        w.LPCWSTR,
        w.DWORD,
        w.DWORD,
        w.LPVOID,
        w.DWORD,
        w.DWORD,
        w.HANDLE,
    )
    _info = bind(kernel, "GetFileInformationByHandle", w.BOOL, w.HANDLE, ctypes.POINTER(FileInfo))
    _final = bind(
        kernel, "GetFinalPathNameByHandleW", w.DWORD, w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD
    )
    _set = bind(
        kernel, "SetFileInformationByHandle", w.BOOL, w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD
    )
    _close = bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    _errors = bind(kernel, "SetThreadErrorMode", w.BOOL, w.DWORD, ctypes.POINTER(w.DWORD))


@dataclass(frozen=True)
class Drive:
    name: str
    root: Path
    kind: str
    fs: str = ""
    serial: Optional[int] = None
    total: Optional[int] = None
    free: Optional[int] = None
    reason: str = ""

    @property
    def writable(self):
        return (
            not self.reason
            and self.kind == "fixed"
            and self.fs.upper() == "NTFS"
            and self.serial is not None
        )


def local_app_data():
    """Use the current user's known folder, never a caller-supplied cache root."""
    buffer = ctypes.create_unicode_buffer(260)
    if _folder(None, 0x1C, None, 0, buffer) != 0:
        return None
    path = Path(buffer.value)
    if not path.is_absolute() or not re.fullmatch(r"[a-zA-Z]:", path.drive):
        return None
    if ".." in path.parts or len(path.parts) < 3:
        return None
    return path


def _drive(name, selected):
    root = Path(name + "\\")
    device = ctypes.create_unicode_buffer(4096)
    # Reject SUBST aliases and remote redirectors before querying disk space.
    if not _device(name, device, len(device)):
        return Drive(name, root, "unknown", reason="device-unavailable")
    if not re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", device.value, re.I):
        if device.value.lower().startswith(("\\device\\mup", "\\device\\lanmanredirector")):
            return Drive(name, root, "network", reason="network")
        return Drive(name, root, "other", reason="non-local-or-alias")
    kind = DRIVE_KINDS.get(_kind(str(root)), "unknown")
    if kind not in ("fixed", "removable"):
        return Drive(name, root, kind, reason=kind)
    if kind == "removable" and name not in selected:
        return Drive(name, root, kind, reason="select-for-read-only")
    fs = ctypes.create_unicode_buffer(260)
    serial = w.DWORD()
    if not _volume(str(root), None, 0, ctypes.byref(serial), None, None, fs, len(fs)):
        return Drive(name, root, kind, reason="volume-unavailable")
    try:
        usage = shutil.disk_usage(root)
    except OSError:
        return Drive(name, root, kind, reason="space-unavailable")
    return Drive(name, root, kind, fs.value, serial.value, usage.total, usage.free)


def drives(selected=()):
    if os.name != "nt":
        raise ValueError("Windows 10/11 required. No files changed.")
    # Suppress the OS 'insert disk' dialog for empty readers.
    previous = w.DWORD()
    if not _errors(1, ctypes.byref(previous)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        mask = _mask()
        if not mask:
            raise ctypes.WinError(ctypes.get_last_error())
        names = [chr(65 + n) + ":" for n in range(26) if mask & (1 << n)]
        missing = sorted(set(selected) - set(names))
        if missing:
            raise ValueError("Drive not present: " + ", ".join(missing))
        return [_drive(name, selected) for name in names if not selected or name in selected]
    finally:
        _errors(previous.value, None)


def _ns(value):
    return (((value.dwHighDateTime << 32) | value.dwLowDateTime) - FILETIME_EPOCH) * 100


@contextmanager
def _checked_handle(path, directory):
    # Each ancestor stays open without FILE_SHARE_DELETE until the file is gone.
    # The leaf is exclusive, so an in-use cache is skipped.
    expected = "\\\\?\\" + str(path)
    access = READ_ATTRIBUTES if directory else READ_ATTRIBUTES | DELETE
    flags = OPEN_REPARSE_POINT | (BACKUP_SEMANTICS if directory else 0)
    handle = _open(expected, access, 3 if directory else 0, None, OPEN_EXISTING, flags, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = FileInfo()
        if not _info(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if bool(info.attributes & DIRECTORY) != directory or info.attributes & UNSAFE:
            raise OSError("unsafe-file-type")
        final = ctypes.create_unicode_buffer(32768)
        length = _final(handle, final, len(final), 0)
        # Known folder spelling may differ in case (e.g. D:\temp). Aliases
        # and alternate destinations remain forbidden. The volume and leaf
        # file ID are checked independently on the same open handles.
        if not 0 < length < len(final) or os.path.normcase(final.value) != os.path.normcase(
            expected
        ):
            raise OSError("redirected-path")
        yield handle, info
    finally:
        _close(handle)


def remove_verified(drive, item):
    """Delete only the exact NTFS file opened and verified, never a second lookup."""
    if os.name != "nt" or not drive.writable:
        raise OSError("read-only-drive")
    path = item.path
    if (
        not path.is_absolute()
        or ".." in path.parts
        or drive.root not in path.parents
        or path.parent == drive.root
    ):
        raise OSError("outside-drive")
    with ExitStack() as stack:
        for parent in reversed(path.parents):
            _, info = stack.enter_context(_checked_handle(parent, True))
            if info.serial != drive.serial:
                raise OSError("different-volume")
        handle, info = stack.enter_context(_checked_handle(path, False))
        if (
            info.attributes & PROTECTED
            or info.links != 1
            or info.serial != drive.serial
            or (info.index_hi << 32 | info.index_lo) != item.inode
            or (info.size_hi << 32 | info.size_lo) != item.size
            or _ns(info.modified) != item.mtime_ns
            or _ns(info.created) != item.created_ns
        ):
            raise OSError("changed-file")
        delete = w.BOOLEAN(1)
        if not _set(handle, FILE_DISPOSITION_INFO, ctypes.byref(delete), ctypes.sizeof(delete)):
            raise ctypes.WinError(ctypes.get_last_error())
