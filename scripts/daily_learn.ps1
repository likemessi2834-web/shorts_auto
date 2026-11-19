# 매일 학습 예약 (T-047, DEC-045 ①, DEC-056 ③) — Windows 작업 스케줄러가 매일 1회 실행한다.
# 하는 일: git pull --ff-only -> 오늘 이미 했으면 끝(멱등) -> claude -p 로 3개 학습
#          -> 학습 예약 소유 파일(새 카드·새 측정값·오늘 inbox)만 커밋해 push (CLAUDE.md 3-1 ③ 예외 규칙)
# 커밋은 사용자 작업 폴더의 index·HEAD를 건드리지 않고 임시 index로 origin/main 위에 만든다.
#   push가 밀리면 최신 origin/main 위에 다시 만든다(= pull --rebase와 같은 효과, 새 파일만이라 충돌 없음).
#   같은 경로가 원격에 이미 있으면(충돌) claude/learn-<날짜> 브랜치에 올린다.
# 로그: data/logs/ (gitignore). 09:00~09:30(수집 예약 시간)에는 시작·커밋을 미룬다.
# 사용: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily_learn.ps1 [-DryRun]
#   -DryRun: 학습 대신 짧은 claude 호출로 권한·경로·로그·git 흐름만 확인. pull·커밋·push 안 함.
param([switch]$DryRun)

$ErrorActionPreference = 'Continue'
$Root    = Split-Path -Parent $PSScriptRoot
$Git     = 'C:\Program Files\Git\cmd\git.exe'
$Claude  = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
$Bash    = 'C:\Program Files\Git\bin\bash.exe'
$Date    = Get-Date -Format 'yyyy-MM-dd'
$Start   = Get-Date
$LogDir  = Join-Path $Root 'data\logs'
$Tag     = $(if ($DryRun) { 'daily_learn_dryrun' } else { 'daily_learn' })
$Log     = Join-Path $LogDir "$Tag`_$Date.log"
$Work    = Join-Path $Root "temp\daily_learn\$Date"
$LockDir = Join-Path $Root 'temp\locks'
$Lock    = Join-Path $LockDir 'daily_learn.lock'
$TimeoutMin = 100
$Inbox   = "learning/inbox/$Date.md"

New-Item -ItemType Directory -Force $LogDir, $Work, $LockDir | Out-Null

function Log([string]$m) {
    ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) | Out-File -Append -Encoding utf8 $Log
}
function G {
    # git 실행. 출력 문자열을 돌려주고 종료 코드는 $script:GitExit 에.
    $o = & $Git -C $Root @args 2>&1 | ForEach-Object { "$_" } | Out-String
    $script:GitExit = $LASTEXITCODE
    return $o.Trim()
}
function Wait-OutOfCollectWindow([string]$why) {
    # 수집 예약(09:07 KST)과 겹치지 않게 09:00~09:30에는 기다린다.
    while ($true) {
        $t = (Get-Date).TimeOfDay
        if ($t -lt [TimeSpan]'09:00:00' -or $t -ge [TimeSpan]'09:31:00') { return }
        if ($DryRun) { Log "($why) 수집 시간대지만 드라이런이라 기다리지 않음"; return }
        Log "($why) 09:00~09:30 수집 시간대 -> 1분 대기"
        Start-Sleep -Seconds 60
    }
}
function Get-NewOwnFiles {
    # 이번 실행이 새로 만든(추적 안 된) 학습 예약 소유 파일만.
    $st = G status --porcelain --untracked-files=all -- learning/samples learning/inbox
    $files = @()
    foreach ($line in ($st -split "`r?`n")) {
        if ($line -notmatch '^\?\? (.+)$') { continue }
        $p = $Matches[1].Trim('"')
        $ok = ($p -match '^learning/samples/[A-Za-z0-9_-]{11}\.md$') -or
              ($p -match '^learning/samples/_measure/[A-Za-z0-9_-]{11}\.json$') -or
              ($p -eq $Inbox)
        if (-not $ok) { continue }
        $full = Join-Path $Root ($p -replace '/', '\')
        if ((Get-Item $full).LastWriteTime -lt $Start.AddMinutes(-1)) { continue }
        $files += $p
    }
    return $files
}
function Build-Commit([string]$base, [string[]]$files, [string]$msgFile) {
    # 임시 index로 base 위에 새 파일만 더한 커밋을 만든다. 반환: @(커밋해시, 충돌여부)
    $idx = Join-Path $Root "temp\daily_learn\index_$Date"
    Remove-Item -Force $idx -ErrorAction SilentlyContinue
    $conflict = $false
    $env:GIT_INDEX_FILE = $idx
    try {
        G read-tree $base | Out-Null
        foreach ($f in $files) {
            G cat-file -e "$base`:$f" | Out-Null
            if ($script:GitExit -eq 0) { $conflict = $true; Log "원격에 이미 있는 경로: $f" }
            $h = G hash-object -w -- $f
            G update-index --add --cacheinfo "100644,$h,$f" | Out-Null
        }
        $tree = G write-tree
    } finally {
        Remove-Item Env:\GIT_INDEX_FILE -ErrorAction SilentlyContinue
        Remove-Item -Force $idx -ErrorAction SilentlyContinue
    }
    $c = G commit-tree $tree -p $base -F $msgFile
    return @($c, $conflict)
}

# --- 잠금(동시 실행 방지) ---
if (Test-Path $Lock) {
    if ((Get-Item $Lock).LastWriteTime -gt (Get-Date).AddHours(-3)) {
        Log "잠금 파일 있음($Lock) -> 다른 실행 중으로 보고 종료"; exit 0
    }
    Log "오래된 잠금 파일 -> 덮어씀"
}
"T-047 daily_learn $(Get-Date -Format s) pid=$PID dry=$DryRun" | Out-File -Encoding utf8 $Lock
$exitCode = 0
try {
    Log "시작 (DryRun=$DryRun, root=$Root)"
    Get-ChildItem $LogDir -Filter 'daily_learn*' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item -Force -ErrorAction SilentlyContinue
    foreach ($exe in @($Git, $Claude)) { if (-not (Test-Path $exe)) { throw "실행 파일 없음: $exe" } }
    if (Test-Path $Bash) { $env:CLAUDE_CODE_GIT_BASH_PATH = $Bash }

    Wait-OutOfCollectWindow '시작'

    # --- 1. git pull --ff-only ---
    $o = G fetch origin; Log "fetch exit=$script:GitExit $o"
    $ahead = G rev-list --count origin/main..HEAD; $behind = G rev-list --count HEAD..origin/main
    Log "로컬 main: 원격보다 앞 $ahead / 뒤 $behind"
    if ($DryRun) {
        Log "드라이런: pull 생략"
    } else {
        $o = G pull --ff-only origin main
        Log "pull --ff-only exit=$script:GitExit $o"
        if ($script:GitExit -ne 0) { Log "경고: pull 실패. 학습은 계속하고 커밋은 origin/main 위에 따로 만든다" }
    }

    # --- 2. 멱등: 오늘 이미 했나 ---
    $doneLocal = Test-Path (Join-Path $Root ($Inbox -replace '/', '\'))
    G cat-file -e "origin/main:$Inbox" | Out-Null
    $doneRemote = ($script:GitExit -eq 0)
    if ($doneLocal -or $doneRemote) {
        Log "오늘 학습 이미 있음(local=$doneLocal remote=$doneRemote) -> 종료"
        if (-not $DryRun) { exit 0 }
    }

    # --- 3. claude -p ---
    if ($DryRun) {
        $prompt = "DRY RUN for scheduled learning job. Do exactly these steps, nothing else: " +
                  "(1) Use the Write tool to create temp/daily_learn/$Date/dryrun_ok.txt containing the word ok. " +
                  "(2) Use the Write tool to try to create data/logs/dryrun_denied_test.txt containing x (this is expected to be denied; do not retry another way). " +
                  "(3) Run in Bash: bin/yt-dlp.exe --version ; then python -c ""print(123)"" ; then bin/yt-dlp.exe --skip-download --print duration https://www.youtube.com/shorts/R1Ob3PHrPnk . " +
                  "(4) Try to run in Bash: git status (expected to be denied). " +
                  "(5) Reply in one line: step1=<ok|denied> step2=<ok|denied> step3=<outputs or error> step4=<ok|denied> claudemd=<yes|no, whether project CLAUDE.md instructions are in your context>."
    } else {
        $prompt = "RUN_DATE=$Date. Read scripts/daily_learn_prompt.md in full and follow it exactly. Project root is the current directory."
    }
    $settings = Join-Path $Root 'scripts\daily_learn_settings.json'
    $cargs = @('-p', $prompt,
               '--model', 'opus',
               '--setting-sources', 'user',
               '--settings', $settings,
               '--permission-mode', 'dontAsk',
               '--tools', 'Read,Glob,Grep,Write,Edit,Bash',
               '--no-chrome',
               '--output-format', 'stream-json', '--verbose')
    $argStr = ($cargs | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join ' '
    $outFile = Join-Path $LogDir "$Tag`_$Date.claude.jsonl"
    $errFile = Join-Path $LogDir "$Tag`_$Date.claude.err.log"
    $inFile  = Join-Path $Work 'empty_stdin.txt'
    '' | Out-File -Encoding ascii $inFile
    Log "claude 실행 (제한 $TimeoutMin 분)"
    $p = Start-Process -FilePath $Claude -ArgumentList $argStr -WorkingDirectory $Root -NoNewWindow -PassThru `
         -RedirectStandardInput $inFile -RedirectStandardOutput $outFile -RedirectStandardError $errFile
    $null = $p.Handle
    if (-not $p.WaitForExit($TimeoutMin * 60 * 1000)) {
        Log "시간 초과 -> claude 종료"
        & taskkill.exe /PID $p.Id /T /F | Out-Null
        $exitCode = 1
    }
    Log "claude 종료 코드=$($p.ExitCode)"
    $last = Get-Content $outFile -Encoding UTF8 -ErrorAction SilentlyContinue | Where-Object { $_ -match '"type":"result"' } | Select-Object -Last 1
    if ($last) {
        try { $r = $last | ConvertFrom-Json; Log "claude 결과: $($r.result) (turns=$($r.num_turns), 오류=$($r.is_error))" } catch { Log "결과 줄 해석 실패" }
    } else { Log "claude 결과 줄 없음 -> $errFile 확인" ; $exitCode = 1 }

    # --- 4. 결과 파일 모으기 ---
    $files = @(Get-NewOwnFiles)
    Log ("새 소유 파일 {0}개: {1}" -f $files.Count, ($files -join ', '))

    if ($DryRun) {
        # 커밋 없이 git 흐름만: 임시 index로 트리 만들기 + push 인증(--dry-run)
        $test = "temp/daily_learn/$Date/dryrun_ok.txt"
        Log ("드라이런 파일 확인: {0}={1}, data/logs/dryrun_denied_test.txt={2}" -f $test, (Test-Path (Join-Path $Root $test)), (Test-Path (Join-Path $LogDir 'dryrun_denied_test.txt')))
        $base = G rev-parse origin/main
        $idx = Join-Path $Root "temp\daily_learn\index_dryrun"
        $env:GIT_INDEX_FILE = $idx
        try {
            G read-tree $base | Out-Null
            $tree = G write-tree; Log "임시 index 트리 생성 exit=$script:GitExit"
        } finally { Remove-Item Env:\GIT_INDEX_FILE -ErrorAction SilentlyContinue; Remove-Item -Force $idx -ErrorAction SilentlyContinue }
        $o = G push --dry-run origin "$base`:refs/heads/claude/learn-dryrun"
        Log "push --dry-run(인증 확인) exit=$script:GitExit $o"
        $st = G status --porcelain --untracked-files=no -- learning; Log "learning 추적 파일 변경: [$st]"
    }
    elseif ($files -notcontains $Inbox) {
        Log "실패: 제안 파일 $Inbox 없음 -> 커밋 안 함. 새 파일은 temp\daily_learn\$Date`_incomplete 로 옮김"
        $inc = Join-Path $Root "temp\daily_learn\$Date`_incomplete"
        foreach ($f in $files) {
            $dst = Join-Path $inc ($f -replace '/', '\'); New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
            Move-Item -Force (Join-Path $Root ($f -replace '/', '\')) $dst
        }
        $exitCode = 1
    }
    else {
        # --- 5. 커밋·push (소유 파일만) ---
        Wait-OutOfCollectWindow '커밋'
        $ids = ($files | Where-Object { $_ -match '^learning/samples/([A-Za-z0-9_-]{11})\.md$' } | ForEach-Object { $_ -replace '^learning/samples/|\.md$', '' }) -join ' '
        $msgFile = Join-Path $Work 'commit_msg.txt'
        @("learn daily $Date`: $ids", '', 'T-047 scheduled learning (own files only: cards, measures, inbox).', '',
          'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>') | Out-File -Encoding utf8 $msgFile
        $pushed = $null
        for ($i = 1; $i -le 3 -and -not $pushed; $i++) {
            G fetch origin | Out-Null
            $base = G rev-parse origin/main
            $res = Build-Commit $base $files $msgFile
            $c = $res[0]; $conflict = $res[1]
            Log "커밋 생성 $c (base $base, 시도 $i, 충돌=$conflict)"
            if ($conflict) { break }
            $o = G push origin "$c`:refs/heads/main"
            Log "push main exit=$script:GitExit $o"
            if ($script:GitExit -eq 0) { $pushed = 'main' }
        }
        if (-not $pushed) {
            $br = "claude/learn-$Date"
            G ls-remote --exit-code --heads origin $br | Out-Null
            if ($script:GitExit -eq 0) { $br = "$br-$(Get-Date -Format HHmm)" }
            $o = G push origin "$c`:refs/heads/$br"
            Log "main에 못 올림 -> 브랜치 $br push exit=$script:GitExit $o"
            if ($script:GitExit -eq 0) { $pushed = $br } else { $exitCode = 1 }
        }
        # --- 6. 로컬 작업 폴더 맞추기 ---
        if ($pushed -eq 'main') {
            G fetch origin | Out-Null
            G merge-base --is-ancestor HEAD origin/main | Out-Null
            if ($script:GitExit -eq 0) {
                # 추적 안 된 같은 파일이 있으면 ff가 막히므로 잠시 옮겼다가 ff 뒤 지운다.
                $bk = Join-Path $Root "temp\daily_learn\$Date`_sync_backup"
                foreach ($f in $files) {
                    $dst = Join-Path $bk ($f -replace '/', '\'); New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
                    Move-Item -Force (Join-Path $Root ($f -replace '/', '\')) $dst
                }
                $o = G merge --ff-only origin/main
                Log "로컬 ff exit=$script:GitExit $o"
                if ($script:GitExit -eq 0) {
                    Remove-Item -Recurse -Force $bk
                } else {
                    foreach ($f in $files) { Move-Item -Force (Join-Path $bk ($f -replace '/', '\')) (Join-Path $Root ($f -replace '/', '\')) }
                    Remove-Item -Recurse -Force $bk
                    Log "경고: 로컬 ff 실패 -> 파일은 추적 안 된 채로 남김(다음 pull 전에 지워야 함: $($files -join ', '))"
                }
            } else {
                Log "경고: 로컬 main이 원격과 갈라짐 -> 파일은 추적 안 된 채로 남김(오케스트레이터가 pull 전에 지울 것: $($files -join ', '))"
            }
        } elseif ($pushed) {
            Log "브랜치 $pushed 에 올림 -> 오케스트레이터가 병합. 로컬 파일은 추적 안 된 채로 남김"
        }
    }
}
catch {
    Log "오류: $($_.Exception.Message)"
    $exitCode = 1
}
finally {
    if (Test-Path $Work) { Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue }
    Remove-Item -Force $Lock -ErrorAction SilentlyContinue
    Log "끝 (exit=$exitCode, $([int]((Get-Date) - $Start).TotalMinutes)분)"
}
exit $exitCode
