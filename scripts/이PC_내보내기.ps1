# 이 PC(원래 PC)에서 실행: 다른 PC로 옮길 파일(git에 없는 것)을 한 폴더에 모은다.
# 실행: powershell -ExecutionPolicy Bypass -File scripts\이PC_내보내기.ps1
# 결과: 바탕화면\shorts_이동\ 폴더 → USB나 클라우드 드라이브로 다른 PC에 옮긴다.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dst = Join-Path ([Environment]::GetFolderPath("Desktop")) "shorts_이동"
New-Item -ItemType Directory -Force $dst | Out-Null

# 1) 도구(ffmpeg·ffprobe·yt-dlp)와 비밀값 파일(.env) — 내용은 화면에 출력하지 않음
Copy-Item (Join-Path $root "bin") (Join-Path $dst "bin") -Recurse -Force
if (Test-Path (Join-Path $root ".env")) { Copy-Item (Join-Path $root ".env") (Join-Path $dst ".env") -Force }

# 2) 아직 업로드 안 된 영상(meta.json에 video_id가 없는 폴더)의 final.mp4만, 같은 상대 경로로
$n = 0
Get-ChildItem (Join-Path $root "output") -Directory | ForEach-Object {
    Get-ChildItem $_.FullName -Directory | ForEach-Object {
        $mp4 = Join-Path $_.FullName "final.mp4"; $meta = Join-Path $_.FullName "meta.json"
        if ((Test-Path $mp4) -and (Test-Path $meta)) {
            $vid = $null
            try { $vid = (Get-Content $meta -Raw -Encoding utf8 | ConvertFrom-Json).youtube.video_id } catch {}
            if (-not $vid) {
                $rel = $_.FullName.Substring($root.Length + 1)
                New-Item -ItemType Directory -Force (Join-Path $dst $rel) | Out-Null
                Copy-Item $mp4 (Join-Path $dst "$rel\final.mp4") -Force
                $n++
            }
        }
    }
}
$size = "{0:N0} MB" -f ((Get-ChildItem $dst -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "완료: $dst  (미업로드 영상 $n 편 + bin + .env, 합계 $size)"
