@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [NOVA AK] اغلاق أي خادم قديم على المنفذ 8767...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0kill_port.ps1"
where python >nul 2>&1
if errorlevel 1 (
  echo [خطأ] Python غير موجود. ثبّت Python 3.10+ وأضفه إلى PATH.
  pause
  exit /b 1
)
python -c "import llama_cpp" >nul 2>&1
if errorlevel 1 (
  echo [NOVA AK] مكتبة llama-cpp-python غير موجودة. جاري التثبيت...
  python -m pip install --upgrade pip
  python -m pip install llama-cpp-python
  if errorlevel 1 (
    echo [خطأ] فشل تثبيت llama-cpp-python. ثبّته يدوياً: pip install llama-cpp-python
    pause
    exit /b 1
  )
)
start "" "http://127.0.0.1:8767/"
echo [NOVA AK] تشغيل عقل التفكير... افتح المتصفح على http://127.0.0.1:8767
python server.py
echo [NOVA AK] توقف الخادم.
pause
