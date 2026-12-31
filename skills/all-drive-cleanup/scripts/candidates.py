"""Closed set of cleanup rules and short-lived, per-group snapshots."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

from win_drives import PROTECTED, UNSAFE, Drive

DAY = 86400
VALID_SECONDS = 1800
MAX_ENTRIES = 100000
MIN_DAYS = {
    "user-temp": 7,
    "drive-temp": 30,
    "npm-logs": 7,
    "pip-http": 14,
    "browser-cache": 14,
    "crash-dumps": 30,
}
TEMP = r"[^\\/:]+\.(?:tmp|temp)"
NPM = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}_[0-9]{2}_[0-9]{2}_[0-9]{3}Z-debug-[0-9]+\.log"
DUMP = r"[^\\/:]+\.exe\.[0-9]+\.dmp"
PIP = r"[a-f0-9]{56}(?:\.body)?"
BROWSER = r"(?:[a-f0-9]{16}_[0-2s]|f_[a-f0-9]{6})"
PROFILE = r"Default|Profile [0-9]+"
CODE = re.compile(r"adc1\.([A-Z])\.([a-z-]+)\.([0-9]{1,4})\.([0-9]{10})\.([0-9a-f]{32})")


@dataclass(frozen=True)
class Item:
    path: Path
    size: int
    mtime_ns: int
    created_ns: int
    inode: int


@dataclass
class Group:
    drive: Drive
    category: str
    days: int
    issued: int
    items: list = field(default_factory=list)
    checked: int = 0
    skipped: int = 0
    restricted: int = 0
    incomplete: bool = False

    @property
    def size(self):
        return sum(i.size for i in self.items)

    def code(self):
        if not self.items or not self.drive.writable or self.incomplete:
            return None
        header = f"adc1.{self.drive.name[0]}.{self.category}.{self.days}.{self.issued}"
        digest = hashlib.sha256()
        digest.update(f"{header}|{self.drive.serial}|".encode("ascii"))
        for item in self.items:
            record = [str(item.path), item.size, item.mtime_ns, item.created_ns, item.inode]
            digest.update(json.dumps(record, ensure_ascii=True).encode("ascii"))
            digest.update(b"\n")
        return f"{header}.{digest.hexdigest()[:32]}"


def locations(drive, local, category):
    """Yield (base, allowed directory patterns by depth, allowed filename pattern)."""
    if category == "drive-temp":
        for name in ("Temp", "Tmp"):
            yield drive.root / name, (), TEMP
        return
    if local is None or drive.root not in local.parents:
        return
    if category == "user-temp":
        yield local / "Temp", (), TEMP
    elif category == "npm-logs":
        yield local / "npm-cache" / "_logs", (), NPM
    elif category == "crash-dumps":
        yield local / "CrashDumps", (), DUMP
    elif category == "pip-http":
        for name in ("http-v2", "http"):
            yield local / "pip" / "Cache" / name, (r"[a-f0-9]",) * 5, PIP
    elif category == "browser-cache":
        for vendor, product in (("Google", "Chrome"), ("Microsoft", "Edge")):
            base = local / vendor / product / "User Data"
            yield base, (PROFILE, "Cache", "Cache_Data"), BROWSER


def unsafe(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & UNSAFE)


def safe_directory(path, drive):
    """Check every component before touching its descendants."""
    if drive.root not in path.parents or ".." in path.parts:
        return False
    current = drive.root
    for part in path.relative_to(current).parts:
        current = current / part
        st = os.lstat(current)
        if not stat.S_ISDIR(st.st_mode) or unsafe(st) or st.st_dev & 0xFFFFFFFF != drive.serial:
            return False
    return True


def eligible(path, drive, cutoff):
    # DirEntry.stat may omit file IDs and link counts on Windows.
    st = os.lstat(path)
    if (
        not stat.S_ISREG(st.st_mode)
        or unsafe(st)
        or getattr(st, "st_file_attributes", 0) & PROTECTED
        or st.st_dev & 0xFFFFFFFF != drive.serial
        or st.st_nlink != 1
        or not st.st_ino
        or st.st_size <= 0
        or st.st_mtime_ns > cutoff
    ):
        return None
    # Windows 3.8-3.11 expose creation time as st_ctime_ns.
    created = getattr(st, "st_birthtime_ns", st.st_ctime_ns)
    return Item(path, st.st_size, st.st_mtime_ns, created, st.st_ino)


def _walk(group, base, subdirs, pattern, cutoff, prefix=""):
    if group.incomplete:
        return
    try:
        # The known base is verified component by component. Descendants are
        # checked against their parent's non-following DirEntry before descent.
        if not prefix and not safe_directory(base, group.drive):
            group.skipped += 1
            return
        with os.scandir(base) as entries:
            for entry in entries:
                group.checked += 1
                if group.checked > MAX_ENTRIES:
                    group.incomplete = True
                    return
                regex = subdirs[0] if subdirs else pattern
                if not re.fullmatch(regex, entry.name, re.IGNORECASE | re.ASCII):
                    continue
                path = Path(entry.path)
                try:
                    if subdirs:
                        st = entry.stat(follow_symlinks=False)
                        if not stat.S_ISDIR(st.st_mode) or unsafe(st):
                            group.skipped += 1
                            continue
                        _walk(group, path, subdirs[1:], pattern, cutoff, prefix + entry.name)
                        if group.incomplete:
                            return
                        continue
                    if group.category == "pip-http" and not entry.name.lower().startswith(
                        prefix.lower()
                    ):
                        continue
                    item = eligible(path, group.drive, cutoff)
                    if item:
                        group.items.append(item)
                    else:
                        group.skipped += 1
                except OSError:
                    group.restricted += 1
    except FileNotFoundError:
        # Most machines don't have every supported program installed.
        return
    except OSError:
        group.restricted += 1


def snapshot(drive, local, category, days, issued=None):
    if category not in MIN_DAYS or not 7 <= days <= 3650:
        raise ValueError("Invalid category or age.")
    if drive.reason:
        raise ValueError(f"{drive.name} is unavailable.")
    issued = int(time.time()) if issued is None else issued
    group = Group(drive, category, max(days, MIN_DAYS[category]), issued)
    cutoff = (issued - group.days * DAY) * 1_000_000_000
    for base, subdirs, pattern in locations(drive, local, category):
        _walk(group, base, subdirs, pattern, cutoff)
    group.items.sort(key=lambda i: str(i.path))
    return group


def parse_code(value):
    match = CODE.fullmatch(value)
    if not match:
        raise ValueError("Invalid approval code. Scan again.")
    letter, category, days, issued, _ = match.groups()
    if category not in MIN_DAYS or not MIN_DAYS[category] <= int(days) <= 3650:
        raise ValueError("Invalid category or age. Scan again.")
    if not 0 <= int(time.time()) - int(issued) < VALID_SECONDS:
        raise ValueError("Approval code expired or clock changed. Scan again.")
    return letter + ":", category, int(days), int(issued)


def recheck(values, volumes, local):
    """Preflight the entire request before allowing even the first deletion."""
    results, seen = [], set()
    for value in values:
        name, category, days, issued = parse_code(value)
        if (name, category) in seen:
            raise ValueError("Duplicate drive/category approval.")
        seen.add((name, category))
        drive = next((d for d in volumes if d.name == name), None)
        if drive is None or not drive.writable:
            raise ValueError(f"{name} is unavailable or read-only.")
        group = snapshot(drive, local, category, days, issued)
        if not hmac.compare_digest(value, group.code() or ""):
            raise ValueError(f"{name} {category} changed. Scan and review again.")
        results.append(group)
    for value in values:
        parse_code(value)
    return results
