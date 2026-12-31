"""Bounded, read-only directory and large-file analysis. No cleanup rules here."""
from __future__ import annotations

import heapq
import os
import stat
import time
from collections import Counter, deque
from pathlib import Path

from candidates import safe_directory, unsafe

EXCLUDED_ROOTS = {
    "$recycle.bin",
    "$windows.~bt",
    "$windows.~ws",
    "system volume information",
    "windows",
    "recovery",
    "recycler",
    "config.msi",
    "found.000",
    "boot",
    "hiberfil.sys",
    "pagefile.sys",
    "swapfile.sys",
    "dumpstack.log.tmp",
}


def analyze(drive, *, max_entries=200000, seconds=20, large_mib=256, top=10):
    """Measure logical bytes without reading contents or following mount points."""
    if drive.reason:
        raise ValueError("Drive unavailable for analysis.")
    start = time.monotonic()
    pending = deque([(drive.root, None)])
    roots, direct, big = Counter(), Counter(), []
    visited = files = skipped = errors = size = 0
    stopped = None
    while pending and not stopped:
        if time.monotonic() - start >= seconds:
            stopped = "time"
            break
        directory, bucket = pending.popleft()
        try:
            if directory != drive.root and not safe_directory(directory, drive):
                skipped += 1
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    if visited >= max_entries:
                        stopped = "entries"
                        break
                    if visited % 128 == 0 and time.monotonic() - start >= seconds:
                        stopped = "time"
                        break
                    visited += 1
                    if directory == drive.root and entry.name.casefold() in EXCLUDED_ROOTS:
                        skipped += 1
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        errors += 1
                        continue
                    if unsafe(st) or getattr(st, "st_file_attributes", 0) & 0x04:
                        skipped += 1
                    elif stat.S_ISDIR(st.st_mode):
                        pending.append((Path(entry.path), bucket or entry.path))
                    elif stat.S_ISREG(st.st_mode):
                        files += 1
                        size += st.st_size
                        roots[bucket or str(drive.root)] += st.st_size
                        direct[str(directory)] += st.st_size
                        if st.st_size >= large_mib * 1024 * 1024:
                            heapq.heappush(big, (st.st_size, entry.path))
                            if len(big) > top:
                                heapq.heappop(big)
                    else:
                        skipped += 1
        except OSError:
            errors += 1

    def ranked(counter):
        return [{"path": p, "bytes": n} for p, n in counter.most_common(top) if n]

    return {
        "entries": visited,
        "files": files,
        "logical_bytes": size,
        "stopped_by": stopped,
        "excluded": skipped,
        "errors": errors,
        "root_buckets": ranked(roots),
        "direct_folders": ranked(direct),
        "large_files": [{"path": p, "bytes": n} for n, p in sorted(big, reverse=True)],
        "large_mib": large_mib,
    }
