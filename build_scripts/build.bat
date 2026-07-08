@echo off
rem === 号証スタンプ ビルドスクリプト(Windows) ===
rem 前提: Python 3.11+ がインストール済み
cd /d %~dp0\..
python -m venv .venv
call .venv\Scripts\activate
pip install -r requirements.txt
pyinstaller goshostamp.spec --noconfirm
echo.
echo dist\GoshoStamp.exe が生成されました。
echo 次に Inno Setup で build_scripts\installer.iss をコンパイルしてください。
pause
