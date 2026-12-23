# Visio Diagram · v5.3.1

用 Codex 把文字需求、结构化 JSON 或参考图转为可编辑的 Microsoft Visio 图件。保留原生图形、文字、组合与连接线，交付 VSDX、源文件、指定的导出格式和质量报告。

**[下载 v5.3.1 技能包](https://github.com/iC0ol/visio-diagram/releases/download/v5.3.1/visio-diagram-v5.3.1.zip)** · [发布说明](https://github.com/iC0ol/visio-diagram/releases/tag/v5.3.1) · [智能体入口](skills/visio-diagram/SKILL.md) · [可运行示例](skills/visio-diagram/assets/examples/pipeline.json) · [规格说明](skills/visio-diagram/references/diagram-spec-v2.md) · [验收规则](skills/visio-diagram/references/publication-qa.md)

在新会话中可以这样使用。

> 用 $visio-diagram 把数据采集、异常检查、清洗、归档画成流程图。检查不通过时返回采集。交付可编辑的 VSDX、PDF 和源 JSON，检查回路线是否穿过文字。

## 安装为 Codex 技能

准备 Windows、桌面版 Microsoft Visio、Windows PowerShell 5.1 或 PowerShell 7，以及可安装依赖的 Python 3.10 或更高版本。论文 PDF 导出还需要 Microsoft Edge 与 Poppler 的 `pdftoppm`。

1. 下载上方的 `visio-diagram-v5.3.1.zip`，解压后在能看到 `visio-diagram` 文件夹的位置打开 PowerShell。如果使用 Git 克隆，直接在仓库根目录打开 PowerShell。
2. 运行下面的首次安装命令。升级时先将已有的 `visio-diagram` 目录移至 `skills` 以外的备份位置，保留自定义文件。目录中已有同名技能时命令会停止。

```powershell
$source = if (Test-Path -LiteralPath '.\skills\visio-diagram\SKILL.md') {
    (Resolve-Path '.\skills\visio-diagram').Path
} else {
    (Resolve-Path '.\visio-diagram' -ErrorAction Stop).Path
}
if (!(Test-Path -LiteralPath "$source\SKILL.md")) { throw '未找到 SKILL.md，请检查解压位置' }
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skills = Join-Path $codexHome 'skills'
$skill = Join-Path $skills 'visio-diagram'
if (Test-Path -LiteralPath $skill) { throw '已有同名技能，请先移出并备份' }
New-Item -ItemType Directory -Path $skills -Force -ErrorAction Stop | Out-Null
Copy-Item -LiteralPath $source -Destination $skill -Recurse -ErrorAction Stop
```

3. 在同一窗口安装 [Python 依赖](skills/visio-diagram/requirements.txt)，确认 `SKILL.md` 显示 `5.3.1`，再运行 Visio 健康检查。如果只想试用仓库代码，可跳过复制，在仓库根目录先执行 `$skill = (Resolve-Path '.\skills\visio-diagram').Path`。

```powershell
Select-String -Path "$skill\SKILL.md" -Pattern 'version:'
$env:PYTHON = (Get-Command python.exe -ErrorAction Stop).Source
& $env:PYTHON -m pip install -r "$skill\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw 'Python 依赖安装失败' }
$entry = Join-Path $skill 'scripts\visio.ps1'
powershell.exe -NoProfile -File $entry -HealthCheck
if ($LASTEXITCODE -ne 0) { throw '请检查桌面版 Visio 及其激活状态' }
```

4. 重新启动 Codex，在新会话中输入 `$visio-diagram`。若使用自定义 Python 环境，请让启动 Codex 的环境也能找到相同的解释器。

## 跑通第一张图

继续使用上面的 PowerShell 窗口，在可写目录中运行。示例在 180 × 45 mm 页面上绘制三个原生节点和两条连接线。每次创建独立工作目录，避免覆盖已有图件。

```powershell
$job = New-Item -ItemType Directory -Path (Join-Path $PWD ("demo-" + [guid]::NewGuid().ToString("N")))
$spec = Join-Path $job.FullName 'pipeline.json'
Copy-Item -LiteralPath "$skill\assets\examples\pipeline.json" -Destination $spec
powershell.exe -NoProfile -File $entry -SpecPath $spec -ValidateOnly -Summary
if ($LASTEXITCODE -ne 0) { throw '请先处理校验错误' }
powershell.exe -NoProfile -File $entry -SpecPath $spec -Summary
if ($LASTEXITCODE -ne 0) { throw '请检查错误输出与质量报告' }
Get-ChildItem -LiteralPath (Join-Path $job.FullName 'out')
```

在 `out` 下打开 `pipeline.vsdx`、`pipeline.png`、`pipeline.svg`、`pipeline.pdf` 和 `pipeline-quality.json`。生成论文 PDF 时，在校验和绘图命令中都加入 `-PublicationPdf`。需要时用 `VISIO_EDGE` 与 `VISIO_POPPLER` 指定可执行程序的绝对路径。此模式下 `*-publication.pdf` 是待复核的交付文件，原生 PDF 用于对照。

## 选用合适的绘图方式

| 任务 | 方式和边界 |
| --- | --- |
| 流程图、架构图、算法图 | 用 `native` 保留原生文字、图形、组合和连接线。 |
| 含图标、照片或实验结果的图 | 用 `hybrid` 记录[素材来源和分辨率](skills/visio-diagram/references/asset-pipeline.md)。图片可整体替换，内部可编辑性取决于素材格式。 |
| 参考图重绘 | 用 `reference-rebuild` 对照独立标注的结构、端点与几何关系。缺少独立证据时只能标为未核验草稿。 |
| 已有图件 | 先复制原件，再检查对象、分组和连接关系。原生富文本公式与 MathType OLE 分别验证。 |
| 论文交付 | 按最终尺寸审阅文字、箭头与版面。复杂三维投影需逐图核验。 |

## 智能体如何判断任务是否完成

`-ValidateOnly` 校验规格和素材并写入编译与审计文件，无需打开 Visio。`-Summary` 在成功或完成质量检查时输出一个 JSON 对象。先读退出码，再读 `quality_status`、`issue_codes` 和 `next_step`。

| 结果 | 应做的事 |
| --- | --- |
| 退出码 1 | 查标准错误中的阶段、对象和原因，修正输入、环境或工具。 |
| 退出码 2 | 查质量报告和素材审计，修正源规格，在新目录重跑。 |
| 退出码 0 | 继续检查状态。`technical_pass` 表示技术检查通过，`visual_review_required` 表示需独立复核。 |
| `publication_pass` | 仅在自动检查通过且独立复核与当前文件哈希匹配时报告论文验收通过。 |

## 代码结构与验证

[PowerShell 入口](skills/visio-diagram/scripts/visio.ps1)管理 Visio 生命周期和导出。[原生绘图模块](skills/visio-diagram/scripts/visio/)负责样式、形状、连接和检查。[Python 核心](skills/visio-diagram/scripts/visio_core/)负责规格编译、输出路径保护、布局、布线及质量判定。已有 Python 调用方仍可导入 `visio_publication`。

v5.3.1 随包提供 95 项测试。具备 Visio、Edge 和 Poppler 的桌面环境可以在上面的窗口执行完整随包回归。独立的参考图几何测量工具还需要 NumPy 和 SciPy。运行记录可能包含本机路径，分享图件前请检查交付目录。

```powershell
$env:VISIO_E2E_REQUIRED = '1'
& $env:PYTHON "$skill\tests\run_suite.py" --suite package
```
