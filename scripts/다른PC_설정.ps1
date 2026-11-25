# 다른 PC에서 실행: shorts_auto 저장소 안에서 실행한다(git clone 뒤).
# 실행: powershell -ExecutionPolicy Bypass -File scripts\다른PC_설정.ps1 -From "D:\shorts_이동"
#   -From : 원래 PC에서 '이PC_내보내기.ps1'로 만든 폴더(USB·클라우드 경로)
# 필요: Python 3.12, Git, Chrome이 미리 설치돼 있어야 한다.
param([string]$From = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# 1) 최신 받기
git pull --ff-only

# 2) 원래 PC에서 가져온 파일 붙이기(bin, .env, 미업로드 final.mp4) — 같은 상대 경로로
#    -From 에 GitHub 릴리스(move-20261125)에서 받은 .tar 파일을 줘도 된다(.env는 들어 있지 않음)
if ($From -and $From.ToLower().EndsWith(".tar")) {
    if (-not (Test-Path $From)) { throw "파일 없음: $From" }
    tar -xf $From -C $root
    Write-Host "릴리스 파일 풀기 완료 (.env는 따로 만들어야 함)"
    $From = ""
}
if ($From) {
    if (-not (Test-Path $From)) { throw "폴더 없음: $From" }
    Copy-Item (Join-Path $From "*") $root -Recurse -Force
    if (Test-Path (Join-Path $From ".env")) { Copy-Item (Join-Path $From ".env") (Join-Path $root ".env") -Force }
    Write-Host "가져온 파일 붙이기 완료"
}

# 3) 파이썬 패키지(원래 PC와 같은 버전)
python -m pip install edge-tts==7.3.1 faster-whisper==1.2.1 numpy==2.5.4 opencv-python==5.0.0.93 pillow==13.0.0 requests==2.34.2
# 업로드용 가상환경(.venv) + playwright
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install playwright==1.65.2

# 4) 점검
$ok = @{
    "bin\ffmpeg.exe" = Test-Path "bin\ffmpeg.exe"
    "bin\yt-dlp.exe" = Test-Path "bin\yt-dlp.exe"
    ".env"           = Test-Path ".env"
    ".venv"          = Test-Path ".venv\Scripts\python.exe"
}
$ok.GetEnumerator() | ForEach-Object { Write-Host ("{0,-16} {1}" -f $_.Key, $(if ($_.Value) { "있음" } else { "없음 - 확인 필요" })) }
Write-Host ""
Write-Host "다음: 업로드 로그인 - 아래 명령으로 업로드용 Chrome을 열고 구글 로그인을 직접 한다(한 번만)."
Write-Host '  & "C:\Program Files\Google\Chrome\Application\chrome.exe" --user-data-dir="$HOME\Desktop\shorts_auto\.browser" --remote-debugging-port=9222 https://studio.youtube.com'
Write-Host "그다음: claude 실행 후 'docs/handoff/다른PC_이어하기.md 읽고 이어서 해줘'"
