@echo off
cd /d "%~dp0"
rem voz neural (mais natural): instala o edge-tts na primeira vez, se ainda nao tiver
python -c "import edge_tts" 2>nul || python -m pip install --user --quiet --upgrade edge-tts
start "" pythonw assistente_draft.py --simular
