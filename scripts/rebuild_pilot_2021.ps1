$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot
$python = (Get-Command python -ErrorAction Stop).Source
$backupRoot = Join-Path $repoRoot "data\interim\pre_rerun_1215"
$networkBase = Join-Path $repoRoot "data\base\network\2021\pilot"
$targets = @{}

function Add-BackupTarget([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        $resolved = (Resolve-Path -LiteralPath $Path).Path
        $targets[$resolved] = $true
    }
}

function Backup-Target([string]$SourcePath) {
    $relative = $SourcePath.Substring($repoRoot.Length).TrimStart("\")
    $destination = Join-Path $backupRoot $relative
    if (Test-Path -LiteralPath $destination) {
        $sourceHash = (Get-FileHash -LiteralPath $SourcePath -Algorithm SHA256).Hash
        $backupHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash
        if ($sourceHash -ne $backupHash) {
            $alternate = Join-Path $backupRoot (Join-Path "current_before_rebuild" $relative)
            if (-not (Test-Path -LiteralPath $alternate)) {
                New-Item -ItemType Directory -Force -Path (Split-Path $alternate) |
                    Out-Null
                Copy-Item -LiteralPath $SourcePath -Destination $alternate
                Write-Warning "Existing backup differs; current copy saved to $alternate"
            }
            else {
                Write-Warning "Existing backup differs; neither copy overwritten: $SourcePath"
            }
        }
        return
    }

    New-Item -ItemType Directory -Force -Path (Split-Path $destination) |
        Out-Null
    Copy-Item -LiteralPath $SourcePath -Destination $destination
}

function Invoke-Stage([string]$Name, [string[]]$Arguments) {
    $started = Get-Date
    Write-Host "`n=== $Name ==="
    if ($Name -eq "Elevation reuse check") {
        $previousErrorActionPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = "Continue"
            $output = & $python @Arguments 2>&1
            $exitCode = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $previousErrorActionPreference
        }
        foreach ($line in $output) {
            Write-Host $line
        }
    }
    else {
        & $python @Arguments
        $exitCode = $LASTEXITCODE
    }
    if ($exitCode -ne 0) {
        throw "Stage '$Name' failed with exit code $exitCode."
    }
    if (
        $Name -eq "Elevation reuse check" -and
        (($output | Out-String) -notmatch "reusing completed elevation outputs")
    ) {
        throw "Elevation did not report reuse; stop before rebuilding dependent outputs."
    }
    $elapsed = (Get-Date) - $started
    Write-Host ("=== {0}: {1:N1} s ===" -f $Name, $elapsed.TotalSeconds)
}

$backupStarted = Get-Date
if (Test-Path -LiteralPath $networkBase) {
    Get-ChildItem -LiteralPath $networkBase -File -Force -Recurse |
        Where-Object {
            $relative = $_.FullName.Substring($networkBase.Length).TrimStart("\")
            $relative -match '^(graph|_split)\\' -or
            $_.Name -match '^(active_costs|edge_costs|car_costs|car_peak|grid_(car|bike)_|points_|trunk_|combined_)' -or
            $_.Name -match '^\.(car_peak_apply|gridgraph_points|trunk).*checkpoint\.json$'
        } |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

$speedDirectory = Join-Path $repoRoot "data\interim\speeds"
if (Test-Path -LiteralPath $speedDirectory) {
    Get-ChildItem -LiteralPath $speedDirectory -File -Force -Recurse |
        Where-Object {
            $_.FullName -match 'speed_fit_baseline_2021_pilot' -or
            $_.Name -match '^(dvvrce-202[134]_matched|radar_segments_2021|free_flow_fit_2021|edge_features_2021|radar_fit_features_2021)'
        } |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

$baselineDirectory = Join-Path $speedDirectory "speed_fit_baseline_2021_pilot"
if (Test-Path -LiteralPath $baselineDirectory) {
    Get-ChildItem -LiteralPath $baselineDirectory -File -Force -Recurse |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

$avatarDirectory = Join-Path $repoRoot "data\interim\avatar"
if (Test-Path -LiteralPath $avatarDirectory) {
    Get-ChildItem -LiteralPath $avatarDirectory -File -Force -Recurse |
        Where-Object {
            $_.Name -match '(peak_model|peak_period_factors|model\.checkpoint|apply\.checkpoint)'
        } |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

$reportPattern = '^step(06_(osm_pilot|radar_speeds|speed_fit)|09_(points|grid_car|grid_bike|grid_comparison|trunk|combined_comparison)_pilot|10_(od_pilot|car_survey_check)|12_(avatar_peak_model|peak_costs_pilot))\.md$'
$reportDirectory = Join-Path $repoRoot "docs\data"
Get-ChildItem -LiteralPath $reportDirectory -File -Force |
    Where-Object { $_.Name -match $reportPattern } |
    ForEach-Object { Add-BackupTarget $_.FullName }

$gridCompareDirectory = Join-Path $repoRoot "data\interim\gridgraph"
if (Test-Path -LiteralPath $gridCompareDirectory) {
    Get-ChildItem -LiteralPath $gridCompareDirectory -File -Force -Recurse |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

$odDirectory = Join-Path $repoRoot "data\results\od\state=2021"
if (Test-Path -LiteralPath $odDirectory) {
    Get-ChildItem -LiteralPath $odDirectory -File -Force -Recurse |
        ForEach-Object { Add-BackupTarget $_.FullName }
}

foreach ($sourcePath in ($targets.Keys | Sort-Object)) {
    Backup-Target $sourcePath
}
$backupElapsed = (Get-Date) - $backupStarted
Write-Host (
    "=== Step 0 backup: {0} files considered; {1:N1} s ===" -f
    $targets.Count, $backupElapsed.TotalSeconds
)

$stateArgs = @("--state", "2021", "--area", "pilot")
$baselineCosts = "data\interim\speeds\speed_fit_baseline_2021_pilot\car_costs.parquet"
$point200 = "data\base\network\2021\pilot\points_200m.parquet"
$point1000 = "data\base\network\2021\pilot\points_1000m.parquet"
$trunkNodes = "data\base\network\2021\pilot\trunk_nodes.parquet"

Invoke-Stage "Elevation reuse check" (@("-m", "mobgrid.osm.elevation") + $stateArgs)
Invoke-Stage "Unfitted costs and routing baseline" (
    @("-m", "mobgrid.osm.costs") + $stateArgs + @("--prepare-fit-baseline")
)
Invoke-Stage "Radar matching and fit" @(
    "-m", "mobgrid.osm.radar_speeds", "--state", "2021",
    "--baseline-costs", $baselineCosts
)
Invoke-Stage "All-edge speed features" @(
    "-m", "mobgrid.osm.speed_features", "--state", "2021",
    "--baseline-costs", $baselineCosts
)
Invoke-Stage "Fitted car and active costs" (
    @("-m", "mobgrid.osm.costs") + $stateArgs
)
Invoke-Stage "AVATAR peak model" @(
    "-m", "mobgrid.osm.avatar_factors", "model", "--force"
)
Invoke-Stage "AVATAR apply" @(
    "-m", "mobgrid.osm.avatar_factors", "apply", "--force"
)

Invoke-Stage "Initial mode graphs" (
    @("-m", "mobgrid.graph.build") + $stateArgs
)
Invoke-Stage "Step 9 representative points" (
    @("-m", "mobgrid.layers.gridgraph", "points") + $stateArgs + @("--force")
)
Invoke-Stage "Step 10 cell density" @(
    "-m", "mobgrid.od", "density", "--state", "2021"
)
Invoke-Stage "Split-point mode graphs" @(
    "-m", "mobgrid.graph.build", "--state", "2021", "--area", "pilot",
    "--points-200m", $point200, "--points-1000m", $point1000
)
Invoke-Stage "Trunk links for graph boundaries" (
    @("-m", "mobgrid.layers.trunk", "links") + $stateArgs + @("--force")
)
Invoke-Stage "Point and trunk-boundary mode graphs" @(
    "-m", "mobgrid.graph.build", "--state", "2021", "--area", "pilot",
    "--points-200m", $point200, "--points-1000m", $point1000,
    "--trunk-nodes", $trunkNodes
)
Invoke-Stage "Grid point report" (
    @("-m", "mobgrid.layers.gridgraph", "report") + $stateArgs
)
Invoke-Stage "Car grid and report" (
    @("-m", "mobgrid.layers.gridgraph", "car-edges") + $stateArgs + @("--force")
)
Invoke-Stage "Car grid report" (
    @("-m", "mobgrid.layers.gridgraph", "car-report") + $stateArgs
)
Invoke-Stage "Bike grid and report" (
    @("-m", "mobgrid.layers.gridgraph", "bike-edges") + $stateArgs + @("--force")
)
Invoke-Stage "Bike grid report" (
    @("-m", "mobgrid.layers.gridgraph", "bike-report") + $stateArgs
)
Invoke-Stage "Grid comparison" (
    @("-m", "mobgrid.layers.gridgraph", "compare") + $stateArgs + @("--force")
)
Invoke-Stage "Grid comparison report" @("-m", "mobgrid.layers.gridgraph", "compare-report")

Invoke-Stage "Own-cell trunk bridges" @(
    "-m", "mobgrid.layers.trunk", "connectors", "--state", "2021", "--area", "pilot",
    "--variant", "own_cell", "--force"
)
Invoke-Stage "Trunk connectors" @(
    "-m", "mobgrid.layers.trunk", "connectors", "--state", "2021", "--area", "pilot",
    "--variant", "block5_transit", "--force"
)
Invoke-Stage "Combined car graph" @(
    "-m", "mobgrid.layers.trunk", "combined", "--state", "2021", "--area", "pilot",
    "--variant", "block5_transit", "--force"
)
Invoke-Stage "Trunk report" (
    @("-m", "mobgrid.layers.trunk", "report") + $stateArgs
)
Invoke-Stage "Combined graph comparison" @(
    "-m", "mobgrid.layers.trunk", "compare", "--state", "2021", "--area", "pilot",
    "--variant", "block5_transit", "--force"
)
Invoke-Stage "Combined graph comparison report" @("-m", "mobgrid.layers.trunk", "compare-report")

Invoke-Stage "Step 10 bike O-D" @(
    "-m", "mobgrid.od", "run", "--state", "2021", "--area", "pilot",
    "--mode", "bike", "--force"
)
Invoke-Stage "Step 10 four-period car O-D" @(
    "-m", "mobgrid.od", "run", "--state", "2021", "--area", "pilot",
    "--mode", "car", "--force"
)
Invoke-Stage "Step 10 validation" (
    @("-m", "mobgrid.od", "validate") + $stateArgs
)
Invoke-Stage "Step 10 report" (
    @("-m", "mobgrid.od", "report") + $stateArgs
)
Invoke-Stage "Step 10 survey check" @(
    "-m", "mobgrid.od", "survey-check", "--state", "2021", "--area", "pilot"
)
