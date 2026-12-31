"""Build a small, deterministic, allowlisted skill archive using the standard library."""
import hashlib
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "all-drive-cleanup"
SKILL = ROOT / "skills" / NAME
FILES = (
    "LICENSE",
    "SKILL.md",
    "agents/openai.yaml",
    "scripts/candidates.py",
    "scripts/cleanup.py",
    "scripts/report.css",
    "scripts/report.py",
    "scripts/usage.py",
    "scripts/win_drives.py",
)


def build(output):
    content = {}
    for relative in FILES:
        source = SKILL / relative
        if not source.is_file() or source.resolve() != source:
            raise ValueError(f"Missing or redirected runtime file: {relative}")
        content[f"{NAME}/{relative}"] = source.read_bytes().replace(b"\r\n", b"\n")

    if content[NAME + "/LICENSE"] != (ROOT / "LICENSE").read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError("Skill and repository licenses differ.")
    version_match = re.search(
        rb'^VERSION = "(\d+\.\d+\.\d+)"$', content[NAME + "/scripts/cleanup.py"], re.M
    )
    if not version_match:
        raise ValueError("Cannot determine release version.")
    version = version_match.group(1).decode("ascii")
    output.mkdir(exist_ok=True, parents=True)
    archive = output / f"{NAME}-v{version}.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for name, data in content.items():
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as zf:
        if zf.namelist() != list(content) or any(
            zf.read(name) != data for name, data in content.items()
        ):
            raise ValueError("Archive verification failed.")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = archive.with_suffix(".zip.sha256")
    checksum.write_bytes(f"{digest}  {archive.name}\n".encode("ascii"))
    return archive, digest


if __name__ == "__main__":
    result, sha256 = build(ROOT / "dist")
    print(f"{result.name}  {result.stat().st_size:,} bytes  {len(FILES)} files")
    print(f"SHA256  {sha256}")
