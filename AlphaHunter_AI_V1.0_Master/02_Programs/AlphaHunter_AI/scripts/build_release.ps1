param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$MasterRoot = (Resolve-Path (Join-Path $ProjectRoot "..\..")).Path
$ReleaseBase = Join-Path $MasterRoot "03_Releases"
if (-not $Version) {
    $Version = (Get-Content -LiteralPath (Join-Path $ProjectRoot "VERSION") -Raw).Trim()
}
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "Invalid release version: $Version"
}

$ReleaseName = "AlphaHunter_AI_V$Version"
$Destination = [System.IO.Path]::GetFullPath((Join-Path $ReleaseBase $ReleaseName))
$ExpectedDestination = [System.IO.Path]::GetFullPath((Join-Path $ReleaseBase $ReleaseName))
$ArchivePath = [System.IO.Path]::GetFullPath((Join-Path $ReleaseBase "$ReleaseName.zip"))
$ChecksumPath = [System.IO.Path]::GetFullPath((Join-Path $ReleaseBase "$ReleaseName.sha256"))
if ($Destination -ne $ExpectedDestination -or -not $Destination.StartsWith([System.IO.Path]::GetFullPath($ReleaseBase))) {
    throw "Unexpected release destination: $Destination"
}

New-Item -ItemType Directory -Path $ReleaseBase -Force | Out-Null
if (Test-Path -LiteralPath $Destination) {
    Remove-Item -LiteralPath $Destination -Recurse -Force
}
foreach ($Artifact in @($ArchivePath, $ChecksumPath)) {
    if (Test-Path -LiteralPath $Artifact) {
        Remove-Item -LiteralPath $Artifact -Force
    }
}
New-Item -ItemType Directory -Path $Destination | Out-Null

$RootFiles = @(
    ".env.example", ".gitignore", "AlphaHunter_AI_Start.bat",
    "AlphaHunter_AI_Release_Start.bat", "README.md", "README_LEGACY.md",
    "RELEASE_MANIFEST.json", "requirements.txt", "VERSION"
)
$RootFiles += Get-ChildItem -LiteralPath $ProjectRoot -File -Filter "*.md" |
    Select-Object -ExpandProperty Name
$RootFiles | Sort-Object -Unique | ForEach-Object {
    $SourceFile = Join-Path $ProjectRoot $_
    if (Test-Path -LiteralPath $SourceFile) {
        Copy-Item -LiteralPath $SourceFile -Destination $Destination
    }
}

foreach ($Directory in @("app", "config", "scripts", "tests", "web")) {
    $SourceDirectory = Join-Path $ProjectRoot $Directory
    $TargetDirectory = Join-Path $Destination $Directory
    & robocopy $SourceDirectory $TargetDirectory /E /NFL /NDL /NJH /NJS /NP `
        /XD "__pycache__" ".pytest_cache" ".test_tmp_step3" `
        /XF "*.pyc" "*.pyo" "*.db" "*.db-journal" "*.db-wal" "*.db-shm"
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed for $Directory with exit code $LASTEXITCODE"
    }
}

$ReleaseDocs = Join-Path $Destination "docs"
New-Item -ItemType Directory -Path $ReleaseDocs -Force | Out-Null
Get-ChildItem -LiteralPath (Join-Path $MasterRoot "01_Design_Documents") -File -Filter "*.md" |
    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $ReleaseDocs }

$ReleaseData = Join-Path $Destination "data"
New-Item -ItemType Directory -Path $ReleaseData -Force | Out-Null
foreach ($Directory in @("csv", "examples")) {
    $SourceDirectory = Join-Path (Join-Path $ProjectRoot "data") $Directory
    if (Test-Path -LiteralPath $SourceDirectory) {
        Copy-Item -LiteralPath $SourceDirectory -Destination $ReleaseData -Recurse
    }
}

$BackupOutput = & python (Join-Path $ProjectRoot "scripts\backup_database.py")
if ($LASTEXITCODE -ne 0) {
    throw "Database backup failed."
}
$Backup = $BackupOutput | ConvertFrom-Json
if ($Backup.integrity_check -ne "ok") {
    throw "Database backup integrity check failed."
}
Copy-Item -LiteralPath $Backup.destination -Destination (Join-Path $ReleaseData "alphahunter.db")

Compress-Archive -LiteralPath $Destination -DestinationPath $ArchivePath -CompressionLevel Optimal
$Hash = Get-FileHash -LiteralPath $ArchivePath -Algorithm SHA256
Set-Content -LiteralPath $ChecksumPath -Encoding ascii -Value ($Hash.Hash.ToLower() + "  " + [System.IO.Path]::GetFileName($ArchivePath))

[ordered]@{
    version = $Version
    destination = $Destination
    archive = $ArchivePath
    archive_size_bytes = (Get-Item -LiteralPath $ArchivePath).Length
    sha256 = $Hash.Hash.ToLower()
    database_integrity = $Backup.integrity_check
} | ConvertTo-Json
