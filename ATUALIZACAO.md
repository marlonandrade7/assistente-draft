# Como atualizar o regras.json a cada patch

1. Ver o patch mais recente do LoL nas notas oficiais (leagueoflegends.com, "Patch 26.X Notes").
2. Comparar com o campo `patch` do `regras.json`. Se for o mesmo, não mudar nada.
3. Se for novo: ler as mudanças de ADCs, suportes e itens e ajustar com cuidado:
   - `matchups`: só mexer quando uma mudança altera claramente uma lane (buff/nerf forte de alcance, dano cedo, mobilidade). Manter a tabela consistente: se A ganha de B, B perde para A.
   - `perfis`: dica e tags de campeões que mudaram de identidade.
   - `grupos`: incluir campeões novos ou reworks nos grupos certos.
   - `builds`: trocar nomes de itens que mudaram ou foram removidos.
   - `contra`: dicas de como jogar contra cada campeão (`lane`, `forte`, `chave`, `com`) e o `_meu_kit` de cada ADC.
     Só mexer quando a habilidade citada mudou de verdade (rework, efeito novo ou removido); campeão novo de bot ou
     suporte ganha uma entrada. Textos curtos: são falados pela voz.
   - `meta`: nota de 1 a 5 de cada ADC no patch (5 = S, 4 = A, 3 = B, 2 = C, 1 = D). Fazer pelo consenso de 3+ tier lists
     do patch (Emerald+, Solo/Duo), dando mais peso a taxa de vitória do que a taxa de escolha ou de ban.
     Atualizar também `meta._patch`. Isso vale toda semana, mesmo que o patch só mude números.
   - `nucleo`: núcleo de build de cada ADC (código do item, na ordem), com `alternativo` e `alt_quando`
     (na_frente, atras, poucos_tanques, muitos_tanques). Conferir com as builds mais usadas do patch (Emerald+)
     e trocar itens que saíram do meta. Use sempre o código do item (ex.: 3153 = Lâmina do Rei Destruído).
     Fonte: página de build de cada campeão no OP.GG (op.gg/lol/champions/<nome>/build/adc), "core builds":
     a mais usada vira o `padrao`; a 2ª mais usada vira o `alternativo` com o `alt_quando` que fizer sentido.
     Código de item desconhecido: procure "<nome do item> item ID" (metabot.gg ou u.gg mostram o ID).
   - `meta_aram`: nota de 1 a 5 de cada campeão no ARAM normal (toda semana, como o `meta`): combinar a taxa de
     vitória de 2+ fontes de ARAM do patch (ex.: aram.zone e mobatrainer.com/lol/aram-tier-list), comparando cada
     campeão com a mediana da fonte. Atualizar também `meta_aram._patch`.
   - `runas`: páginas de runa de cada ADC do pool (Caitlyn, Vayne, Twitch, Kai'Sa, Ashe): 2-3 páginas por campeão
     pelas mais usadas do patch (Emerald+), com o código de cada runa (4 da principal, 2 da secundária, 3 fragmentos),
     o `quando` (padrao, lane_forte, seguro, anti_tanque, burst) e a taxa de vitória em `wr` (número, ex.: 52.3).
     As 2 da secundária têm que ser de linhas diferentes da árvore. Fonte: página de runas do campeão no OP.GG.
     Atualizar também `runas._patch`.
4. Atualizar `versao` (data AAAA-MM-DD, sempre maior que a anterior) e `patch`, e registrar o resumo em `HISTORICO.md`.
5. Conferir que o JSON é válido (`python -m json.tool regras.json`) antes do commit.
