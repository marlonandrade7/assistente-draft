# Como atualizar o regras.json a cada patch

1. Ver o patch mais recente do LoL nas notas oficiais (leagueoflegends.com, "Patch 26.X Notes").
2. Comparar com o campo `patch` do `regras.json`. Se for o mesmo, não mudar nada.
3. Se for novo: ler as mudanças de ADCs, suportes e itens e ajustar com cuidado:
   - `matchups`: só mexer quando uma mudança altera claramente uma lane (buff/nerf forte de alcance, dano cedo, mobilidade). Manter a tabela consistente: se A ganha de B, B perde para A.
   - `perfis`: dica e tags de campeões que mudaram de identidade.
   - `grupos`: incluir campeões novos ou reworks nos grupos certos.
   - `builds`: trocar nomes de itens que mudaram ou foram removidos.
   - `meta`: nota de 1 a 5 de cada ADC no patch (5 = S, 4 = A, 3 = B, 2 = C, 1 = D). Fazer pelo consenso de 3+ tier lists
     do patch (Emerald+, Solo/Duo), dando mais peso a taxa de vitória do que a taxa de escolha ou de ban.
     Atualizar também `meta._patch`. Isso vale toda semana, mesmo que o patch só mude números.
4. Atualizar `versao` (data AAAA-MM-DD, sempre maior que a anterior) e `patch`, e registrar o resumo em `HISTORICO.md`.
5. Conferir que o JSON é válido (`python -m json.tool regras.json`) antes do commit.
