function Import-DiagramAssets {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][hashtable]$ShapeMap,
        [AllowNull()][object]$Validated,
        [AllowNull()][object]$QualityResult
    )

    $manifestPath = [string](Get-PropertyValue $Validated 'asset_manifest_path' '')
    if ([string]::IsNullOrWhiteSpace($manifestPath)) {
        return @()
    }
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) {
        Add-QualityIssue $QualityResult ([ordered]@{
            code = 'asset-manifest-missing'
            severity = 'critical'
            path = $manifestPath
            message = "Compiled asset manifest is missing."
        })
        return @()
    }

    Set-OperationContext 'assets.manifest' 'asset-manifest' $manifestPath
    $manifestDirectory = Split-Path -Parent (Resolve-Path -LiteralPath $manifestPath).Path
    $manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath $manifestPath | ConvertFrom-Json
    $imported = @()

    foreach ($shapeId in @(Get-PropertyValue $manifest 'delete_ids' @())) {
        $id = [string]$shapeId
        if ($ShapeMap.ContainsKey($id)) {
            Set-OperationContext 'assets.delete-placeholder' 'shape' $id
            try { [void]$ShapeMap[$id].Delete() } catch {}
        }
    }

    foreach ($shapeId in @(Get-PropertyValue $manifest 'hide_ids' @())) {
        $id = [string]$shapeId
        if ($ShapeMap.ContainsKey($id)) {
            Set-OperationContext 'assets.hide-placeholder' 'shape' $id
            $placeholder = $ShapeMap[$id]
            $placeholder.Text = ''
            Set-CellFormula $placeholder 'FillPattern' '0'
            Set-CellFormula $placeholder 'LinePattern' '0'
        }
    }

    $images = @(Get-PropertyValue $manifest 'images' @()) | Sort-Object {
        [int](Get-PropertyValue $_ 'z_index' 0)
    }
    foreach ($imageDefinition in $images) {
        $imageId = [string](Get-PropertyValue $imageDefinition 'id')
        Set-OperationContext 'assets.import' 'asset' $imageId
        $assetPath = [string](Get-PropertyValue $imageDefinition 'path')
        if ([string]::IsNullOrWhiteSpace($assetPath)) {
            Add-QualityIssue $QualityResult ([ordered]@{
                code = 'asset-missing-path'
                severity = 'critical'
                asset_id = $imageId
                message = "Asset instance has no path."
            })
            continue
        }
        if (-not [IO.Path]::IsPathRooted($assetPath)) {
            $assetPath = Join-Path $manifestDirectory $assetPath
        }
        if (-not (Test-Path -LiteralPath $assetPath -PathType Leaf)) {
            Add-QualityIssue $QualityResult ([ordered]@{
                code = 'asset-missing'
                severity = 'critical'
                asset_id = $imageId
                path = $assetPath
                message = "Asset file does not exist."
            })
            continue
        }

        $importedPath = (Resolve-Path -LiteralPath $assetPath).Path
        $usedFallback = $false
        try {
            $picture = $Page.Import($importedPath)
        }
        catch {
            $fallbackPath = [IO.Path]::ChangeExtension($importedPath, '.emf')
            if ([IO.Path]::GetExtension($importedPath).ToLowerInvariant() -eq '.svg' -and
                (Test-Path -LiteralPath $fallbackPath -PathType Leaf)) {
                Add-QualityIssue $QualityResult ([ordered]@{
                    code = 'asset-import-fallback'
                    severity = 'info'
                    asset_id = $imageId
                    path = $importedPath
                    fallback_path = $fallbackPath
                    message = "SVG import failed; imported same-stem EMF fallback."
                })
                $picture = $Page.Import($fallbackPath)
                $assetPath = $fallbackPath
                $usedFallback = $true
            }
            else {
                Add-QualityIssue $QualityResult ([ordered]@{
                    code = 'asset-import-failed'
                    severity = 'critical'
                    asset_id = $imageId
                    path = $importedPath
                    message = "Asset import failed: $($_.Exception.Message)"
                })
                continue
            }
        }
        try { $picture.NameU = "asset_$($imageId -replace '[^A-Za-z0-9_]', '_')" } catch {}
        # Register the picture under its spec id so group creation can select it
        # the same way it selects native shapes.  Without this the semantic
        # module groups exclude their photos and the module tears apart when it
        # is dragged in Visio.
        $ShapeMap[$imageId] = $picture
        $placedWidth = [double](Get-PropertyValue $imageDefinition 'placed_width' (Get-PropertyValue $imageDefinition 'width'))
        $placedHeight = [double](Get-PropertyValue $imageDefinition 'placed_height' (Get-PropertyValue $imageDefinition 'height'))
        $targetX = [double](Get-PropertyValue $imageDefinition 'x')
        $targetY = [double](Get-PropertyValue $imageDefinition 'y')
        $lockAspect = [bool](Get-PropertyValue $imageDefinition 'lock_aspect' $true)
        Set-CellFormula $picture 'LockAspect' '0'
        Set-CellFormula $picture 'PinX' "$(Convert-ToInvariantNumber $targetX) in"
        Set-CellFormula $picture 'PinY' "$(Convert-ToInvariantNumber $targetY) in"
        Set-CellFormula $picture 'Width' "$(Convert-ToInvariantNumber $placedWidth) in"
        Set-CellFormula $picture 'Height' "$(Convert-ToInvariantNumber $placedHeight) in"
        $lockAspectFormula = if ($lockAspect) { '1' } else { '0' }
        Set-CellFormula $picture 'LockAspect' $lockAspectFormula

        $rotation = [double](Get-PropertyValue $imageDefinition 'rotation' 0)
        if ($rotation -ne 0) {
            Set-CellFormula $picture 'Angle' "$(Convert-ToInvariantNumber $rotation) deg"
        }
        $opacity = [double](Get-PropertyValue $imageDefinition 'opacity' 1)
        if ($opacity -lt 1) {
            $transparency = [Math]::Max(0, [Math]::Min(100, (1 - $opacity) * 100))
            Set-CellFormula $picture 'Transparency' "$(Convert-ToInvariantNumber $transparency)%"
        }
        $zIndex = [int](Get-PropertyValue $imageDefinition 'z_index' 0)
        $layer = [string](Get-PropertyValue $imageDefinition 'layer' 'content')
        $actualPinX = [double]$picture.CellsU('PinX').ResultIU
        $actualPinY = [double]$picture.CellsU('PinY').ResultIU
        $actualWidth = [double]$picture.CellsU('Width').ResultIU
        $actualHeight = [double]$picture.CellsU('Height').ResultIU
        $actualBounds = Get-VisioBoundingBox $picture 1
        $dimensionTolerance = 0.02
        if ([Math]::Abs($actualWidth - $placedWidth) -gt $dimensionTolerance -or
            [Math]::Abs($actualHeight - $placedHeight) -gt $dimensionTolerance) {
            Add-QualityIssue $QualityResult ([ordered]@{
                code = 'asset-size-mismatch'
                severity = 'critical'
                asset_id = $imageId
                expected = [ordered]@{ width = $placedWidth; height = $placedHeight }
                actual = [ordered]@{ width = $actualWidth; height = $actualHeight }
                message = "Imported asset actual size differs from requested size."
            })
        }
        $frameShape = $null
        $frameLine = [string](Get-PropertyValue $imageDefinition 'frame_line' '')
        $frameLineWidth = [double](Get-PropertyValue $imageDefinition 'frame_line_width' 0)
        if (-not [string]::IsNullOrWhiteSpace($frameLine) -and $frameLine.ToLowerInvariant() -ne 'none' -and $frameLineWidth -gt 0) {
            Assert-Color $frameLine "asset[$imageId].frame_line"
            $frameShape = $Page.DrawRectangle(
                ($actualPinX - ($actualWidth / 2.0)),
                ($actualPinY - ($actualHeight / 2.0)),
                ($actualPinX + ($actualWidth / 2.0)),
                ($actualPinY + ($actualHeight / 2.0))
            )
            try { $frameShape.NameU = "asset_$($imageId -replace '[^A-Za-z0-9_]', '_')_frame" } catch {}
            Set-CellFormula $frameShape 'FillPattern' '0'
            Set-CellFormula $frameShape 'LineColor' (Convert-HexColorToFormula $frameLine)
            Set-CellFormula $frameShape 'LineWeight' "$(Convert-ToInvariantNumber $frameLineWidth) pt"
            Set-CellFormula $frameShape 'LinePattern' '1'
            Set-CellFormula $frameShape 'ShdwPattern' '0'
        }
        foreach ($assetShape in @($picture, $frameShape)) {
            if ($null -eq $assetShape) {
                continue
            }
            if ($layer.ToLowerInvariant() -eq 'background') {
                try { [void]$assetShape.SendToBack() } catch {}
            }
            elseif ($layer.ToLowerInvariant() -eq 'foreground') {
                try { [void]$assetShape.BringToFront() } catch {}
            }
            elseif ($zIndex -lt 0) {
                try { [void]$assetShape.SendToBack() } catch {}
            }
            elseif ($zIndex -gt 0) {
                try { [void]$assetShape.BringToFront() } catch {}
            }
        }
        $imported += [ordered]@{
            id = $imageId
            path = $assetPath
            width = $placedWidth
            height = $placedHeight
            actual_pin_x = $actualPinX
            actual_pin_y = $actualPinY
            actual_width = $actualWidth
            actual_height = $actualHeight
            bounding_box = $actualBounds
            shape_type = $picture.Type
            type = [string](Get-PropertyValue $imageDefinition 'type' '')
            role = [string](Get-PropertyValue $imageDefinition 'role' '')
            layer = $layer
            z_index = $zIndex
            embedded = $true
            lock_aspect = $lockAspect
            fallback_used = $usedFallback
            frame_line = $frameLine
            frame_line_width = $frameLineWidth
            frame_shape = if ($null -ne $frameShape) { $frameShape.NameU } else { $null }
        }
    }

    if ($null -ne $QualityResult) {
        Add-QualityCheck $QualityResult 'asset-embedding'
        $QualityResult.asset_embedding = $imported
    }
    return $imported
}

function Get-GroupDefinitions {
    param([AllowNull()][object]$Validated)

    if ($null -eq $Validated -or $null -eq $Validated.specification) {
        return @()
    }
    return @(Get-PropertyValue $Validated.specification '_groups' @()) | Where-Object {
        -not [string]::IsNullOrWhiteSpace([string](Get-PropertyValue $_ 'id' ''))
    } | Sort-Object {
        [int](Get-PropertyValue $_ 'depth' 0)
    }
}

function New-VisioGroups {
    param(
        [Parameter(Mandatory = $true)][object]$Page,
        [Parameter(Mandatory = $true)][hashtable]$ShapeMap,
        [Parameter(Mandatory = $true)][object]$Validated,
        [AllowNull()][object]$QualityResult
    )

    $groups = @(Get-GroupDefinitions $Validated)
    $audit = [ordered]@{
        status = 'pass'
        native_group_count = 0
        groups = @()
        ungrouped_expected_members = @()
        issues = @()
    }
    if ($groups.Count -eq 0) {
        if ($null -ne $QualityResult) {
            Add-QualityCheck $QualityResult 'visio-grouping'
            $QualityResult.group_audit = $audit
        }
        return $audit
    }

    $groupMap = @{}
    $groupChildNames = @{}
    $visSelTypeEmpty = 0
    $visSelect = 2

    foreach ($groupDefinition in $groups) {
        $groupId = [string](Get-PropertyValue $groupDefinition 'id')
        Set-OperationContext 'group.create' 'group' $groupId
        $memberIds = @(Get-PropertyValue $groupDefinition 'members' @()) | ForEach-Object { [string]$_ }
        if ($memberIds.Count -eq 0) {
            $issue = [ordered]@{
                code = 'group-empty'
                severity = 'critical'
                group_id = $groupId
                message = "Group '$groupId' has no members."
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
            continue
        }

        $selection = $Page.CreateSelection($visSelTypeEmpty)
        $selectedCount = 0
        $childNames = @{}
        foreach ($memberId in $memberIds) {
            if (-not $ShapeMap.ContainsKey($memberId)) {
                $audit.ungrouped_expected_members = @($audit.ungrouped_expected_members + $memberId)
                $issue = [ordered]@{
                    code = 'group-member-not-rendered'
                    severity = 'critical'
                    group_id = $groupId
                    member_id = $memberId
                    message = "Expected group member '$memberId' was not rendered."
                }
                $audit.issues = @($audit.issues + $issue)
                Add-QualityIssue $QualityResult $issue
                continue
            }
            $shape = $ShapeMap[$memberId]
            $childNames[$memberId] = [string]$shape.NameU
            [void]$selection.Select($shape, $visSelect)
            $selectedCount++
        }
        if ($selectedCount -ne $memberIds.Count -or $selectedCount -lt 2) {
            continue
        }

        try {
            $groupShape = $selection.Group()
            $groupName = 'group_' + ($groupId -replace '[^A-Za-z0-9_]', '_')
            try { $groupShape.NameU = $groupName } catch {}
            $groupMap[$groupId] = $groupShape
            $groupChildNames[$groupId] = $childNames
            $actualMembers = @()
            for ($childIndex = 1; $childIndex -le $groupShape.Shapes.Count; $childIndex++) {
                $actualMembers += [string]$groupShape.Shapes.Item($childIndex).NameU
            }
            foreach ($memberId in $memberIds) {
                $childName = $childNames[$memberId]
                try {
                    $ShapeMap[$memberId] = $groupShape.Shapes.ItemU($childName)
                }
                catch {
                    $audit.ungrouped_expected_members = @($audit.ungrouped_expected_members + $memberId)
                    $issue = [ordered]@{
                        code = 'group-child-lookup'
                        severity = 'critical'
                        group_id = $groupId
                        member_id = $memberId
                        message = "Grouped child '$memberId' could not be found by stable NameU."
                    }
                    $audit.issues = @($audit.issues + $issue)
                    Add-QualityIssue $QualityResult $issue
                }
            }
            # Grouping can re-stack children even when page-level creation
            # order was correct. Reapply the compiler's unified draw order to
            # every native child and imported picture. Calling BringToFront in
            # back-to-front sequence leaves the final child visually on top.
            $drawMemberIds = @(Get-PropertyValue $groupDefinition 'draw_members' $memberIds) | ForEach-Object { [string]$_ }
            foreach ($memberId in $drawMemberIds) {
                if (-not $childNames.ContainsKey($memberId)) { continue }
                try {
                    $child = $groupShape.Shapes.ItemU($childNames[$memberId])
                    [void]$child.BringToFront()
                }
                catch {
                    $issue = [ordered]@{
                        code = 'group-member-z-order'
                        severity = 'critical'
                        group_id = $groupId
                        member_id = $memberId
                        message = "Grouped child '$memberId' could not be placed in deterministic draw order."
                    }
                    $audit.issues = @($audit.issues + $issue)
                    Add-QualityIssue $QualityResult $issue
                }
            }
            $audit.native_group_count++
            $audit.groups = @($audit.groups + [ordered]@{
                id = $groupId
                name_u = [string]$groupShape.NameU
                member_count = [int]$groupShape.Shapes.Count
                expected_members = $memberIds
                draw_members = $drawMemberIds
                actual_members = $actualMembers
                reference_id = Get-PropertyValue $groupDefinition 'reference_id'
            })
        }
        catch {
            $issue = [ordered]@{
                code = 'group-create-failed'
                severity = 'critical'
                group_id = $groupId
                message = "Visio grouping failed: $($_.Exception.Message)"
            }
            $audit.issues = @($audit.issues + $issue)
            Add-QualityIssue $QualityResult $issue
        }
    }

    if ($audit.issues.Count -gt 0) {
        $audit.status = 'fail'
    }
    if ($null -ne $QualityResult) {
        Add-QualityCheck $QualityResult 'visio-grouping'
        $QualityResult.group_audit = $audit
    }
    return $audit
}
