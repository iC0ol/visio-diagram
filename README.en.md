# Visio Diagram

[中文](README.md) · **English**　 [![GitHub release](https://img.shields.io/github/v/release/iC0ol/visio-diagram?color=2259a6)](https://github.com/iC0ol/visio-diagram/releases/latest) [![Release downloads](https://img.shields.io/github/downloads/iC0ol/visio-diagram/total?label=downloads&color=137769)](https://github.com/iC0ol/visio-diagram/releases)

Turn a prompt, a JSON specification or a reference image into an editable Microsoft Visio diagram with Codex. Open the `.vsdx` to change labels, move shapes and adjust connectors. Export the result as SVG, PDF or PNG.

**[Download the v5.3.1 skill](https://github.com/iC0ol/visio-diagram/releases/download/v5.3.1/visio-diagram-v5.3.1.zip)** · [Download the editable example](docs/examples/policy.vsdx?raw=1) · [View the JSON](docs/examples/policy.json) · [Release notes](https://github.com/iC0ol/visio-diagram/releases/tag/v5.3.1)

![A policy head moves up and down while both arrows stay connected in Visio](docs/examples/policy.gif)

The example contains seven native shapes and six connectors. Open the [Visio file](docs/examples/policy.vsdx?raw=1) and drag **Policy head** to try it. Each frame above comes from a Visio export at a different node position.

## Try a prompt in Codex

After installation, start a new chat and try the prompt below. To reproduce the exact layout, use the [example JSON](docs/examples/policy.json).

> Use `$visio-diagram` to draw a robot policy from left to right. Feed an RGB image into a CNN encoder and the joint state into a separate MLP. Fuse their features, then pass the result through a policy head to predict an action. Glue the arrows to the shapes. Deliver the VSDX, PNG and source JSON.

## Install the Codex skill

You need Windows, activated Microsoft Visio desktop, PowerShell 5.1 or 7, and Python 3.10 or later. For the optional publication PDF workflow, also install Microsoft Edge and Poppler's `pdftoppm`.

1. Extract the release ZIP and open PowerShell in the folder containing `visio-diagram`. With a Git clone, open PowerShell at the repository root.
2. Run the following commands. If upgrading, first move the old skill outside the skills directory and save any custom files. The installer stops if the destination already exists.

```powershell
$source = if (Test-Path -LiteralPath '.\skills\visio-diagram\SKILL.md') {
    (Resolve-Path '.\skills\visio-diagram').Path
} else {
    (Resolve-Path '.\visio-diagram' -ErrorAction Stop).Path
}
if (!(Test-Path -LiteralPath "$source\SKILL.md")) { throw 'SKILL.md missing. Check the extracted folder.' }
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skills = Join-Path $codexHome 'skills'
$skill = Join-Path $skills 'visio-diagram'
if (Test-Path -LiteralPath $skill) { throw 'Back up the installed skill outside the skills directory first.' }
New-Item -ItemType Directory -Path $skills -Force -ErrorAction Stop | Out-Null
Copy-Item -LiteralPath $source -Destination $skill -Recurse -ErrorAction Stop
```

3. In the same shell, confirm version `5.3.1`, install the [dependencies](skills/visio-diagram/requirements.txt) and run the health check. To try the clone without installing the skill, skip step 2 and first run `$skill = (Resolve-Path '.\skills\visio-diagram').Path`.

```powershell
Select-String -Path "$skill\SKILL.md" -Pattern 'version:'
$env:PYTHON = (Get-Command python.exe -ErrorAction Stop).Source
& $env:PYTHON -m pip install -r "$skill\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
$entry = Join-Path $skill 'scripts\visio.ps1'
powershell.exe -NoProfile -File $entry -HealthCheck
if ($LASTEXITCODE -ne 0) { throw 'Check your desktop Visio installation and activation.' }
```

4. Restart Codex and invoke `$visio-diagram` in a new chat. If you use a custom Python environment, make the same interpreter available to Codex.

## Render a first diagram

![The included example connects Input data, Validate records and Clean dataset](docs/examples/pipeline.png)

Run this in the same PowerShell session from a writable directory. Each run creates a separate folder. The [bundled example](skills/visio-diagram/assets/examples/pipeline.json) draws three nodes and two connectors on a 180 × 45 mm page.

```powershell
$job = New-Item -ItemType Directory -Path (Join-Path $PWD ("demo-" + [guid]::NewGuid().ToString("N")))
$spec = Join-Path $job.FullName 'pipeline.json'
Copy-Item -LiteralPath "$skill\assets\examples\pipeline.json" -Destination $spec
powershell.exe -NoProfile -File $entry -SpecPath $spec -ValidateOnly -Summary
if ($LASTEXITCODE -ne 0) { throw 'Resolve validation errors first.' }
powershell.exe -NoProfile -File $entry -SpecPath $spec -Summary
if ($LASTEXITCODE -ne 0) { throw 'Check stderr and the quality report.' }
Get-ChildItem -LiteralPath (Join-Path $job.FullName 'out')
```

Open `pipeline.vsdx` in the new `out` folder. It also contains the PNG, SVG, PDF and `pipeline-quality.json`. For an SVG-derived PDF, add `-PublicationPdf` to both validation and rendering. Use `VISIO_EDGE` and `VISIO_POPPLER` for custom executable paths. Review `*-publication.pdf` at final size and keep the native PDF for comparison.

### Reproduce the robot policy diagram

From the root of a Git clone, set up Python and the script entry point as in step 3. The following commands render a static diagram from the [policy specification](docs/examples/policy.json). Move the node in Visio to test the connectors.

```powershell
$job = New-Item -ItemType Directory -Path (Join-Path $PWD ("demo-" + [guid]::NewGuid().ToString("N")))
$spec = Join-Path $job.FullName 'policy.json'
Copy-Item -LiteralPath './docs/examples/policy.json' -Destination $spec
powershell.exe -NoProfile -File $entry -SpecPath $spec -ValidateOnly -Summary
if ($LASTEXITCODE -ne 0) { throw 'Resolve validation errors first.' }
powershell.exe -NoProfile -File $entry -SpecPath $spec -Summary
if ($LASTEXITCODE -ne 0) { throw 'Check stderr and the quality report.' }
Get-ChildItem -LiteralPath (Join-Path $job.FullName 'out')
```

## Choose a drawing method

| Task | Approach |
| --- | --- |
| Flowchart, architecture or algorithm | Use `native` for editable shapes, text, groups and connectors. |
| Icons, photos or plots | Use `hybrid` and record [asset sources and resolution](skills/visio-diagram/references/asset-pipeline.md). An imported image can be replaced as a unit. |
| Rebuild a reference | Use `reference-rebuild` with independent annotations for structure, endpoints and geometry. Without that evidence, treat the result as an unverified draft. |
| Edit an existing drawing | Work from a copy. Inspect groups, connections, rich text and any embedded MathType objects before editing. |

## Read the quality report

`-ValidateOnly` checks the specification and assets without opening Visio. With `-Summary`, read the exit code first, then `quality_status`, `issue_codes` and `next_step`.

| Result | Next step |
| --- | --- |
| Exit 1 | Inspect the stage, item and error on stderr. Check the input, environment or tool. |
| Exit 2 | Inspect the quality and asset reports. Fix the source and rerun in a fresh directory. |
| Exit 0 | Check the status. `technical_pass` covers automated checks. `visual_review_required` calls for independent review. |
| `publication_pass` | The automated checks passed and the independent review matches the exact output files. |

## Development and tests

[PowerShell](skills/visio-diagram/scripts/visio.ps1) manages Visio and exports. [Drawing modules](skills/visio-diagram/scripts/visio/) handle native objects, styling and connections. The [Python core](skills/visio-diagram/scripts/visio_core/) compiles specifications and checks layout, routing, paths and quality.

Version 5.3.1 ships with 95 package tests. Run the suite with Visio, Edge and Poppler available. The separate reference geometry tools also need NumPy and SciPy. Check logs for local paths before sharing.

```powershell
$env:VISIO_E2E_REQUIRED = '1'
& $env:PYTHON "$skill\tests\run_suite.py" --suite package
```

[Skill instructions](skills/visio-diagram/SKILL.md) · [Specification](skills/visio-diagram/references/diagram-spec-v2.md) · [Publication checks](skills/visio-diagram/references/publication-qa.md)
