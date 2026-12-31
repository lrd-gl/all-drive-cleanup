# All Drive Cleanup

[中文说明](README.md) · [Instructions to give your AI](AI.md) · [Download v1.0.0](https://github.com/lrd-gl/all-drive-cleanup/releases/download/v1.0.0/all-drive-cleanup-v1.0.0.zip) · [Skill instructions](skills/all-drive-cleanup/SKILL.md) · [MIT license](LICENSE)

See which Windows drives are full, identify large folders, and review stale temporary files or caches. Use it as a local Agent Skill or run its Python script directly. Windows 10/11 and Python 3.8+ are required. It uses the standard library and needs no administrator privileges.

**Preview is the default.** Permanent removal bypasses the Recycle Bin and cannot be undone by this tool.

## Install

Ask Codex to install the pinned release.

```text
Use $skill-installer to install https://github.com/lrd-gl/all-drive-cleanup/tree/v1.0.0/skills/all-drive-cleanup
```

Alternatively extract the [runtime ZIP](https://github.com/lrd-gl/all-drive-cleanup/releases/download/v1.0.0/all-drive-cleanup-v1.0.0.zip) into `%USERPROFILE%\.codex\skills` or the skills directory of a compatible local agent. The result should be `all-drive-cleanup\SKILL.md` alongside `scripts` and `agents`. If you set `CODEX_HOME`, use its `skills` directory instead.

Then ask `Use $all-drive-cleanup to compare all fixed drives, list large files on the fullest one and show me a preview. Do not delete anything.`

## Use without an agent

From the extracted skill directory, or `skills\all-drive-cleanup` in a clone, run these PowerShell examples. Substitute `python` for `py -3` where appropriate.

```powershell
py -3 -B .\scripts\cleanup.py drives --lang en
py -3 -B .\scripts\cleanup.py scan --lang en
py -3 -B .\scripts\cleanup.py scan --drive D: --drive E: --deep --html .\report.html --lang en
py -3 -B .\scripts\cleanup.py scan --category user-temp --days 30 --details --lang en
```

Each eligible drive/category group has a 30-minute code. Replace `CODE` with the exact one you want to inspect.

```powershell
py -3 -B .\scripts\cleanup.py review "CODE" --lang en
```

Run the following command **only after approving permanent deletion of every listed file**. Omit a whole group if you need to keep even one file in it.

```powershell
py -3 -B .\scripts\cleanup.py clean --approve "CODE" --permanent --lang en
```

Only local fixed NTFS volumes with drive letters allow cleanup. Windows can report some external disks as fixed. Check the drive letters. Explicitly selected removable drives and other local filesystems are read-only. Network shares, aliases and unavailable volumes are skipped.

## Scope and limits

- The default cutoff is 14 days since last modification. See the [six supported categories and age floors](skills/all-drive-cleanup/SKILL.md). Review recovery files and shared folders carefully, close affected browsers before rescanning, and keep logs or dumps needed for diagnostics.
- No directory deletion, arbitrary input paths for cleanup, automatic Recycle Bin emptying or privilege escalation. Reparse points, offline placeholders, multiple hard links, protected files and busy files are excluded or skipped during removal.
- `--deep` estimates logical sizes. The top-level, direct-folder and large-file rankings can overlap. Large files are never selected by size alone. Per-drive defaults are `--seconds 20 --max-entries 200000 --large-mib 256 --top 10`. An incomplete cleanup group above 100,000 entries cannot issue a code.
- Repeat `--approve` for multiple groups. Codes detect metadata changes and are not authentication. All selected groups are checked again before removal. If one has changed, re-scan and review. A file can still change or become busy during removal. The command skips failed items without retrying. A partial cleanup cannot be rolled back.
- `--json` provides machine-readable results. Exit 0 means the command ran, 2 indicates rejected input, unavailable targets or a report error, 3 indicates incomplete removal, and 130 means interruption. Check the reported limitations and observed free-space delta.
- No telemetry, networking or upload by the script. `--html` creates a new local report. Deep rankings, details and review output may contain private paths. Your agent may include tool output in the conversation. Keep real reports and codes private.

## Verify a checkout

From the repository root run `py -3 -B -m unittest discover -s tests -v` for the isolated tests and `py -3 -B tools\build_release.py` to build the runtime ZIP. Tests use disposable fixtures and mock inventory rather than personal caches.

Windows APIs used for drive classification and file operations include [GetDriveTypeW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getdrivetypew), [GetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfileinformationbyhandle) and [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle).
