# 매일 학습 예약(T-047)을 Windows 작업 스케줄러에 등록한다. 다시 돌리면 같은 설정으로 덮어쓴다(멱등).
# 매일 03:17, 놓치면 PC가 켜진 뒤 가능한 빨리, 현재 사용자 로그온 상태에서만(비밀번호 저장 없음), 최대 2시간.
# 사용: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_daily_learn.ps1
$Root   = Split-Path -Parent $PSScriptRoot
$Script = Join-Path $Root 'scripts\daily_learn.ps1'
$Name   = 'shorts_auto_daily_learn'

$action    = New-ScheduledTaskAction -Execute 'powershell.exe' `
             -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`"" `
             -WorkingDirectory $Root
# 시작일은 다음 03:17(등록 시각보다 앞선 오늘 03:17을 '놓친 실행'으로 보지 않게).
$at = (Get-Date).Date.AddHours(3).AddMinutes(17); if ($at -le (Get-Date)) { $at = $at.AddDays(1) }
$trigger   = New-ScheduledTaskTrigger -Daily -At $at
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
             -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 7
Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description 'T-047 shorts_auto 매일 레퍼런스 3개 학습 (scripts\daily_learn.ps1, 로그 data\logs)' -Force | Out-Null
Get-ScheduledTask -TaskName $Name | Select-Object TaskName, State
