@echo off
cd /d "%~dp0"
python -c "import edge_tts" 2>nul || python -m pip install --user --quiet --upgrade edge-tts
python assistente_draft.py --testar-voz
pause
