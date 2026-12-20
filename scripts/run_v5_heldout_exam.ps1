<#
.SYNOPSIS
  Chạy kỳ thi mù ngoài mẫu (C1) cho V5 so với A2 trên 15 task mới (tasks/redrunner-heldout-v5).
  Gồm 60 episodes (15 tasks x 2 models x 2 arms), tự động resume nếu dừng giữa chừng, giữ GPU <= 75 C.

.EXAMPLE
  # Kiểm tra khô (không tốn GPU):
  .\scripts\run_v5_heldout_exam.ps1 -DryRun

  # Chạy thật đủ cả 4 ô (Qwen A2 -> Qwen V5 -> FrogNano A2 -> FrogNano V5):
  .\scripts\run_v5_heldout_exam.ps1

  # Chạy riêng Qwen V5 trước:
  .\scripts\run_v5_heldout_exam.ps1 -Models @("qwen3.5-4b") -Arms @("v5")
#>
param(
    [string[]]$Models = @("qwen3.5-4b", "frognano-4b"),
    [string[]]$Arms = @("a2", "v5"),
    [string]$OutRoot = "..\phase0\runs\v5-heldout-exam-2026-12-15",
    [int]$GpuPauseC = 75,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    throw "Khong tim thay Python venv tai $Py"
}

# Bypass proxy cho Ollama (11434) nhung giu proxy ngoai cho uvx/MCP
$env:PYTHONPATH = $RepoRoot
$env:OPENAI_API_KEY = "ollama"
$env:NO_PROXY = "localhost,127.0.0.1,::1"
$env:no_proxy = "localhost,127.0.0.1,::1"
$env:FROGNANO_UNITY_WORKSPACES = "C:\Users\dungbt06\uw"
$env:FROGNANO_GPU_TEMP_PAUSE_C = "$GpuPauseC"
$env:FROGNANO_LOCAL_TASKS = "tasks/redrunner-heldout-v5"

foreach ($arm in $Arms) {
    $cfg = Join-Path $RepoRoot "configs\v5-heldout-$arm.yaml"
    if (-not (Test-Path $cfg)) {
        throw "Khong tim thay config: $cfg"
    }
    foreach ($model in $Models) {
        $cellOut = Join-Path $OutRoot "$model-$arm"
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host "  BLIND HELDOUT EXAM: model=$model | arm=$arm | out=$cellOut" -ForegroundColor Cyan
        Write-Host "============================================================" -ForegroundColor Cyan

        $argsList = @(
            "scripts\run_matrix.py",
            "--config", $cfg,
            "--out", $cellOut,
            "--models", $model,
            "--conditions", "F4",
            "--loop-arm", "rescue",
            "--tasks-dir", "tasks\redrunner-heldout-v5"
        )
        if ($DryRun) {
            $argsList += "--dry-run"
        }

        & $Py @argsList
        if ($LASTEXITCODE -ne 0) {
            throw "run_matrix.py that bai (exit=$LASTEXITCODE) o o $model / $arm"
        }
    }
}

Write-Host ""
Write-Host "HOAN TAT TAT CA CAC O KY THI MU V5-HELDOUT!" -ForegroundColor Green
