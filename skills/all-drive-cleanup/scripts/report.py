"""Console and offline HTML output. Treat every file name as untrusted text."""
from __future__ import annotations

from html import escape
import os
from pathlib import Path
import unicodedata


NAMES = {
    "user-temp": ("个人临时文件", "User temp files"),
    "drive-temp": ("盘符下的 Temp / Tmp 文件", "Drive temp files"),
    "npm-logs": ("npm 调试日志", "npm debug logs"),
    "pip-http": ("pip 下载缓存", "pip HTTP cache"),
    "browser-cache": ("Chrome / Edge 网页缓存", "Chrome / Edge web cache"),
    "crash-dumps": ("程序崩溃转储", "App crash dumps"),
}
NOTES = {
    "drive-temp": ("可能为多人共用，请逐项核对", "May be shared. Check ownership."),
    "user-temp": ("请先检查有无待恢复的工作", "Check for recovery files."),
    "browser-cache": ("请先关闭相关浏览器并重新预览", "Close the browsers and rescan before cleanup."),
    "pip-http": ("下次安装可能要重新下载", "Packages may need downloading again."),
    "crash-dumps": ("排查崩溃时请保留", "Keep while diagnosing crashes."),
    "npm-logs": ("排查安装错误时请保留", "Keep while diagnosing install errors."),
}
REASONS = {
    "select-for-read-only": ("可移动盘，指定盘符后只读分析", "Removable, select explicitly to inspect"),
    "non-local-or-alias": ("别名或非本地卷", "Alias or non-local volume"),
    "volume-unavailable": ("卷不可用", "Volume unavailable"),
    "space-unavailable": ("无法读取容量", "Cannot read capacity"),
    "device-unavailable": ("设备不可用", "Device unavailable"),
    "network": ("网络盘", "Network drive"),
    "entries": ("达到条目上限", "Entry budget reached"),
    "time": ("达到时间上限", "Time budget reached"),
}
RANKINGS = {
    "root_buckets": ("一级目录与根目录散文件", "Top-level folders and loose root files"),
    "direct_folders": ("文件所在目录（不含子目录）", "Files by folder, excluding subfolders"),
    "large_files": ("大文件", "Large files"),
}


def human(n):
    if n is None:
        return "—"
    if n < 0:
        return "-" + human(-n)
    if n < 1024:
        return f"{n} B"
    for suffix in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        n /= 1024
        if n < 1024 or suffix == "PiB":
            return f"{n:.2f} {suffix}"


def plain(value):
    return "".join(
        f"\\u{ord(c):04x}" if unicodedata.category(c) in ("Cc", "Cf", "Cs") else c
        for c in str(value)
    )


def localize(lang):
    return lambda zh, en: zh if lang == "zh" else en


def reason(value, t):
    return t(*REASONS[value]) if value in REASONS else plain(value)


def label(group, t):
    return t(*NAMES[group["category"]])


def summary(analysis, t):
    limit = analysis["stopped_by"]
    state = reason(limit, t) if limit else t("已遍历可访问范围", "Accessible scope traversed")
    return " · ".join(
        [
            state,
            str(analysis["entries"]) + t(" 项", " entries"),
            str(analysis["excluded"]) + t(" 项已排除", " excluded"),
            str(analysis["errors"]) + t(" 项读取失败", " read errors"),
        ]
    )


def text(data, lang):
    t = localize(lang)
    lines = [
        "All Drive Cleanup  "
        + data["version"]
        + "  |  "
        + (
            t("只读预览", "Read-only preview")
            if data["read_only"]
            else t("永久清理结果", "Permanent cleanup results")
        )
    ]
    for d in data.get("drives", ()):
        if d["reason"]:
            lines.append(f'{d["drive"]}  ' + t("已跳过", "Skipped") + " · " + reason(d["reason"], t))
            continue
        rate = (d["free_bytes"] / max(1, d["total_bytes"])) * 100
        lines.append(
            f'{d["drive"]}  {d["filesystem"]}  '
            + t("可用 ", "Free ")
            + human(d["free_bytes"])
            + " / "
            + human(d["total_bytes"])
            + f"  ({rate:.1f}%)"
            + t("  已用 ", "  Used ")
            + human(d["used_bytes"])
            + ("" if d["cleanup_supported"] else t("  仅分析", "  Analysis only"))
            + (
                t("  预计可清理 ", "  Eligible ") + human(d["eligible_bytes"])
                if "eligible_bytes" in d
                else ""
            )
        )
    if data.get("local_app_data_available") is False:
        lines.append(
            t("无法定位当前用户的本地应用目录，已跳过个人缓存。", "Local app data unavailable. User caches skipped.")
        )
    if "groups" in data:
        lines.append("")
        lines.append(
            t("按盘和类别核对，大小为逻辑字节。", "Review each drive and category. Sizes are logical bytes.")
        )
        for g in data["groups"]:
            if not (g["count"] or g["restricted"] or g["incomplete"]):
                continue
            lines.append(
                f'{g["drive"]}  {label(g, t)} ({g["category"]})  '
                + f'{g["days"]}'
                + t(" 天以上  ", "+ days  ")
                + f'{g["count"]}'
                + t(" 个文件  ", " files  ")
                + human(g["bytes"])
            )
            if g["incomplete"]:
                lines.append(t("    未扫完，本组禁止清理", "    Incomplete, removal disabled"))
            if g["restricted"]:
                lines.append(t("    无法访问 ", "    Access failures ") + str(g["restricted"]))
            if g["code"]:
                lines.append("    " + t(*NOTES[g["category"]]))
                lines.append("    " + g["code"])
            for f in g.get("files", ()):
                lines.append(f'    {human(f["bytes"]):>12}  {plain(f["path"])}')
        if "eligible_bytes" in data:
            lines.append(t("预计可清理合计 ", "Eligible for review ") + human(data["eligible_bytes"]))
        if any(g["code"] for g in data["groups"]):
            lines.append(
                t(
                    "确认码 30 分钟有效。先用 review 核对，清理会永久删除文件，绕过回收站。",
                    "Codes expire in 30 minutes. Use review first. Cleanup permanently bypasses the Recycle Bin.",
                )
            )
    for d in data.get("drives", ()):
        if "analysis" not in d:
            continue
        a = d["analysis"]
        lines.extend(["", d["drive"] + "  " + t("只读分析", "Analysis only") + " · " + summary(a, t)])
        for key, title in RANKINGS.items():
            if a[key]:
                lines.append("  " + t(*title))
                for r in a[key]:
                    lines.append(f'    {human(r["bytes"]):>12}  {plain(r["path"])}')
        lines.append(
            t(
                "各榜单有重叠，不能相加。排名不会授权删除。",
                "Rankings overlap. No ranked path is approved for removal by its rank.",
            )
        )
    for r in data.get("results", ()):
        lines.append(
            f'{r["drive"]}  {label(r, t)}  '
            + t("已删除 ", "Deleted ")
            + str(r["deleted_count"])
            + " / "
            + human(r["deleted_logical_bytes"])
            + t("  失败或跳过 ", "  Failed or skipped ")
            + str(r["failed_count"])
        )
        for code, count in r["failures"].items():
            lines.append(f"    {code}  {count}")
    for m in data.get("measurements", ()):
        lines.append(
            f'{m["drive"]}  '
            + t("可用空间 ", "Free space ")
            + human(m["free_before"])
            + " → "
            + human(m["free_after"])
            + t("  观测变化 ", "  Observed delta ")
            + human(m["observed_free_delta"])
        )
    if data.get("html"):
        lines.append(t("本地报告 ", "Local report ") + plain(data["html"]))
    return "\n".join(lines)


def safe(value):
    return escape(plain(value), quote=True)


def _rankings(analysis, t):
    output = ['<p class="hint">' + summary(analysis, t) + "</p>"]
    for key, title in RANKINGS.items():
        rows = analysis[key]
        if not rows:
            continue
        output.append(f"<details open><summary>{t(*title)}</summary><ol>")
        for r in rows:
            output.append(
                "<li><bdi>"
                + safe(r["path"])
                + "</bdi><strong>"
                + human(r["bytes"])
                + "</strong></li>"
            )
        output.append("</ol></details>")
    return "".join(output)


def html(data, lang):
    """No scripts, external resources, approval codes or detailed cleanup list."""
    t = localize(lang)
    title = t("磁盘空间报告", "Disk space report")
    drives = [d for d in data["drives"] if not d["reason"]]
    groups = [g for g in data["groups"] if g["count"] or g["incomplete"] or g["restricted"]]
    style = Path(__file__).with_name("report.css").read_text(encoding="utf-8")
    output = [
        '<!doctype html><html lang="' + ("zh-CN" if lang == "zh" else "en") + '">',
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">""",
        f"<title>{title}</title><style>{style}</style><body><main>",
        '<header><div><div class="kicker">ALL DRIVE CLEANUP <span>/</span> '
        + safe(data["version"])
        + "</div>",
        f'<h1>{title}</h1></div><div class="badge">'
        + t("只读预览", "Read-only preview")
        + "</div></header>",
        '<section class="hero"><div><span>' + t("预计可清理空间", "Eligible for review") + "</span>",
        "<strong>"
        + human(data["eligible_bytes"])
        + "</strong></div><p>"
        + t(
            "未删除任何文件。大小按逻辑字节估算，实际释放量可能不同。",
            "No files deleted. Logical sizes may differ from space actually freed.",
        )
        + "</p></section>",
        "<h2>" + t("各盘使用情况", "Drive usage") + '</h2><div class="grid">',
    ]
    for d in drives:
        rate = 100 * (1 - d["free_bytes"] / max(1, d["total_bytes"]))
        note = "" if d["cleanup_supported"] else t(" · 仅分析", " · Analysis only")
        output.append(
            '<article><div class="row"><b>'
            + safe(d["drive"])
            + "</b><span>"
            + safe(d["filesystem"])
            + note
            + "</span></div>"
            + '<div class="meter"><i class="'
            + ("warn" if rate >= 90 else "ok")
            + f'" style="width:{max(0, min(100, rate)):.2f}%"></i></div>'
            + '<div class="row"><strong>'
            + human(d["free_bytes"])
            + t(" 可用", " free")
            + "</strong><small>"
            + f"{rate:.1f}%"
            + t(" 已用", " used")
            + "</small></div>"
            + "<small>"
            + t("已用 ", "Used ")
            + human(d["used_bytes"])
            + " / "
            + human(d["total_bytes"])
            + "</small>"
            + '<div class="eligible">'
            + t("预计可清理 ", "Eligible ")
            + human(d["eligible_bytes"])
            + "</div></article>"
        )
    output.append("</div>")
    for d in data["drives"]:
        if d["reason"]:
            output.append(
                '<p class="hint">'
                + safe(d["drive"])
                + " · "
                + safe(reason(d["reason"], t))
                + "</p>"
            )
    if not data["local_app_data_available"]:
        output.append(
            '<p class="hint">' + t("未找到当前用户的本地应用目录。", "Local app data unavailable.") + "</p>"
        )
    output.append("<h2>" + t("候选文件", "Candidate files") + "</h2>")
    if not groups:
        output.append('<p class="hint">' + t("没有符合条件的文件。", "No matching files.") + "</p>")
    else:
        output.append('<section class="panel">')
        for g in groups:
            state = t(*NOTES[g["category"]]) if g["code"] else t("仅查看", "View only")
            if g["incomplete"]:
                state = t("未扫完，禁止清理", "Incomplete, blocked")
            if g["restricted"]:
                state += t(" · 读取失败 ", " · Read errors ") + str(g["restricted"])
            output.append(
                '<div class="candidate"><div><b>'
                + safe(g["drive"])
                + " &nbsp; "
                + label(g, t)
                + "</b><small>"
                + str(g["days"])
                + t(" 天以上 · ", "+ days · ")
                + str(g["count"])
                + t(" 个文件 · ", " files · ")
                + state
                + "</small></div><strong>"
                + human(g["bytes"])
                + "</strong></div>"
            )
        output.append("</section>")
    if any("analysis" in d for d in drives):
        output.append("<h2>" + t("空间占用排行", "Storage rankings") + "</h2>")
        output.append(
            '<p class="hint">'
            + t(
                "仅供查看。榜单可能重叠，不能相加。文件名可能涉及隐私。",
                "For inspection only. Rankings overlap and may include private names.",
            )
            + "</p>"
        )
        for d in drives:
            if "analysis" in d:
                output.append(
                    '<section class="panel"><h3>'
                    + safe(d["drive"])
                    + "</h3>"
                    + _rankings(d["analysis"], t)
                    + "</section>"
                )
    output.append(
        "<footer>"
        + safe(data.get("started_local", ""))
        + "<br>"
        + t(
            "请在助手中核对范围。永久清理会绕过回收站。",
            "Review the scope in your assistant. Permanent cleanup bypasses the Recycle Bin.",
        )
        + "</footer></main></body></html>"
    )
    return "\n".join(output)


def write_html(data, lang, filename):
    path = Path(filename)
    reserved = os.path.isreserved(path) if hasattr(os.path, "isreserved") else path.is_reserved()
    if (
        path.suffix.lower() != ".html"
        or ":" in path.name
        or path.drive.startswith("\\\\")
        or reserved
    ):
        raise ValueError("Use a new local .html file.")
    document = html(data, lang)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(document)
