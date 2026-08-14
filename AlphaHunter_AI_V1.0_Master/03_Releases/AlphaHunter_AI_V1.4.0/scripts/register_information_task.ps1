param(
    [int]$IntervalMinutes = 15,
    [string]$TaskName = "AlphaHunter Information Pipeline"
)

if ($IntervalMinutes -lt 5) {
    throw "IntervalMinutes must be at least 5."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$pipelineScript = Join-Path $PSScriptRoot "run_information_pipeline.py"
$pythonPath = (Get-Command python -ErrorAction Stop).Source
$envPath = Join-Path $projectRoot ".env"

if (-not (Test-Path -LiteralPath $envPath)) {
    throw "Create $envPath from .env.example and configure the information-source credentials first."
}

$action = New-ScheduledTaskAction `
    -Execute $pythonPath `
    -Argument ('"{0}"' -f $pipelineScript)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$taskSettings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $taskSettings `
    -Description "Sync SEC filings, Alpaca news, and FMP company events for AlphaHunter." `
    -Force | Out-Null

Write-Output "Registered task: $TaskName (every $IntervalMinutes minutes)"
