@echo off
cd /d "%~dp0"
python -m pip install --user pyinstaller edge-tts
python -m PyInstaller --onefile --noconsole --name AssistenteDraft assistente_draft.py
copy /Y config.json dist\
copy /Y regras.json dist\
echo.
echo Pronto! O programa esta na pasta dist (AssistenteDraft.exe + config.json + regras.json).
pause
