@echo off
cd /d "%~dp0"
rem analisa as suas ultimas partidas (o client do LoL precisa estar aberto)
start "" pythonw assistente_draft.py --historico
