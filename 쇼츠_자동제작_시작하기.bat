@echo off
chcp 65001 > nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONPATH=src
echo ========================================================
echo   🎬 유튜브 쇼츠 자동제작 스튜디오를 시작합니다...
echo   (잠시 후 인터넷 창으로 대시보드 화면이 자동으로 열립니다)
echo ========================================================
"C:\Users\korea\AppData\Local\Programs\Python\Python312\python.exe" -m streamlit run src/dashboard.py --server.port 8501 --server.headless false
pause
