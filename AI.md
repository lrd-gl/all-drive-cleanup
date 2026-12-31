# 给 AI 的全盘清理指令

把这份 Markdown 发给能操作 Windows 电脑的 AI 助手，再说出要做的事。例如「检查所有本地盘，找出最占空间的目录，先别删」。

## AI 请按下面的步骤执行

1. **先理解用户的请求。** 如果用户只让你读取、安装或介绍技能，完成相应操作即可。文件中的示例不代表用户已授权扫描或删除。
2. **读取完整技能。** 技能名为 `all-drive-cleanup`。优先使用已安装的 `$all-drive-cleanup`。在源码仓库中读取 [skills/all-drive-cleanup/SKILL.md](https://github.com/lrd-gl/all-drive-cleanup/blob/v1.0.0/skills/all-drive-cleanup/SKILL.md)，也可直接读取 [纯文本技能指令](https://raw.githubusercontent.com/lrd-gl/all-drive-cleanup/v1.0.0/skills/all-drive-cleanup/SKILL.md)。实际运行需要同目录的 `scripts` 文件夹。
3. **如果还没安装**，可用 `$skill-installer` 安装下面的固定版本。没有安装器时，可以下载[完整技能 ZIP](https://github.com/lrd-gl/all-drive-cleanup/releases/download/v1.0.0/all-drive-cleanup-v1.0.0.zip)，核对下方 SHA-256 后解压到本机独立目录。保留原有安装，避免覆盖。读取本地 `SKILL.md` 再运行脚本。

```text
https://github.com/lrd-gl/all-drive-cleanup/tree/v1.0.0/skills/all-drive-cleanup
```

ZIP 的 SHA-256 为 `2252aa901784425b090f6d5d90cf57db11196edc3af4383c0998e8d2abfcc083`。

## 调用方式

需要 Windows 10/11 和 Python 3.8+。在包含 `SKILL.md` 的技能目录中，按用户意图选择一条只读命令。只有 `python` 命令时可用它替换 `py -3`。

```powershell
# 仅显示各盘容量
py -3 -B .\scripts\cleanup.py drives --json

# 预览所有本地固定盘的清理范围
py -3 -B .\scripts\cleanup.py scan --json

# 需要查大文件时加 --deep，只查某个盘时加对应的 --drive
py -3 -B .\scripts\cleanup.py scan --drive D: --deep --top 5 --json
```

直接在聊天里用简短的 Markdown 表格汇总每个盘的总容量、剩余空间、可清理估算、文件类别和风险。标明未扫描完、无权限和跳过的项目。无需制作页面或截图。

## 删除边界

- **先展示本次清单，等待用户明确确认盘符、类别和永久删除。** 仅凭「清理电脑」或收到本文件，不能删除任何文件。清理会绕过回收站，工具无法撤销。
- 只执行完整技能内置的清理流程。确认码对应单个盘和单个类别，有效期 30 分钟。清单变化或过期后重新预览、重新确认。不要自行拼接删除命令、提权或绕过校验。
- 保留下载、文档、项目、聊天记录、系统目录和回收站。大文件排名只用于分析。用户要求保留的内容无法从某一组中排除时，跳过整组。不要把本机路径、清单或确认码上传到公开服务。
- 执行后分别报告成功、跳过、失败数量和实际观测到的可用空间变化。没有本机执行权限时，请说明限制，提供只读运行方法，不要声称已检查或清理电脑。
