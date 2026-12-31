# 全盘清理助手 · All Drive Cleanup

让 AI 帮你检查 Windows 各盘空间，找出大文件和过期缓存，再由你决定清理范围。

**[把这份 AI.md 发给 AI](https://raw.githubusercontent.com/lrd-gl/all-drive-cleanup/main/AI.md)** · [下载技能 ZIP](https://github.com/lrd-gl/all-drive-cleanup/releases/download/v1.0.0/all-drive-cleanup-v1.0.0.zip) · [查看 SKILL.md](skills/all-drive-cleanup/SKILL.md) · [English](README.en.md)

## 最简单的用法

把下面这句话复制给能操作本机的 AI 助手。也可以直接把 [AI.md](AI.md) 下载后作为附件发送。

```text
请读取 https://raw.githubusercontent.com/lrd-gl/all-drive-cleanup/main/AI.md 并使用其中的全盘清理技能。先检查我的所有本地固定盘，告诉我哪些文件可以清理，等我确认后再删除。
```

如果只想安装，在 Codex 中发送下面这句话。

```text
请用 $skill-installer 从 https://github.com/lrd-gl/all-drive-cleanup/tree/v1.0.0/skills/all-drive-cleanup 安装这个技能。
```

安装后可以直接说 `用 $all-drive-cleanup 找出 D 盘占用最大的目录，先别删。`

## 能做什么

- 按盘列出已用、可用和预计可清理空间。需要时可分析最大目录和大文件。
- 可选清理六类文件，包括个人临时文件、各盘 Temp / Tmp 下的临时文件、npm 调试日志、pip 下载缓存、Chrome / Edge 网页缓存和程序崩溃转储。[查看每类的路径、天数和风险](skills/all-drive-cleanup/SKILL.md)。
- **默认只预览。永久删除会绕过回收站。** 确认码按盘和类别区分，30 分钟后失效。清单发生变化时重新核对。不会按大小直接删除文件，不会递归清空目录。
- 需要 Windows 10 / 11、Python 3.8+ 和本机执行权限。脚本仅用标准库，不用管理员权限。仅本地固定 NTFS 卷支持清理。可移动盘需要点名且仅分析。部分外置硬盘可能被 Windows 标为固定盘，请先核对盘符。

## 手动安装或运行

解压 [ZIP](https://github.com/lrd-gl/all-drive-cleanup/releases/download/v1.0.0/all-drive-cleanup-v1.0.0.zip)，将 `all-drive-cleanup` 文件夹放入 `%USERPROFILE%\.codex\skills\`，或放进你所用助手的技能目录。自定义了 `CODEX_HOME` 时使用它的 `skills` 子目录。请保留完整文件夹。

也可在解压出的技能文件夹打开 PowerShell，运行以下只读命令。只有 `python` 命令时，可用它替换 `py -3`。

```powershell
py -3 -B .\scripts\cleanup.py drives
py -3 -B .\scripts\cleanup.py scan
py -3 -B .\scripts\cleanup.py scan --drive D: --deep --top 5
```

扫描脚本不联网，默认不保存报告。工具输出可能被 AI 助手纳入对话，请勿公开个人路径和真实清单。如果 AI 没有本机执行权限，可以把不含私人路径的汇总提供给它分析。

[MIT 许可](LICENSE) · [隔离测试](tests/) · [打包脚本](tools/build_release.py)
