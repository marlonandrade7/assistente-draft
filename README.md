# Assistente de Draft — ADC (bot lane)

Programa que acompanha a seleção de campeões do LoL e sugere o melhor ADC pro jogo, com voz e janelinha flutuante.
Lê só a API local do client (picks e bans), nunca nomes de jogadores.

- `assistente_draft.py`: o programa (Python, só biblioteca padrão)
- `ao_vivo.py`: leitura ao vivo (runas, feitiços e itens dos inimigos) pela API oficial do jogo
- `coach.py`: o coach pós-partida (resumo, o que manter e o que melhorar)
- `regras.json`: matchups, grupos de campeões, leitura de bans e dicas de build. **O programa baixa a versão nova daqui sozinho ao abrir.**
- `config.json`: pool, favoritos, apelidos e voz
- `iniciar.bat`, `testar_simulacao.bat`, `gerar_exe.bat`: atalhos pra Windows

Como usar: veja `LEIA-ME.txt`. Como as regras são atualizadas a cada patch: veja `ATUALIZACAO.md`.
