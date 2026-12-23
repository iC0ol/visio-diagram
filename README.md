# Visio Diagram · v5.3.0

用 Codex 在 Windows 桌面上生成可编辑的 Microsoft Visio 图件。输入可以是文字需求、结构化 JSON 或参考图。输出包括 VSDX、选定的导出格式和可追溯的质量报告。

[智能体入口](skills/visio-diagram/SKILL.md) · [可运行示例](skills/visio-diagram/assets/examples/pipeline.json) · [规格说明](skills/visio-diagram/references/diagram-spec-v2.md) · [验收规则](skills/visio-diagram/references/publication-qa.md)

## 快速开始

需要 Windows、桌面版 Microsoft Visio、Windows PowerShell 5.1 或 PowerShell 7，以及 Python 3.10 以上版本。以下命令在仓库根目录执行。使用一个能安装依赖的 Python 环境。

```powershell
$skill = (Resolve-Path '.\skills\visio-diagram').Path
$env:PYTHON = (Get-Command python.exe).Source
& $env:PYTHON -m pip install -r "$skill\requirements.txt"
$entry = Join-Path $skill 'scripts\visio.ps1'
powershell.exe -NoProfile -File $entry -HealthCheck
```

将示例复制到独立工作目录。示例在 180 × 45 mm 页面上绘制三个原生节点和两条连接线。

```powershell
$job = New-Item -ItemType Directory -Path (Join-Path $PWD ("demo-" + [guid]::NewGuid().ToString("N")))
$spec = Join-Path $job.FullName 'pipeline.json'
Copy-Item -LiteralPath "$skill\assets\examples\pipeline.json" -Destination $spec
powershell.exe -NoProfile -File $entry -SpecPath $spec -ValidateOnly -Summary
if ($LASTEXITCODE -ne 0) { throw '请先处理校验错误' }
powershell.exe -NoProfile -File $entry -SpecPath $spec -Summary
```

在工作目录的 `out` 下查看输出。若要使用 SVG 生成论文 PDF，请先准备 Edge 和 Poppler 的 `pdftoppm`，在校验与绘图命令中都加入 `-PublicationPdf`。需要时用 `VISIO_EDGE` 和 `VISIO_POPPLER` 指定程序的绝对路径。此模式下 `*-publication.pdf` 是待复核的交付文件，原生 PDF 用于对照。

## 安装为 Codex 技能

将 [skills/visio-diagram](skills/visio-diagram) 整个文件夹复制到 Codex 的技能目录。以下命令适用于首次安装。已有版本请先单独备份，以免覆盖自定义内容。

```powershell
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skills = Join-Path $codexHome 'skills'
$target = Join-Path $skills 'visio-diagram'
if (Test-Path -LiteralPath $target) { throw '已有同名技能，请先备份' }
New-Item -ItemType Directory -Path $skills -Force | Out-Null
Copy-Item -LiteralPath $skill -Destination $target -Recurse
```

在新会话中可以这样使用。

> 用 $visio-diagram 把数据采集、异常检查、清洗、归档画成流程图。检查不通过时返回采集。交付可编辑的 VSDX、PDF 和源 JSON，检查回路线是否穿过文字。

## 适用范围

| 任务 | 选择与限制 |
| --- | --- |
| 流程图、架构图、算法图 | 用 `native` 保留原生文字、图形、组合和连接线。 |
| 含图标、照片或实验结果的图 | 用 `hybrid` 记录素材来源和分辨率。导入图片可以整体替换，内部元素的可编辑性取决于素材格式。 |
| 参考图重绘 | 用 `reference-rebuild` 对照独立标注的结构、端点与几何关系，另行检查像素差异和文字。 |
| 已有图件 | 使用副本。任意历史图件的局部修改需要检查原有对象和连接关系。原生公式与 MathType OLE 分别验证。 |
| 论文交付 | 按最终尺寸审阅文字、连线和版面。复杂三维投影需逐图核验。 |

## 执行与验收

`scripts/visio.ps1` 统一管理 Visio 生命周期和导出。`scripts/visio_core/` 负责规格编译、输出路径检查、组件布局、布线和质量判定。`scripts/visio/` 存放 PowerShell 的原生绘图、样式及检查函数。已有 Python 调用方仍可导入 `visio_publication`。

`-Summary` 返回单个 JSON 对象。退出码 1 表示输入、环境或工具错误，退出码 2 表示质量检查失败。退出码 0 时继续看 `quality_status` 和 `next_step`。静态校验会写入编译及审计中间文件。正式导出后的 `visual_review_required` 表示仍需独立复核。只有当前文件通过自动检查和绑定文件哈希的独立复核，才可报告 `publication_pass`。

在具备 Visio、Edge 和 Poppler 的桌面环境运行随包测试。此命令要求 Visio 可用，避免跳过真实绘图测试。

```powershell
$env:VISIO_E2E_REQUIRED = '1'
& $env:PYTHON "$skill\tests\run_suite.py" --suite package
```

独立的参考图几何测量工具额外依赖 NumPy 和 SciPy。运行记录可能包含本机路径，分享图件前请检查交付目录。
