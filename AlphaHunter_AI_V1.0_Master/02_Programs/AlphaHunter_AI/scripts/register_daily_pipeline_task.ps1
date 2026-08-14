param(
    [string]$TaskName = "AlphaHunter AI Daily Pipeline",
    [string]$DailyAt = "08:00",
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $PythonPath) {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $VenvPython) {
        $PythonPath = $VenvPython
    } else {
        $PythonPath = (Get-Command python -ErrorAction Stop).Source
    }
}
$PipelineScript = Join-Path $ProjectRoot "scripts\run_pipeline.py"
$Action = New-ScheduledTaskAction `
    -Execute $PythonPath `
    -Argument ('"{0}"' -f $PipelineScript) `
    -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $DailyAt
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 4)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Run the resumable AlphaHunter daily research pipeline." `
    -Force

Write-Host "Registered '$TaskName' at $DailyAt."
