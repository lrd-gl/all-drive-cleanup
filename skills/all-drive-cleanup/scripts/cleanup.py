#!/usr/bin/env python3
"""All Drive Cleanup. Run with no arguments for a read-only scan."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from collections import Counter
from datetime import datetime, timezone

sys.dont_write_bytecode = True

import candidates
import report
import usage
import win_drives

VERSION = "1.0.0"


def letter(value):
    if not re.fullmatch(r"[A-Za-z]:?[\\/]?", value):
        raise argparse.ArgumentTypeError("Use a drive letter such as D:")
    return value[0].upper() + ":"


def number(low, high):
    def check(value):
        try:
            n = int(value)
        except ValueError:
            n = low - 1
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"Expected {low}..{high}")
        return n

    return check


def arguments(argv):
    parser = argparse.ArgumentParser(
        description="Preview Windows disk usage and old cache files. Default: scan.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    commands = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("drives", "show drive types, capacity and free space only"),
        ("scan", "read-only preview, optionally with storage analysis"),
        ("review", "recheck preview codes and list the exact files, read-only"),
        ("clean", "permanently remove only explicitly approved groups"),
    ):
        sub = commands.add_parser(name, help=help_text, allow_abbrev=False)
        sub.add_argument("--json", action="store_true", help="machine-readable output")
        sub.add_argument("--lang", choices=("zh", "en"), default="zh", help="text language")
        if name in ("drives", "scan"):
            sub.add_argument(
                "--drive",
                type=letter,
                action="append",
                default=[],
                help="one letter per option, repeat as needed",
            )
        if name == "scan":
            sub.add_argument(
                "--days",
                type=number(7, 3650),
                default=14,
                help="minimum age in days, category floors still apply",
            )
            sub.add_argument(
                "--category",
                action="append",
                choices=list(candidates.MIN_DAYS),
                help="restrict categories, repeat as needed",
            )
            sub.add_argument(
                "--details", action="store_true", help="include individual candidate paths"
            )
            sub.add_argument(
                "--deep", action="store_true", help="also measure directories and large files"
            )
            sub.add_argument(
                "--seconds", type=number(1, 600), default=20, help="deep time limit per drive"
            )
            sub.add_argument(
                "--max-entries",
                type=number(1, 2000000),
                default=200000,
                help="deep entry budget per drive",
            )
            sub.add_argument("--top", type=number(1, 100), default=10, help="rows per deep ranking")
            sub.add_argument(
                "--large-mib",
                type=number(1, 1048576),
                default=256,
                help="minimum file size for the deep large-file ranking",
            )
            sub.add_argument(
                "--html", metavar="REPORT.html", help="new local offline report, never overwrite"
            )
        if name == "review":
            sub.add_argument("codes", nargs="+", metavar="CODE")
        if name == "clean":
            sub.add_argument(
                "--approve",
                action="append",
                required=True,
                dest="codes",
                metavar="CODE",
                help="one reviewed code per option",
            )
            sub.add_argument(
                "--permanent",
                action="store_true",
                required=True,
                help="acknowledge deletion bypasses the Recycle Bin",
            )
    return parser.parse_args(argv or ["scan"])


def drive_record(drive):
    used = None if drive.total is None or drive.free is None else drive.total - drive.free
    return {
        "drive": drive.name,
        "kind": drive.kind,
        "filesystem": drive.fs,
        "total_bytes": drive.total,
        "free_bytes": drive.free,
        "used_bytes": used,
        "cleanup_supported": drive.writable,
        "reason": drive.reason or None,
    }


def group_record(group, details):
    result = {
        "drive": group.drive.name,
        "category": group.category,
        "days": group.days,
        "count": len(group.items),
        "bytes": group.size,
        "restricted": group.restricted,
        "skipped": group.skipped,
        "incomplete": group.incomplete,
        "code": group.code(),
    }
    if result["code"]:
        result["expires_utc"] = datetime.fromtimestamp(
            group.issued + candidates.VALID_SECONDS, timezone.utc
        ).isoformat()
    if details:
        result["files"] = [
            {
                "path": str(i.path),
                "bytes": i.size,
                "modified_utc": datetime.fromtimestamp(i.mtime_ns / 1e9, timezone.utc).isoformat(),
            }
            for i in group.items
        ]
    return result


def preview(args, volumes, local):
    groups = []
    records = []
    selected = list(dict.fromkeys(args.category or candidates.MIN_DAYS))
    for drive in volumes:
        record = drive_record(drive)
        records.append(record)
        if drive.reason:
            continue
        for category in selected:
            group = candidates.snapshot(drive, local, category, args.days)
            if group.items or group.restricted or group.incomplete or group.skipped:
                groups.append(group_record(group, args.details))
        record["eligible_bytes"] = sum(
            g["bytes"] for g in groups if g["drive"] == drive.name and g["code"]
        )
        if args.deep:
            record["analysis"] = usage.analyze(
                drive,
                seconds=args.seconds,
                max_entries=args.max_entries,
                large_mib=args.large_mib,
                top=args.top,
            )
    return {
        "drives": records,
        "groups": groups,
        "categories": selected,
        "requested_days": args.days,
        "local_app_data_available": local is not None,
        "eligible_bytes": sum(g["bytes"] for g in groups if g["code"]),
    }


def free_bytes(drive):
    try:
        return shutil.disk_usage(drive.root).free
    except OSError:
        return None


def execute(groups):
    """No recursive removal. Record failures without retries or elevation."""
    selected = {g.drive.name: g.drive for g in groups}
    before = {name: free_bytes(drive) for name, drive in selected.items()}
    results = []
    for group in groups:
        removed = size = 0
        failures = Counter()
        for item in group.items:
            if not 0 <= time.time() - group.issued < candidates.VALID_SECONDS:
                failures["expired"] += len(group.items) - removed - sum(failures.values())
                break
            try:
                win_drives.remove_verified(group.drive, item)
                removed += 1
                size += item.size
            except OSError as exc:
                code = getattr(exc, "winerror", None)
                failures[f"win32-{code}" if code else "safety-check"] += 1
        results.append(
            {
                "drive": group.drive.name,
                "category": group.category,
                "deleted_count": removed,
                "deleted_logical_bytes": size,
                "failed_count": sum(failures.values()),
                "failures": dict(failures),
            }
        )
    measurements = []
    for name, drive in selected.items():
        after = free_bytes(drive)
        delta = None if before[name] is None or after is None else after - before[name]
        measurements.append(
            {
                "drive": name,
                "free_before": before[name],
                "free_after": after,
                "observed_free_delta": delta,
            }
        )
    return {"results": results, "measurements": measurements}


def run(args):
    result = {
        "version": VERSION,
        "action": args.action,
        "read_only": args.action != "clean",
        "started_local": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    if args.action in ("drives", "scan"):
        volumes = win_drives.drives(args.drive)
        if args.action == "drives":
            result["drives"] = [drive_record(d) for d in volumes]
        else:
            result.update(preview(args, volumes, win_drives.local_app_data()))
    else:
        selected = [candidates.parse_code(code)[0] for code in args.codes]
        groups = candidates.recheck(
            args.codes, win_drives.drives(selected), win_drives.local_app_data()
        )
        if args.action == "review":
            result["groups"] = [group_record(g, True) for g in groups]
        elif args.action == "clean" and args.permanent:
            result.update(execute(groups))
        else:
            raise ValueError("Permanent removal must be explicitly acknowledged.")
    return result


def main(argv=None):
    args = arguments(sys.argv[1:] if argv is None else argv)
    try:
        data = run(args)
        if getattr(args, "html", None):
            report.write_html(data, args.lang, args.html)
            data["html"] = args.html
        if args.json:
            print(json.dumps(data, ensure_ascii=True, indent=2))
        else:
            print(report.text(data, args.lang))
        if any(r["failed_count"] for r in data.get("results", ())):
            return 3
        if args.action in ("drives", "scan") and not any(not d["reason"] for d in data["drives"]):
            return 2
        return 0
    except (OSError, ValueError) as exc:
        message = str(exc)
        if args.json:
            print(json.dumps({"action": args.action, "error": message}, ensure_ascii=True))
        else:
            print("Error: " + message, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(
            "Interrupted. If cleaning had started, scan again to verify remaining files.",
            file=sys.stderr,
        )
        return 130


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
