# -*- coding: utf-8 -*-
"""
Coach pós-partida do Assistente de Draft.
Lê as estatísticas e a linha do tempo da partida pelo client (depois que ela acaba),
compara com referências de ADC e com o seu próprio histórico, e monta um resumo:
o que continuar fazendo e o que melhorar. Nunca lê nem guarda nome de jogador.
"""
import json
import os
import time

# referências pra ADC (ranqueada, elo médio). Dá pra ajustar no regras.json -> "coach"
PADRAO = {
    "cs_min": {"otimo": 8.0, "bom": 7.0, "baixo": 6.0},
    "cs10": {"otimo": 80, "bom": 70, "baixo": 60},
    "mortes": {"otimo": 3, "alto": 7},
    "kp": {"bom": 0.55, "baixo": 0.40},
    "dano_time": {"otimo": 0.28, "baixo": 0.20},
    "visao_min": {"bom": 0.7, "baixo": 0.4},
    "mortes_cedo_alto": 3,
}

ITENS_PADRAO = {
    "anticura": ["Lembrete Mortal", "Mortal Reminder", "Chamado do Carrasco", "Executioner's Calling",
                 "Morellonomicon", "Orbe do Oblívio", "Oblivion Orb", "Chempunk", "Quimiopunk",
                 "Thornmail", "Armadura de Espinhos", "Bramble Vest", "Colete de Espinhos"],
    "penetracao": ["Dominik", "Last Whisper", "Último Sussurro", "Cajado do Vazio", "Void Staff",
                   "Lâmina do Rei Destruído", "Blade of The Ruined King", "Kraken", "Rompe-céu",
                   "Tormento de Liandry", "Liandry"],
    "defensivo": ["Anjo Guardião", "Guardian Angel", "Arco-escudo Imortal", "Immortal Shieldbow",
                  "Ampulheta de Zhonya", "Zhonya", "Cimitarra Mercurial", "Mercurial Scimitar",
                  "Presa de Malmortius", "Maw of Malmortius", "Véu da Banshee", "Banshee",
                  "Fim da Razão", "Wit's End", "Dança da Morte", "Death's Dance"],
    "resist_magica": ["Presa de Malmortius", "Maw of Malmortius", "Cimitarra Mercurial", "Mercurial Scimitar",
                      "Véu da Banshee", "Banshee", "Fim da Razão", "Wit's End", "Passos de Mercúrio",
                      "Mercury's Treads"],
    "armadura": ["Botas Galvanizadas", "Plated Steelcaps", "Anjo Guardião", "Guardian Angel",
                 "Ampulheta de Zhonya", "Zhonya", "Dança da Morte", "Death's Dance", "Randuin"],
}
# condição do draft -> categoria de item que respondia a ela
COND_ITEM = {"cura": "anticura", "tanque": "penetracao", "mergulho": "defensivo",
             "ap": "resist_magica", "ad": "armadura", "cc": "resist_magica"}
COND_TEXTO = {"cura": "anti-cura", "tanque": "penetração", "mergulho": "item defensivo (Anjo/Arco-escudo/Zhonya)",
              "ap": "resistência mágica", "ad": "armadura", "cc": "Passos de Mercúrio / Cimitarra"}
FEITICOS = {21: "Barreira", 7: "Curar", 4: "Flash", 1: "Purificar", 3: "Exaustão", 6: "Fantasma",
            14: "Incendiar", 12: "Teleporte", 32: "Teleporte"}
FILAS_SR = {400, 420, 430, 440, 480, 490, 700}  # filas de Summoner's Rift que entram na análise do histórico
FILAS = {400:"Normal alternada", 420: "Ranqueada Solo/Duo", 430: "Normal às cegas", 440: "Ranqueada Flex",
         480: "Swiftplay", 490: "Partida rápida"}


def _n(s):
    import unicodedata, re
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def numeros_br(texto):
    """1.59 -> 1,59 e 21,000 -> 21.000 (jeito brasileiro, na tela e na voz)."""
    import re
    texto = re.sub(r"(\d)\.(\d{1,2})(?!\d)", r"\1,\2", texto)
    antes = None
    while antes != texto:
        antes = texto
        texto = re.sub(r"(\d),(\d{3})(?!\d)", r"\1.\2", texto)
    return texto


def para_fala(texto):
    """Deixa o texto do relatório bom de ouvir: tira emoji, explica abreviações."""
    import re
    t = re.sub(r"[^\w\s.,;:!?%()/+\-'ºª×–—]", "", texto)
    t = re.sub(r"(\d+)/(\d+)/(\d+)", r"\1 abates, \2 mortes e \3 assistências", t)
    t = t.replace("CS/min", "CS por minuto").replace("/min", " por minuto").replace("2+", "dois ou mais")
    t = re.sub(r"(\d) min\b", r"\1 minutos", t)
    t = t.replace("KDA", "K D A").replace(" — ", ". ").replace("—", ",").replace("×", " a ")
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- normalização dos dados
def normalizar_historico(jogo, puuid):
    """Formato do /lol-match-history/v1/games/{id} -> lista de jogadores + meu id."""
    meu_pid = None
    for ident in jogo.get("participantIdentities", []):
        if puuid and (ident.get("player") or {}).get("puuid") == puuid:
            meu_pid = ident.get("participantId")
    jogadores = []
    for p in jogo.get("participants", []):
        s = p.get("stats", {})
        tl = p.get("timeline", {})
        jogadores.append({
            "pid": p.get("participantId"), "time": p.get("teamId"), "champ": p.get("championId"),
            "vitoria": bool(s.get("win")), "k": s.get("kills", 0), "d": s.get("deaths", 0),
            "a": s.get("assists", 0),
            "cs": s.get("totalMinionsKilled", 0) + s.get("neutralMinionsKilled", 0),
            "ouro": s.get("goldEarned", 0), "dano": s.get("totalDamageDealtToChampions", 0),
            "dano_recebido": s.get("totalDamageTaken", 0), "visao": s.get("visionScore", 0),
            "sentinelas": s.get("wardsPlaced", 0), "sentinelas_mortas": s.get("wardsKilled", 0),
            "controle": s.get("visionWardsBoughtInGame", 0),
            "dano_torre": s.get("damageDealtToTurrets", 0),
            "itens": [s.get(f"item{i}", 0) for i in range(7)],
            "feiticos": [p.get("spell1Id"), p.get("spell2Id")],
            "lane": tl.get("lane", ""), "funcao": tl.get("role", ""),
        })
    return {"id": jogo.get("gameId"), "duracao": jogo.get("gameDuration", 0), "fila": jogo.get("queueId"),
            "jogadores": jogadores, "meu_pid": meu_pid}


def normalizar_eog(eog):
    """Formato do /lol-end-of-game/v1/eog-stats-block (sem linha do tempo)."""
    jogadores, meu_pid, pid = [], None, 0
    local = eog.get("localPlayer") or {}
    for t in eog.get("teams", []):
        for pl in t.get("players", []):
            pid += 1
            s = pl.get("stats", {})
            if pl.get("puuid") and pl.get("puuid") == local.get("puuid"):
                meu_pid = pid
            elif not local.get("puuid") and pl.get("championId") == local.get("championId"):
                meu_pid = pid
            jogadores.append({
                "pid": pid, "time": t.get("teamId"), "champ": pl.get("championId"),
                "vitoria": bool(t.get("isWinningTeam")), "k": s.get("CHAMPIONS_KILLED", 0),
                "d": s.get("NUM_DEATHS", 0), "a": s.get("ASSISTS", 0),
                "cs": s.get("MINIONS_KILLED", 0) + s.get("NEUTRAL_MINIONS_KILLED", 0),
                "ouro": s.get("GOLD_EARNED", 0), "dano": s.get("TOTAL_DAMAGE_DEALT_TO_CHAMPIONS", 0),
                "dano_recebido": s.get("TOTAL_DAMAGE_TAKEN", 0), "visao": s.get("VISION_SCORE", 0),
                "sentinelas": s.get("WARD_PLACED", 0), "sentinelas_mortas": s.get("WARD_KILLED", 0),
                "controle": s.get("VISION_WARDS_BOUGHT_IN_GAME", 0),
                "dano_torre": s.get("TOTAL_DAMAGE_DEALT_TO_BUILDINGS", 0),
                "itens": pl.get("items", []), "feiticos": [pl.get("spell1Id"), pl.get("spell2Id")],
                "lane": "", "funcao": "",
            })
    return {"id": eog.get("gameId"), "duracao": eog.get("gameLength", 0), "fila": eog.get("queueId"),
            "jogadores": jogadores, "meu_pid": meu_pid}


# ---------------------------------------------------------------- análise
class Coach:
    def __init__(self, regras, pasta, analise):
        self.ref = dict(PADRAO, **(regras.get("coach", {}).get("referencias", {})))
        itens = regras.get("coach", {}).get("itens", ITENS_PADRAO)
        self.itens_cat = {c: [_n(x) for x in lst] for c, lst in itens.items()}
        self.pasta = pasta
        self.analise = analise  # pra nomes/infos de campeão e matchups
        self.arq_hist = os.path.join(pasta, "historico_partidas.json")

    # --- histórico local (só números e campeões)
    def historico(self):
        try:
            with open(self.arq_hist, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []

    def _salvar_hist(self, reg):
        h = self.historico()
        if any(x.get("id") == reg["id"] for x in h):
            return
        h.append(reg)
        with open(self.arq_hist, "w", encoding="utf-8") as f:
            json.dump(h[-300:], f, ensure_ascii=False, indent=1)

    def _cat_item(self, nome):
        n = _n(nome)
        return {c for c, lst in self.itens_cat.items() if any(x and x in n for x in lst)}

    def _oponente(self, jg, eu):
        inimigos = [p for p in jg["jogadores"] if p["time"] != eu["time"]]
        if eu["lane"] in ("TOP", "MIDDLE", "JUNGLE"):  # outra rota: oponente direto
            return next((p for p in inimigos if p["lane"] == eu["lane"]), None)
        if eu["funcao"] == "DUO_SUPPORT":
            return next((p for p in inimigos if p["funcao"] == "DUO_SUPPORT"), None)
        for p in inimigos:
            if p["lane"] == "BOTTOM" and p["funcao"] in ("DUO_CARRY", "CARRY"):
                return p
        for p in inimigos:
            if self.analise.info(p["champ"])["chave"] in self.analise.match:
                return p
        return None

    def _frame(self, timeline, minuto):
        frames = (timeline or {}).get("frames", [])
        if len(frames) > minuto:
            return frames[minuto].get("participantFrames", {})
        return None

    def analisar(self, jg, timeline=None, draft=None, nomes_itens=None, quando=None):
        """jg: partida normalizada. draft: {"conds": {...}, "sugerido": chave, "campeao": chave}.
        quando: data da partida (AAAA-MM-DD HH:MM), pra quem analisa o histórico depois."""
        draft = draft or {}
        nomes_itens = nomes_itens or {}
        eu = next((p for p in jg["jogadores"] if p["pid"] == jg["meu_pid"]), None)
        if not eu:
            return None
        minutos = max(jg["duracao"] / 60.0, 1)
        if jg["duracao"] < 300:
            return {"titulo": "Partida curta (remake)", "secoes": [], "fala": None, "registro": None}
        info = self.analise.info(eu["champ"])
        meu_nome = self.analise.nome(info["chave"])
        time_meu = [p for p in jg["jogadores"] if p["time"] == eu["time"]]
        abates_time = sum(p["k"] for p in time_meu) or 1
        dano_time = sum(p["dano"] for p in time_meu) or 1
        kp = (eu["k"] + eu["a"]) / abates_time
        parte_dano = eu["dano"] / dano_time
        cs_min = eu["cs"] / minutos
        visao_min = eu["visao"] / minutos
        kda = (eu["k"] + eu["a"]) / max(eu["d"], 1)
        opo = self._oponente(jg, eu)
        R = self.ref
        bom, ruim = [], []  # (peso, texto)
        # rota jogada: as referências são de ADC; em outra rota algumas não fazem sentido
        rota = ("suporte" if eu["funcao"] == "DUO_SUPPORT" else
                {"TOP": "topo", "MIDDLE": "meio", "JUNGLE": "selva"}.get(eu["lane"], "atirador"))
        de_adc = rota == "atirador"
        conta_farm = rota in ("atirador", "topo", "meio")
        conta_dano = rota != "suporte"

        # farm
        if not conta_farm:
            pass
        elif cs_min >= R["cs_min"]["otimo"]:
            bom.append((3, f"Farm excelente: {cs_min:.1f} CS/min."))
        elif cs_min >= R["cs_min"]["bom"]:
            bom.append((2, f"Farm bom: {cs_min:.1f} CS/min."))
        elif cs_min < R["cs_min"]["baixo"]:
            ruim.append((3, f"Farm baixo: {cs_min:.1f} CS/min (meta é 7+). No meio do jogo, "
                            "pegue as waves do lado antes de ir pra luta e volte pra base depois de farmar."))
        # linha do tempo: CS@10, diferença pro oponente, mortes cedo
        cs10 = dif_cs10 = dif_ouro15 = None
        f10, f15 = self._frame(timeline, 10), self._frame(timeline, 15)
        if f10 and conta_farm:
            me10 = f10.get(str(eu["pid"]), {})
            cs10 = me10.get("minionsKilled", 0) + me10.get("jungleMinionsKilled", 0)
            if opo:
                op10 = f10.get(str(opo["pid"]), {})
                dif_cs10 = cs10 - (op10.get("minionsKilled", 0) + op10.get("jungleMinionsKilled", 0))
            if cs10 >= R["cs10"]["otimo"]:
                bom.append((2, f"Lane muito bem farmada: {cs10} CS aos 10 min."))
            elif cs10 < R["cs10"]["baixo"]:
                ruim.append((2, f"Só {cs10} CS aos 10 min (meta: 70+). Treine last hit sob torre e não perca wave pra trocar."))
        if f15 and opo:
            dif_ouro15 = (f15.get(str(eu["pid"]), {}).get("totalGold", 0)
                          - f15.get(str(opo["pid"]), {}).get("totalGold", 0))
        opo_nome = self.analise.info(opo["champ"])["nome"] if opo else None
        if opo and dif_ouro15 is not None:
            if dif_ouro15 >= 800:
                bom.append((3, f"Ganhou a lane: +{dif_ouro15} de ouro sobre o {opo_nome} aos 15 min."))
            elif dif_ouro15 <= -800:
                ruim.append((3, f"Perdeu a lane: {dif_ouro15} de ouro contra o {opo_nome} aos 15 min."))
        elif opo and dif_cs10 is not None and abs(dif_cs10) >= 15:
            (bom if dif_cs10 > 0 else ruim).append((2, f"{'+' if dif_cs10 > 0 else ''}{dif_cs10} CS contra o {opo_nome} aos 10 min."))

        mortes_cedo = gank = 0
        if timeline:
            for fr in timeline.get("frames", []):
                for ev in fr.get("events", []):
                    if ev.get("type") == "CHAMPION_KILL" and ev.get("victimId") == eu["pid"] \
                            and ev.get("timestamp", 0) <= 15 * 60000:
                        mortes_cedo += 1
                        if len(ev.get("assistingParticipantIds") or []) >= 1:
                            gank += 1
        if mortes_cedo >= R["mortes_cedo_alto"]:
            txt = f"{mortes_cedo} mortes antes dos 15 min"
            if gank >= 2:
                txt += f", {gank} delas com 2+ inimigos (gank/roam). Olhe o mapa a cada wave, ward no rio e recue quando o jungle deles sumir."
            else:
                txt += ". Trocas ruins no 2x2: respeite os níveis de poder (2, 3 e 6) e o pico do adversário."
            ruim.append((4, txt))
        # mortes no geral
        if eu["d"] <= R["mortes"]["otimo"] and minutos >= 20:
            bom.append((3, f"Morreu pouco ({eu['d']}x): posicionamento seguro."))
        elif eu["d"] >= R["mortes"]["alto"]:
            ruim.append((3, f"Morreu {eu['d']}x. ADC morto não dá dano: lute atrás da sua frontline e "
                            "guarde o flash pra quem pular em você."))
        # participação e dano
        if kp >= R["kp"]["bom"]:
            bom.append((2, f"Participou de {kp:.0%} dos abates do time."))
        elif kp < R["kp"]["baixo"] and minutos >= 20:
            ruim.append((2, f"Participação baixa nos abates ({kp:.0%}). Acompanhe o time nos objetivos (dragão, Arauto, Barão)."))
        if not conta_dano:
            pass
        elif parte_dano >= R["dano_time"]["otimo"]:
            bom.append((3, f"Carregou no dano: {parte_dano:.0%} do dano do time em campeões."))
        elif parte_dano < R["dano_time"]["baixo"]:
            ruim.append((3, f"Dano baixo ({parte_dano:.0%} do time). Procure bater no alvo mais perto, com segurança, nas lutas."))
        # visão
        if visao_min >= R["visao_min"]["bom"]:
            bom.append((1, f"Boa visão ({eu['visao']} de placar de visão)."))
        elif visao_min < R["visao_min"]["baixo"]:
            dica = "Use o trinket sempre que estiver pronto"
            if eu["controle"] == 0:
                dica += " e compre pelo menos 1 sentinela de controle por back"
            ruim.append((1, f"Visão baixa ({eu['visao']}). {dica}."))
        # torres
        if eu["dano_torre"] >= 4000 and minutos >= 20:
            bom.append((1, f"Boa pressão em torre ({eu['dano_torre']} de dano em estruturas)."))

        # dano: estar nas lutas x bater nas lutas (responde ao "falta bater mais")
        outros = [p for p in time_meu if p["pid"] != eu["pid"]]
        ranking_dano = sorted(time_meu, key=lambda p: -p["dano"])
        pos_dano = ranking_dano.index(eu) + 1
        dano_min = eu["dano"] / minutos
        dano_ouro = eu["dano"] / max(eu["ouro"], 1)
        med_dano_ouro = sum(p["dano"] / max(p["ouro"], 1) for p in outros) / max(len(outros), 1)
        dano_luta = eu["dano"] / max(eu["k"] + eu["a"], 1)
        med_dano_luta = sum(p["dano"] / max(p["k"] + p["a"], 1) for p in outros) / max(len(outros), 1)
        leitura_dano = []
        if kp < R["kp"]["baixo"] and dano_luta >= med_dano_luta:
            leitura_dano.append(f"Quando você estava na luta, bateu bem ({dano_luta:,.0f} de dano por abate/assistência, "
                                f"média do time {med_dano_luta:,.0f}). O que pesou foi estar em poucas lutas "
                                f"({kp:.0%} dos abates): o time sente isso como 'falta dano'.")
        elif dano_luta < med_dano_luta * 0.8:
            leitura_dano.append(f"Nas lutas o dano saiu baixo ({dano_luta:,.0f} por abate/assistência, média do time "
                                f"{med_dano_luta:,.0f}). Fique no alcance máximo batendo no alvo mais perto, sem parar "
                                "de atacar pra fugir cedo demais.")
        if not conta_dano:
            leitura_dano = []
        elif dano_ouro < med_dano_ouro * 0.8:
            leitura_dano.append(f"Seu ouro virou pouco dano ({dano_ouro:.2f} de dano por ouro, time {med_dano_ouro:.2f}). "
                                "Itens fechados mais cedo e menos tempo farmando sozinho durante as lutas ajudam.")
        elif dano_ouro >= med_dano_ouro * 1.15:
            bom.append((2, f"Aproveitou bem o ouro: {dano_ouro:.2f} de dano por ouro (time {med_dano_ouro:.2f})."))
        if pos_dano == 1 and parte_dano >= R["dano_time"]["baixo"]:
            bom.append((2, f"Maior dano do time ({eu['dano']:,})."))
        elif pos_dano >= 4 and de_adc:
            ruim.append((2, f"Só o {pos_dano}º maior dano do time. ADC precisa estar entre os 2 primeiros."))

        # itens x dicas do draft
        conds = draft.get("conds") or {}
        cats = set()
        for iid in eu["itens"]:
            if iid:
                cats |= self._cat_item(nomes_itens.get(iid, ""))
        if nomes_itens and minutos >= 27:  # item de situação é 3º/4º item: só cobra em jogo longo
            for cond, motivo in conds.items():
                cat = COND_ITEM.get(cond)
                if not cat:
                    continue
                if cat in cats:
                    bom.append((2, f"Build certa: comprou {COND_TEXTO[cond]}, {motivo}."))
                else:
                    ruim.append((2, f"Faltou {COND_TEXTO[cond]} depois dos itens de dano: {motivo}."))
        if "mergulho" in conds and 7 in eu["feiticos"] and 21 not in eu["feiticos"]:
            ruim.append((1, "Contra tanto assassino, Barreira costuma ser melhor que Curar."))

        # o pick
        sug = draft.get("sugerido")
        if sug and sug != info["chave"]:
            ruim.append((0.5, f"O assistente sugeria {self.analise.nome(sug)}; você foi de {meu_nome}."))

        # histórico e tendência
        hist = self.historico()
        reg = {"id": jg["id"], "data": quando or time.strftime("%Y-%m-%d %H:%M"), "campeao": info["chave"],
               "vitoria": eu["vitoria"], "k": eu["k"], "d": eu["d"], "a": eu["a"],
               "cs_min": round(cs_min, 2), "cs10": cs10, "kp": round(kp, 3),
               "dano_time": round(parte_dano, 3), "visao_min": round(visao_min, 2),
               "minutos": round(minutos, 1), "oponente": opo and self.analise.info(opo["champ"])["chave"],
               "rota": rota, "fila": jg.get("fila"), "mortes_cedo": mortes_cedo if timeline else None,
               "dif_ouro15": dif_ouro15, "dif_cs10": dif_cs10, "pos_dano": pos_dano}
        tendencia = []
        ult = [h for h in hist if h.get("id") != jg["id"]][-10:]
        if len(ult) >= 3:
            med = lambda k: sum(h[k] for h in ult if h.get(k) is not None) / max(1, sum(1 for h in ult if h.get(k) is not None))
            for chave, rotulo, fmt in (("cs_min", "CS/min", "{:.1f}"), ("dano_time", "parte do dano", "{:.0%}")):
                m = med(chave)
                if m and reg[chave] >= m * 1.1:
                    tendencia.append(f"{rotulo} acima da sua média recente ({fmt.format(reg[chave])} vs {fmt.format(m)}).")
                elif m and reg[chave] <= m * 0.9:
                    tendencia.append(f"{rotulo} abaixo da sua média recente ({fmt.format(reg[chave])} vs {fmt.format(m)}).")
            vit = sum(1 for h in ult if h["vitoria"])
            tendencia.append(f"Últimas {len(ult)} antes desta: {vit}V {len(ult) - vit}D.")
        com_champ = [h for h in hist if h.get("campeao") == info["chave"] and h.get("id") != jg["id"]] + [reg]
        if len(com_champ) >= 3:
            v = sum(1 for h in com_champ if h["vitoria"])
            tendencia.append(f"Com {meu_nome}: {v}V {len(com_champ) - v}D no seu histórico.")
        self._salvar_hist(reg)

        # nota (só pra dar um norte)
        pontos = sum(p for p, _ in bom) - sum(p for p, _ in ruim) + (1.5 if eu["vitoria"] else 0)
        nota = "S" if pontos >= 9 else "A" if pontos >= 5 else "B" if pontos >= 1 else "C" if pontos >= -4 else "D"
        bom.sort(key=lambda x: -x[0])
        ruim.sort(key=lambda x: -x[0])
        res = "Vitória" if eu["vitoria"] else "Derrota"
        fila = FILAS.get(jg.get("fila"))
        titulo = (f"{res} de {meu_nome} — {eu['k']}/{eu['d']}/{eu['a']} (KDA {kda:.1f}), "
                  f"{int(minutos)} min{' — ' + fila if fila else ''} — nota {nota}")
        secoes = [("Resumo da partida", [titulo] + ([f"Lane contra {opo_nome}."] if opo_nome else [])
                   + ([f"Você jogou de {rota}: farm e dano foram avaliados de acordo com a rota."] if not de_adc else []))]
        if bom:
            secoes.append(("✅ Continue fazendo", [t for _, t in bom[:6]]))
        if ruim:
            secoes.append(("🎯 Pra melhorar", [t for _, t in ruim[:6]]))
        if leitura_dano:
            secoes.append(("🔎 Seu dano", leitura_dano))
        recebido_time = sum(p["dano_recebido"] for p in time_meu) or 1
        numeros = [
            f"Dano em campeões: {eu['dano']:,} ({parte_dano:.0%} do time, {pos_dano}º do time, {dano_min:,.0f}/min).",
            f"Ouro: {eu['ouro']:,} ({eu['ouro'] / minutos:,.0f}/min). CS: {eu['cs']} ({cs_min:.1f}/min)"
            + (f", {cs10} aos 10 min" if cs10 is not None else "")
            + (f" ({'+' if dif_cs10 >= 0 else ''}{dif_cs10} contra o {opo_nome})" if dif_cs10 is not None else "") + ".",
            f"Participação: {kp:.0%} dos abates. Mortes antes dos 15 min: {mortes_cedo}.",
            f"Dano recebido: {eu['dano_recebido']:,} ({eu['dano_recebido'] / recebido_time:.0%} do time).",
            f"Visão: {eu['visao']} ({visao_min:.1f}/min), {eu['sentinelas']} sentinelas colocadas, "
            f"{eu['sentinelas_mortas']} destruídas, {eu['controle']} de controle compradas.",
        ]
        if opo:
            numeros.append(f"{opo_nome}: {opo['k']}/{opo['d']}/{opo['a']}, {opo['dano']:,} de dano, "
                           f"{opo['cs']} CS, {opo['ouro']:,} de ouro.")
        if dif_ouro15 is not None:
            numeros.append(f"Ouro aos 15 min contra o {opo_nome}: {'+' if dif_ouro15 >= 0 else ''}{dif_ouro15}.")
        secoes.append(("📊 Números", numeros))
        if tendencia:
            secoes.append(("📈 Sua evolução", tendencia))
        import re

        def curta(t):
            return re.sub(r"\s*\([^)]*\)", "", t.split(":")[0].split(".")[0]).replace("2+", "dois ou mais").strip()
        def min1(t):
            t = curta(t)
            return t[0].lower() + t[1:] if t else t
        fala = f"{res} de {self.analise.falar_nome(info['chave'])}, nota {nota}."
        b = [min1(t) for _, t in bom[:2]]
        r = [min1(t) for _, t in ruim if not t.startswith("O assistente")][:2]
        if b:
            fala += " Mandou bem: " + " e ".join(b) + "."
        if r:
            fala += " Pra melhorar: " + " e ".join(r) + "."
        secoes = [(t, [numeros_br(l) for l in ls]) for t, ls in secoes]
        return {"titulo": numeros_br(titulo), "secoes": secoes, "fala": fala, "registro": reg}

    # --- histórico de partidas: analisa uma por uma e junta o que se repete
    def analisar_historico(self, fonte, n=20, progresso=None):
        """Puxa suas últimas partidas pelo client (o client guarda ~20), analisa cada uma como o coach
        pós-partida faz e devolve um resumo do que se repete, em palavras claras."""
        try:
            puuid = fonte.puuid()
        except Exception:
            puuid = None
        lista = [g for g in fonte.lista_partidas(n) if g.get("fila") in FILAS_SR]
        lista.sort(key=lambda g: g.get("criada") or 0)  # da mais antiga pra mais nova (a evolução fica certa)
        try:
            nomes_itens = fonte.itens()
        except Exception:
            nomes_itens = {}
        regs = []
        for i, g in enumerate(lista, 1):
            if progresso:
                progresso(i, len(lista))
            try:
                jogo = fonte.partida(g["id"])
                if not jogo:
                    continue
                jg = normalizar_historico(jogo, puuid)
                tl = fonte.linha_do_tempo(g["id"])
                quando = time.strftime("%Y-%m-%d %H:%M", time.localtime(g["criada"] / 1000)) if g.get("criada") else None
                rel = self.analisar(jg, tl, None, nomes_itens, quando=quando)
            except Exception:
                continue
            if rel and rel.get("registro"):
                regs.append(rel["registro"])
        return self.resumo_historico(regs)

    def resumo_historico(self, regs):
        R = self.ref
        if not regs:
            return {"titulo": "Histórico", "secoes": [("Histórico", [
                "Não achei partidas de Summoner's Rift no histórico do client."])], "fala": None}
        adc = [r for r in regs if r.get("rota", "atirador") == "atirador"]
        base = adc if len(adc) >= 5 else regs
        n = len(base)
        vit = [r for r in base if r["vitoria"]]
        der = [r for r in base if not r["vitoria"]]
        nome = self.analise.nome
        secoes = []

        def media(lst, k):
            vals = [r[k] for r in lst if r.get(k) is not None]
            return sum(vals) / len(vals) if vals else None

        # visão geral e campeões
        geral = [f"{n} {'partida' if n == 1 else 'partidas'}{' de atirador' if base is adc else ''} analisada{'' if n == 1 else 's'}: {len(vit)}V {len(der)}D "
                 f"({len(vit) / n:.0%} de vitórias)."]
        por_champ = {}
        for r in base:
            por_champ.setdefault(r["campeao"], []).append(r)
        for ch, lst in sorted(por_champ.items(), key=lambda kv: -len(kv[1])):
            v = sum(1 for r in lst if r["vitoria"])
            kda = sum(r["k"] + r["a"] for r in lst) / max(sum(r["d"] for r in lst), 1)
            geral.append(f"{nome(ch)}: {v}V {len(lst) - v}D, KDA {kda:.1f}, {media(lst, 'cs_min'):.1f} CS/min.")
        secoes.append(("Visão geral", geral))

        # o que muda entre vitória e derrota (é aqui que está o que decide seus jogos)
        comparar = [("d", "mortes por jogo", "{:.1f}", -1), ("mortes_cedo", "mortes antes dos 15 min", "{:.1f}", -1),
                    ("cs_min", "CS/min", "{:.1f}", 1), ("cs10", "CS aos 10 min", "{:.0f}", 1),
                    ("dif_ouro15", "ouro contra o seu oponente aos 15 min", "{:+.0f}", 1),
                    ("kp", "participação nos abates", "{:.0%}", 1), ("dano_time", "parte do dano do time", "{:.0%}", 1)]
        difs = []
        if len(vit) >= 2 and len(der) >= 2:
            linhas = []
            for k, rot, fmt, sentido in comparar:
                mv, md = media(vit, k), media(der, k)
                if mv is None or md is None:
                    continue
                linhas.append(f"{rot[0].upper() + rot[1:]}: {fmt.format(mv)} nas vitórias, {fmt.format(md)} nas derrotas.")
                escala = {"dif_ouro15": 800, "kp": 0.15, "dano_time": 0.06, "cs10": 12, "cs_min": 1.0,
                          "d": 2.5, "mortes_cedo": 1.0}[k]
                difs.append(((mv - md) * sentido / escala, rot, fmt.format(mv), fmt.format(md)))
            secoes.append(("Vitória × derrota", linhas))
        difs.sort(reverse=True)

        # o que se repete (problemas e pontos fortes), contando partida por partida
        def conta(cond):
            return sum(1 for r in base if cond(r))
        problemas = [
            (conta(lambda r: (r.get("mortes_cedo") or 0) >= R["mortes_cedo_alto"]),
             "morreu 3 vezes ou mais antes dos 15 min",
             "Na lane, olhe o mapa a cada wave e recue quando o jungle deles sumir; respeite os níveis 2, 3 e 6 deles."),
            (conta(lambda r: r["d"] >= R["mortes"]["alto"]), f"morreu {R['mortes']['alto']} vezes ou mais",
             "Nas lutas, fique atrás da sua frontline e bata no alvo mais perto; guarde o flash pra quem pular em você."),
            (conta(lambda r: r.get("cs10") is not None and r["cs10"] < R["cs10"]["baixo"]),
             f"ficou abaixo de {R['cs10']['baixo']} CS aos 10 min",
             "Last hit primeiro, troca depois: não perca minion pra trocar e treine farm sob torre."),
            (conta(lambda r: r["cs_min"] < R["cs_min"]["baixo"]), f"ficou abaixo de {R['cs_min']['baixo']:.0f} CS/min",
             "No meio do jogo, pegue a wave do lado antes de ir pra luta e farme o caminho de volta."),
            (conta(lambda r: r.get("dif_ouro15") is not None and r["dif_ouro15"] <= -800), "perdeu a lane (−800 de ouro aos 15)",
             "Nas lanes difíceis, jogue pro farm e pro seu pico de item em vez de trocar."),
            (conta(lambda r: r["kp"] < R["kp"]["baixo"] and r["minutos"] >= 20), "participou de menos de 40% dos abates",
             "Depois da lane, ande com o time pros dragões e Barão; farm sozinho enquanto o time luta custa o jogo."),
            (conta(lambda r: r["dano_time"] < R["dano_time"]["baixo"]), "deu menos de 20% do dano do time",
             "Feche os itens de dano mais cedo e, na luta, fique no alcance máximo batendo sem parar."),
            (conta(lambda r: r["visao_min"] < R["visao_min"]["baixo"]), "teve visão baixa",
             "Use o trinket sempre que estiver pronto e compre 1 sentinela de controle por back."),
        ]
        problemas = [p for p in problemas if p[0] >= max(2, round(n * 0.3))]
        problemas.sort(key=lambda p: -p[0])
        if problemas:
            secoes.append(("🎯 O que mais se repete", [f"Em {c} de {n} partidas você {txt}. {dica}" for c, txt, dica in problemas[:4]]))
        fortes = [
            (conta(lambda r: r["cs_min"] >= R["cs_min"]["bom"]), f"farmou {R['cs_min']['bom']:.0f}+ CS/min"),
            (conta(lambda r: r["d"] <= R["mortes"]["otimo"] and r["minutos"] >= 20), "morreu 3 vezes ou menos"),
            (conta(lambda r: r["dano_time"] >= R["dano_time"]["otimo"]), "carregou no dano (28%+ do time)"),
            (conta(lambda r: r.get("dif_ouro15") is not None and r["dif_ouro15"] >= 800), "ganhou a lane (+800 de ouro aos 15)"),
            (conta(lambda r: r["kp"] >= R["kp"]["bom"]), "participou de 55%+ dos abates"),
        ]
        fortes = [f for f in fortes if f[0] >= max(2, round(n * 0.4))]
        fortes.sort(key=lambda f: -f[0])
        if fortes:
            secoes.append(("✅ Seus pontos fortes", [f"Em {c} de {n} partidas você {txt}." for c, txt in fortes[:3]]))

        # lanes que mais te pegam
        dificeis = {}
        for r in der:
            if r.get("oponente") and (r.get("dif_ouro15") is None or r["dif_ouro15"] <= -300):
                dificeis[r["oponente"]] = dificeis.get(r["oponente"], 0) + 1
        dificeis = [(c, k) for k, c in dificeis.items() if c >= 2]
        if dificeis:
            secoes.append(("Lanes que mais te pegam", [f"Perdeu {c}x contra {nome(k)} saindo atrás da lane." for c, k in
                                                      sorted(dificeis, reverse=True)]))

        # foco: uma coisa só, a que mais separa vitória de derrota ou a que mais se repete
        foco, fala_foco = [], None
        if difs and difs[0][0] >= 1:
            _, rot, mv, md = difs[0]
            foco.append(f"O que mais separa suas vitórias das derrotas é {rot}: {mv} quando você ganha, {md} quando perde.")
        if problemas:
            c, txt, dica = problemas[0]
            foco.append(f"Foco das próximas partidas: {dica}")
            fala_foco = dica.split(";")[0].split(":")[0]
        if foco:
            secoes.insert(1, ("⭐ Foco", foco))

        fala = f"Analisei suas últimas {n} partidas: {len(vit)} vitórias e {len(der)} derrotas."
        if difs and difs[0][0] >= 1:
            fala += f" O que mais decide seus jogos é {difs[0][1]}."
        if problemas:
            fala += f" O que mais se repete: em {problemas[0][0]} de {n} você {problemas[0][1]}."
        if fala_foco:
            fala += f" Foco: {fala_foco[0].lower() + fala_foco[1:]}."
        secoes = [(t, [numeros_br(l) for l in ls]) for t, ls in secoes]
        return {"titulo": f"Suas últimas {n} partidas" if n > 1 else "Sua última partida", "secoes": secoes, "fala": fala}

    def salvar_historico_txt(self, rel):
        pasta = os.path.join(self.pasta, "relatorios")
        os.makedirs(pasta, exist_ok=True)
        nome = time.strftime("%Y-%m-%d_%H%M") + "_historico.txt"
        with open(os.path.join(pasta, nome), "w", encoding="utf-8") as f:
            f.write(rel["titulo"] + "\n\n")
            for titulo, linhas in rel["secoes"]:
                f.write(titulo + "\n")
                for l in linhas:
                    f.write("  - " + l + "\n")
                f.write("\n")
        return nome

    def salvar_relatorio(self, rel):
        pasta = os.path.join(self.pasta, "relatorios")
        os.makedirs(pasta, exist_ok=True)
        reg = rel["registro"] or {}
        nome = time.strftime("%Y-%m-%d_%H%M") + "_" + (reg.get("campeao") or "partida") + ".txt"
        with open(os.path.join(pasta, nome), "w", encoding="utf-8") as f:
            for titulo, linhas in rel["secoes"]:
                f.write(titulo + "\n")
                for l in linhas:
                    f.write("  - " + l + "\n")
                f.write("\n")
        return nome
