# Stops one run of scripts/run_multi_place.py and everything it started. usage: stop_run.ps1 NAME (the folder under uw\runs)
param([Parameter(Mandatory=$true)][string]$Name)
$all = Get-CimInstance Win32_Process
$ids = @($all | ? { $_.Name -match '^python' -and $_.CommandLine -match 'run_multi_place' -and $_.CommandLine -match ('runs\\' + [regex]::Escape($Name) + '(\s|"|$)') } | % { $_.ProcessId })
if (-not $ids.Count) { "no run named $Name"; exit 0 }
do { $more = @($all | ? { $ids -contains $_.ParentProcessId -and $ids -notcontains $_.ProcessId } | % { $_.ProcessId }); $ids += $more } while ($more.Count)
foreach ($i in $ids) { $p = $all | ? { $_.ProcessId -eq $i }; "stop $i $($p.Name)"; Stop-Process -Id $i -Force -ErrorAction SilentlyContinue }
Start-Sleep 3
Get-CimInstance Win32_Process -Filter "Name='Unity.exe'" | % { "unity still running: $($_.ProcessId)" }
