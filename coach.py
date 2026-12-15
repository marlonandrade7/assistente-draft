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
# campeãs (pra concordância: "pra Ashe", "da Caitlyn"); nomes normalizados
FEMININAS = {"ahri", "akali", "ambessa", "anivia", "annie", "ashe", "aurora", "belveth", "briar", "caitlyn", "camille",
             "cassiopeia", "diana", "elise", "evelynn", "fiora", "gwen", "illaoi", "irelia", "janna", "jinx", "kaisa",
             "kalista", "karma", "katarina", "kayle", "leblanc", "leona", "lillia", "lissandra", "lulu", "lux",
             "missfortune", "mel", "morgana", "naafiri", "nami", "neeko", "nidalee", "nilah", "orianna", "poppy",
             "qiyana", "quinn", "reksai", "rell", "renataglasc", "riven", "samira", "sejuani", "senna", "seraphine",
             "shyvana", "sivir", "sona", "soraka", "syndra", "taliyah", "tristana", "vayne", "vex", "vi", "xayah",
             "yunara", "yuumi", "zeri", "zoe", "zyra"}
_FEM = {"o": "a", "O": "A", "do": "da", "pro": "pra", "no": "na", "ao": "à", "seu": "sua", "Seu": "Sua"}


def art(nome, forma="o"):
    """Artigo/contração concordando com o campeão: art("Ashe", "pro") -> "pra"; art("Zed", "pro") -> "pro"."""
    return _FEM.get(forma, forma) if _n(nome) in FEMININAS else forma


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


# ---------------------------------------------------------------- notas
def _letra(pts, cortes):
    for letra, corte in zip("SABC", cortes):
        if pts >= corte:
            return letra
    return "D"


def notas(m):
    """Três notas que dizem coisas diferentes (uma só esconde o que importa):
    IMPACTO = o quanto você carregou (dano no time e no jogo, participação, KDA, eficiência, resultado);
    FUNDAMENTOS = a lane (farm aos 10 comparado ao oponente, mortes cedo sem contar mergulho na sua torre,
                  ouro aos 15, build);
    MACRO = o meio e o fim do jogo (mortes depois dos 15, morrer com ouro no bolso, objetivos que eles pegaram
            com você morto/longe, controle de visão, visão, farm do jogo todo, participação).
    Campos que faltarem (sem linha do tempo) simplesmente não contam."""
    i = 0.0
    p = m["parte_dano"]
    i += 3 if p >= 0.30 else 2 if p >= 0.25 else 1 if p >= 0.20 else -2 if p < 0.15 else 0
    i += 2 if m.get("rank_jogo") == 1 else 1 if (m.get("rank_jogo") or 9) <= 3 else 0
    i += 2 if m["kp"] >= 0.60 else 1 if m["kp"] >= 0.50 else -1 if m["kp"] < 0.40 else 0
    i += 2 if m["kda"] >= 4 else 1 if m["kda"] >= 3 else -2 if m["kda"] < 1.5 else 0
    i += 1 if m.get("dano_ouro_rel", 1) >= 1.15 else -1 if m.get("dano_ouro_rel", 1) < 0.8 else 0
    i += 1 if m["vitoria"] else 0

    f = 0.0
    c10 = m.get("cs10")
    if c10 is not None:
        absoluto = 2 if c10 >= 80 else 1 if c10 >= 70 else 0 if c10 >= 60 else -1 if c10 >= 50 else -2
        rel = m.get("dif_cs10")   # lane pressionada dos dois lados: estar na frente do oponente compensa
        ajuste = 0 if rel is None else 1 if rel >= 10 else -1 if rel <= -10 else 0
        f += max(-2, min(2, absoluto + ajuste))
    cedo = m.get("mortes_cedo")
    if cedo is not None:
        f += 1 if cedo == 0 else 0 if cedo <= 1 else -1 if cedo == 2 else -2
    d15 = m.get("dif_ouro15")
    if d15 is not None:
        f += 2 if d15 >= 800 else 1 if d15 >= 300 else -2 if d15 <= -800 else -1 if d15 <= -300 else 0
    f += min(m.get("build_ok", 0), 2) - min(m.get("build_faltou", 0), 2)

    mc = 0.0
    tarde = m.get("mortes_tarde_10min")
    if tarde is not None:
        mc += 2 if tarde <= 1.0 else 0 if tarde <= 1.8 else -1 if tarde <= 2.5 else -2
    bolso = m.get("mortes_bolso")
    if bolso is not None:
        mc += 1 if bolso == 0 else 0 if bolso == 1 else -1 if bolso == 2 else -2
    obj = m.get("obj_perdidos")
    if obj is not None:
        mc += 1 if obj == 0 else 0 if obj == 1 else -1 if obj == 2 else -2
    ctrl = m.get("controle")
    if ctrl is not None and m.get("minutos", 0) >= 20:
        mc += 1 if ctrl >= 3 else -1 if ctrl == 0 else 0
    mc += 1 if m["visao_min"] >= 0.7 else -1 if m["visao_min"] < 0.4 else 0
    mc += 1 if m["cs_min"] >= 7 else -1 if m["cs_min"] < 5.5 else 0
    mc += 1 if m["kp"] >= 0.55 else 0 if m["kp"] >= 0.40 else -1 if m["kp"] >= 0.35 else -2 if m["kp"] >= 0.30 else -3
    return _letra(i, (8, 5, 2, -1)), _letra(f, (4, 2, 0, -2)), _letra(mc, (5, 3, 1, -2))


OURO_ABATE = 300   # ouro aproximado de um abate (sem contar recompensa de sequência)


def abates_fora_da_lane(jg, timeline, eu, opo, ate_min=15):
    """Abates do seu oponente em gente que NÃO é da sua lane (e os seus fora dela) até ate_min.
    É o ouro que a diferença da lane não deve te cobrar: se o seu jungle entregou 3 abates pra Kai'Sa,
    a Kai'Sa ficou rica, mas não por ter ganhado a lane de você.
    Devolve (n_dele, n_seus, vitimas_dele, ajuste_em_ouro)."""
    if not timeline or not opo:
        return 0, 0, [], 0
    aliados = [p for p in jg["jogadores"] if p["time"] == eu["time"] and p is not eu]
    sup = next((p for p in aliados if p.get("funcao") == "DUO_SUPPORT"), None) or \
        next((p for p in aliados if p.get("lane") == "BOTTOM"), None)
    inimigos = [p for p in jg["jogadores"] if p["time"] != eu["time"] and p is not opo]
    sup_deles = next((p for p in inimigos if p.get("funcao") == "DUO_SUPPORT"), None) or \
        next((p for p in inimigos if p.get("lane") == "BOTTOM"), None)
    minha_lane = {eu["pid"]} | ({sup["pid"]} if sup else set())
    lane_deles = {opo["pid"]} | ({sup_deles["pid"]} if sup_deles else set())
    dele, meus, vitimas = 0, 0, []
    for fr in timeline.get("frames", []):
        for e in fr.get("events", []):
            if e.get("type") != "CHAMPION_KILL" or e.get("timestamp", 0) > ate_min * 60000:
                continue
            if e.get("killerId") == opo["pid"] and e.get("victimId") not in minha_lane:
                dele += 1
                vitimas.append(e.get("victimId"))
            elif e.get("killerId") == eu["pid"] and e.get("victimId") not in lane_deles:
                meus += 1
    return dele, meus, vitimas, (dele - meus) * OURO_ABATE


def dados_macro(jg, timeline, eu):
    """Lê na linha do tempo o que a nota de macro precisa: mortes cedo e depois dos 15 (as duas sem contar
    mergulho na sua torre), mortes com 1.200+ no bolso, dragões/Barões que eles pegaram com você morto ou longe."""
    frames = (timeline or {}).get("frames", [])
    if not frames:
        return {}
    meu_time = eu["time"]
    time_de = {p["pid"]: p["time"] for p in jg["jogadores"]}
    evs = [e for fr in frames for e in fr.get("events", [])]
    mortes = [e for e in evs if e.get("type") == "CHAMPION_KILL" and e.get("victimId") == eu["pid"]]

    def pfm(minuto):
        if 0 <= minuto < len(frames):
            return frames[minuto].get("participantFrames", {}).get(str(eu["pid"]), {}) or {}
        return {}
    cedo = sum(1 for e in mortes if e.get("timestamp", 0) <= 15 * 60000 and not _na_torre(e.get("position"), meu_time))
    tarde = sum(1 for e in mortes if e.get("timestamp", 0) > 15 * 60000 and not _na_torre(e.get("position"), meu_time))
    bolso = sum(1 for e in mortes if pfm(int(e.get("timestamp", 0) // 60000)).get("currentGold", 0) >= 1200)
    perdidos = 0
    for e in evs:
        if e.get("type") != "ELITE_MONSTER_KILL" or e.get("monsterType") not in ("DRAGON", "BARON_NASHOR"):
            continue
        if time_de.get(e.get("killerId")) == meu_time or e.get("killerId") not in time_de:
            continue
        t = e.get("timestamp", 0)
        m = int(t // 60000)
        morto = any(0 <= t - x.get("timestamp", 0) <= 30000 + 2000 * m for x in mortes)
        pos = pfm(m).get("position")
        local = DRAGAO_POS if e.get("monsterType") == "DRAGON" else BARAO_POS
        longe = not pos or _dist((pos.get("x", 0), pos.get("y", 0)), local) > 5000
        perdidos += morto or (longe and t >= 14 * 60000)
    minutos_tarde = max(jg["duracao"] / 60.0 - 15, 1)
    return {"mortes_cedo": cedo, "mortes_tarde_10min": tarde / minutos_tarde * 10 if jg["duracao"] > 20 * 60 else None,
            "mortes_tarde": tarde, "mortes_bolso": bolso, "obj_perdidos": perdidos}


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
        nota_fora = None
        if opo and dif_ouro15 is not None:
            n_dele, n_meus, vitimas, ajuste = abates_fora_da_lane(jg, timeline, eu, opo)
            if n_dele >= 2:
                nomes_v = sorted({self.analise.info(next(p["champ"] for p in jg["jogadores"] if p["pid"] == v))["nome"]
                                  for v in vitimas})
                nota_fora = (f"{art(opo_nome, 'O')} {opo_nome} pegou {n_dele} abates fora da sua lane antes dos 15 min "
                             f"({', '.join(nomes_v)}): uns {n_dele * OURO_ABATE:,} de ouro que não vieram de você. "
                             f"Descontando isso, sua lane ficou {dif_ouro15 + ajuste:+,} de ouro.")
            dif_ouro15 += ajuste
        if opo and dif_ouro15 is not None:
            if dif_ouro15 >= 800:
                bom.append((3, f"Ganhou a lane: +{dif_ouro15} de ouro sobre {art(opo_nome)} {opo_nome} aos 15 min."))
            elif dif_ouro15 <= -800:
                ruim.append((3, f"Perdeu a lane: {dif_ouro15} de ouro contra {art(opo_nome)} {opo_nome} aos 15 min."))
        elif opo and dif_cs10 is not None and abs(dif_cs10) >= 15:
            (bom if dif_cs10 > 0 else ruim).append((2, f"{'+' if dif_cs10 > 0 else ''}{dif_cs10} CS contra {art(opo_nome)} {opo_nome} aos 10 min."))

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
            time_corta = [p for p in time_meu if p is not eu and (
                any(self._cat_item(nomes_itens.get(i, "")) & {"anticura"} for i in p["itens"] if i)
                or 14 in (p.get("feiticos") or []))]
            for cond, motivo in conds.items():
                cat = COND_ITEM.get(cond)
                if not cat:
                    continue
                if cond == "cura" and cat not in cats and time_corta:
                    continue  # o time já cortava cura: seu ouro foi pra dano, certo
                if cat in cats:
                    bom.append((2, f"Build certa: comprou {COND_TEXTO[cond]}, {motivo}."))
                else:
                    ruim.append((2, f"Faltou {COND_TEXTO[cond]} depois dos itens de dano: {motivo}."))
        if "mergulho" in conds and 7 in eu["feiticos"] and 21 not in eu["feiticos"]:
            ruim.append((1, "Contra tanto assassino, Barreira costuma ser melhor que Curar."))

        # o pick
        sug = draft.get("sugerido")
        nota_pick = (f"O assistente sugeria {self.analise.nome(sug)}; você foi de {meu_nome}."
                     if sug and sug != info["chave"] else None)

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
        todos = sorted(jg["jogadores"], key=lambda p: -p["dano"])
        n_imp, n_fund, n_mac = notas(dict({
            "parte_dano": parte_dano, "rank_jogo": todos.index(eu) + 1, "kp": kp, "kda": kda,
            "dano_ouro_rel": dano_ouro / max(med_dano_ouro, 0.01), "vitoria": eu["vitoria"], "cs_min": cs_min,
            "cs10": cs10, "dif_cs10": dif_cs10, "dif_ouro15": dif_ouro15, "visao_min": visao_min,
            "controle": eu["controle"], "minutos": minutos,
            "build_ok": sum(1 for _, t in bom if t.startswith("Build certa")),
            "build_faltou": sum(1 for _, t in ruim if t.startswith("Faltou"))}, **dados_macro(jg, timeline, eu)))
        nota = f"impacto {n_imp}, fundamentos {n_fund}, macro {n_mac}"
        if todos.index(eu) == 0:
            bom = [b for b in bom if not b[1].startswith("Maior dano do time")]
            bom.append((3, f"Maior dano da partida inteira ({eu['dano']:,}), dos 10 jogadores."))
        bom.sort(key=lambda x: -x[0])
        ruim.sort(key=lambda x: -x[0])
        principal = next((t for _, t in ruim if not t.startswith("O assistente")), None)
        if principal:
            self.salvar_foco(principal)
        res = "Vitória" if eu["vitoria"] else "Derrota"
        fila = FILAS.get(jg.get("fila"))
        titulo = (f"{res} de {meu_nome} — {eu['k']}/{eu['d']}/{eu['a']} (KDA {kda:.1f}), "
                  f"{int(minutos)} min{' — ' + fila if fila else ''} — {nota}")
        secoes = [("Resumo da partida", [titulo] + ([f"Lane contra {opo_nome}."] if opo_nome else [])
                   + ([nota_fora] if nota_fora else [])
                   + ([nota_pick] if nota_pick else [])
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
            + (f" ({'+' if dif_cs10 >= 0 else ''}{dif_cs10} contra {art(opo_nome)} {opo_nome})" if dif_cs10 is not None else "") + ".",
            f"Participação: {kp:.0%} dos abates. Mortes antes dos 15 min: {mortes_cedo}.",
            f"Dano recebido: {eu['dano_recebido']:,} ({eu['dano_recebido'] / recebido_time:.0%} do time).",
            f"Visão: {eu['visao']} ({visao_min:.1f}/min), {eu['sentinelas']} sentinelas colocadas, "
            f"{eu['sentinelas_mortas']} destruídas, {eu['controle']} de controle compradas.",
        ]
        if opo:
            numeros.append(f"{opo_nome}: {opo['k']}/{opo['d']}/{opo['a']}, {opo['dano']:,} de dano, "
                           f"{opo['cs']} CS, {opo['ouro']:,} de ouro.")
        if dif_ouro15 is not None:
            numeros.append(f"Ouro aos 15 min contra {art(opo_nome)} {opo_nome} (sem os abates fora da lane): {'+' if dif_ouro15 >= 0 else ''}{dif_ouro15}.")
        secoes.append(("📊 Números", numeros))
        if tendencia:
            secoes.append(("📈 Sua evolução", tendencia))
        import re

        def curta(t):
            return re.sub(r"\s*\([^)]*\)", "", t.split(":")[0].split(".")[0]).replace("2+", "dois ou mais").strip()
        def min1(t):
            t = curta(t)
            return t[0].lower() + t[1:] if t else t
        fala = (f"{res} de {self.analise.falar_nome(info['chave'])}. Impacto {n_imp}"
                + (", você carregou" if n_imp in "SA" else "") + f". Fundamentos {n_fund}. Macro {n_mac}"
                + (", o meio de jogo é o que mais dá pra melhorar" if n_mac in "CD" and "SABCD".index(n_mac) >= "SABCD".index(n_fund)
                   else "") + ".")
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
        for r in base:  # mortes depois da lane = total - antes dos 15
            if r.get("mortes_cedo") is not None:
                r["mortes_tarde"] = max(r["d"] - r["mortes_cedo"], 0)
        comparar = [("d", "mortes por jogo", "{:.1f}", -1), ("mortes_cedo", "mortes antes dos 15 min", "{:.1f}", -1),
                    ("mortes_tarde", "mortes depois dos 15 min", "{:.1f}", -1),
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
                          "d": 2.5, "mortes_cedo": 1.0, "mortes_tarde": 1.5}[k]
                difs.append(((mv - md) * sentido / escala, rot, fmt.format(mv), fmt.format(md), k))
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
        conselho = {
            "mortes_tarde": "Depois da lane, ande com o time e com visão; lado do mapa sozinho só sabendo onde estão "
                            "os 5 deles, e na luta fique atrás da sua frontline.",
            "d": "Morra menos: na luta, fique atrás da frontline batendo no mais perto e guarde o flash pra quem pular em você.",
            "mortes_cedo": "Na lane, olhe o mapa a cada wave e recue quando o jungle deles sumir.",
            "cs_min": "No meio do jogo, pegue a wave do lado antes de ir pra luta e farme o caminho de volta.",
            "cs10": "Last hit primeiro, troca depois: não perca minion pra trocar e treine farm sob torre.",
            "dif_ouro15": "Nas lanes difíceis, jogue pro farm e pro seu pico de item em vez de trocar.",
            "kp": "Depois da lane, esteja nas lutas dos dragões e do Barão com o time.",
            "dano_time": "Feche os itens de dano mais cedo e, na luta, fique no alcance máximo batendo sem parar."}
        if difs and difs[0][0] >= 1:
            _, rot, mv, md, k = difs[0]
            foco.append(f"O que mais separa suas vitórias das derrotas é {rot}: {mv} quando você ganha, {md} quando perde.")
            if difs[0][0] >= 1.2 and k in conselho:   # o que DECIDE seus jogos vem antes do que só se repete
                foco.append(f"Foco das próximas partidas: {conselho[k]}")
                fala_foco = conselho[k].split(";")[0].split(":")[0]
        if problemas and not fala_foco:
            c, txt, dica = problemas[0]
            foco.append(f"Foco das próximas partidas: {dica}")
            fala_foco = dica.split(";")[0].split(":")[0]
        elif problemas:
            c, txt, dica = problemas[0]
            foco.append(f"Depois disso: {dica}")
        if foco:
            secoes.insert(1, ("⭐ Foco", foco))

        if fala_foco:
            self.salvar_foco(fala_foco)
        fala = f"Analisei suas últimas {n} partidas: {len(vit)} vitórias e {len(der)} derrotas."
        if difs and difs[0][0] >= 1:
            fala += f" O que mais decide seus jogos é {difs[0][1]}."
        if problemas:
            fala += f" O que mais se repete: em {problemas[0][0]} de {n} você {problemas[0][1]}."
        if fala_foco:
            fala += f" Foco: {fala_foco[0].lower() + fala_foco[1:]}."
        secoes = [(t, [numeros_br(l) for l in ls]) for t, ls in secoes]
        return {"titulo": f"Suas últimas {n} partidas" if n > 1 else "Sua última partida", "secoes": secoes, "fala": fala}

    def salvar_foco(self, texto):
        """O ponto nº 1 da última análise: a voz lembra no começo da próxima partida."""
        if not texto:
            return
        frase = texto.split(". ")[0].split(" (")[0].strip(" .")
        try:
            with open(os.path.join(self.pasta, "foco.txt"), "w", encoding="utf-8") as f:
                f.write(frase)
        except OSError:
            pass

    def ler_foco(self):
        try:
            with open(os.path.join(self.pasta, "foco.txt"), encoding="utf-8") as f:
                return f.read().strip()
        except OSError:
            return None

    def salvar_txt(self, rel, nome):
        """Grava um relatório (título + seções) em relatorios/<nome> e devolve o caminho."""
        pasta = os.path.join(self.pasta, "relatorios")
        os.makedirs(pasta, exist_ok=True)
        caminho = os.path.join(pasta, nome)
        with open(caminho, "w", encoding="utf-8") as f:
            f.write(rel["titulo"] + "\n\n")
            for titulo, linhas in rel["secoes"]:
                f.write(titulo + "\n")
                for l in linhas:
                    f.write("  - " + l + "\n")
                f.write("\n")
        return caminho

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


# ================================================================ análise detalhada (uma partida escolhida)
# Mapa do Summoner's Rift: azul (time 100) embaixo à esquerda, vermelho (200) em cima à direita.
# O rio corta na diagonal x + y ≈ 14800; o meio é a diagonal x ≈ y.
DRAGAO_POS, BARAO_POS = (9866, 4414), (5007, 10471)
# torres de cada time (externa, interna, inibidor e as do nexus), pra reconhecer mergulho na SUA torre
TORRES = {
    100: [(10504, 1029), (6919, 1483), (4281, 1253), (5846, 6396), (5048, 4812), (3651, 3696),
          (981, 10441), (1512, 6699), (1169, 4287), (1748, 2270), (2177, 1807)],
    200: [(13866, 4505), (13327, 8226), (13624, 10572), (8955, 8510), (9767, 10113), (11134, 11207),
          (4318, 13875), (7943, 13411), (10481, 13650), (12611, 13084), (13052, 12612)],
}


def _na_torre(pos, time):
    """Morreu embaixo de uma torre desse time? (alcance da torre ~750 + margem)"""
    if not pos:
        return False
    p = (pos.get("x", 0), pos.get("y", 0))
    return any(_dist(p, t) <= 950 for t in TORRES.get(time, []))


def _regiao(pos, meu_time):
    """Onde no mapa: 'na sua base', 'na bot lane', 'no rio', 'na selva deles'..."""
    if not pos:
        return "?"
    x, y = pos.get("x", 0), pos.get("y", 0)
    if x < 4000 and y < 4000:
        return "na sua base" if meu_time == 100 else "na base deles"
    if x > 10800 and y > 10800:
        return "na base deles" if meu_time == 100 else "na sua base"
    lado_meu = (x + y < 14800) == (meu_time == 100)
    if (y < 2600 and x > 3500) or (x > 12200 and y < 11300):
        return "na bot lane" + ("" if lado_meu else ", do lado deles")
    if (x < 2600 and y > 3500) or (y > 12200 and x < 11300):
        return "no topo"
    if abs(x - y) < 1300:
        return "no meio"
    if abs(x + y - 14800) < 1600:
        return "no rio" + (" perto do dragão" if x > y else " perto do Barão")
    return "na sua selva" if lado_meu else "na selva deles"


def _mm(ms):
    s = int(ms / 1000)
    return f"{s // 60}:{s % 60:02d}"


def _dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def analise_detalhada(coach, jogo, timeline, puuid, itens_det, regras):
    """Análise pesada de UMA partida: lane minuto a minuto, cada morte, cada luta, compras e tempo de item,
    ouro parado, farm por fase, objetivos, visão e dano. Termina com PARE / MANTENHA / MELHORE.
    jogo: /lol-match-history/v1/games/{id}; timeline: /lol-match-history/v1/game-timelines/{id}."""
    an, R = coach.analise, coach.ref
    jg = normalizar_historico(jogo, puuid)
    eu = next((p for p in jg["jogadores"] if p["pid"] == jg["meu_pid"]), None)
    if not eu:
        return {"titulo": "Análise detalhada", "secoes": [("Erro", ["Não achei você nessa partida."])], "fala": None}
    bruto = {p.get("participantId"): p for p in jogo.get("participants", [])}
    st = bruto.get(eu["pid"], {}).get("stats", {})
    frames = (timeline or {}).get("frames", [])
    eventos = [ev for fr in frames for ev in fr.get("events", [])]
    minutos = max(jg["duracao"] / 60.0, 1)
    meu_time = eu["time"]
    nome = {p["pid"]: an.info(p["champ"])["nome"] for p in jg["jogadores"]}
    time_de = {p["pid"]: p["time"] for p in jg["jogadores"]}
    aliados = [p for p in jg["jogadores"] if p["time"] == meu_time]
    inimigos = [p for p in jg["jogadores"] if p["time"] != meu_time]
    opo = coach._oponente(jg, eu)
    meu_nome = an.info(eu["champ"])["nome"]
    preco = lambda iid: (itens_det.get(iid) or {}).get("preco", 0)
    nome_item = lambda iid: (itens_det.get(iid) or {}).get("nome") or str(iid)
    cats_item = lambda iid: set((itens_det.get(iid) or {}).get("categorias", []))

    def lendario(iid):
        return preco(iid) >= 2200 and "Boots" not in cats_item(iid)

    def pf(minuto, pid):
        if 0 <= minuto < len(frames):
            return frames[minuto].get("participantFrames", {}).get(str(pid), {}) or {}
        return {}

    def cs_em(minuto, pid):
        f = pf(minuto, pid)
        return f.get("minionsKilled", 0) + f.get("jungleMinionsKilled", 0)

    pare, mantenha, melhore = [], [], []   # (peso, texto)
    secoes = []
    res = "Vitória" if eu["vitoria"] else "Derrota"
    kda = (eu["k"] + eu["a"]) / max(eu["d"], 1)
    opo_nome = nome[opo["pid"]] if opo else None
    secoes.append(("Partida", [
        f"{res} de {meu_nome} — {eu['k']}/{eu['d']}/{eu['a']} (KDA {kda:.1f}) em {int(minutos)} min"
        + (f", contra {opo_nome}" if opo_nome else "") + ".",
        f"Seu time: {', '.join(nome[p['pid']] for p in aliados)}.",
        f"Time deles: {', '.join(nome[p['pid']] for p in inimigos)}."]))
    if not frames:
        secoes.append(("Sem linha do tempo", ["O client não entregou a linha do tempo dessa partida; "
                                              "a análise fica só com os números finais."]))

    # ------------------------------------------------ 1. lane minuto a minuto
    if frames and opo:
        linhas = []
        marcos = [m for m in (3, 5, 7, 10, 12, 14, 17, 20, 25, 30, 35) if m < len(frames)]
        for m in marcos:
            a, b = pf(m, eu["pid"]), pf(m, opo["pid"])
            dc, dg = cs_em(m, eu["pid"]) - cs_em(m, opo["pid"]), a.get("totalGold", 0) - b.get("totalGold", 0)
            dl = a.get("level", 0) - b.get("level", 0)
            linhas.append(f"{m} min: {cs_em(m, eu['pid'])} CS ({dc:+d}), ouro {dg:+,}, nível {a.get('level', '?')}"
                          + (f" ({dl:+d})" if dl else "") + ".")
        # onde a lane virou: maior variação de ouro em 2 minutos até os 15
        viradas = []
        for m in range(2, min(15, len(frames))):
            d_ant = pf(m - 2, eu["pid"]).get("totalGold", 0) - pf(m - 2, opo["pid"]).get("totalGold", 0)
            d_ag = pf(m, eu["pid"]).get("totalGold", 0) - pf(m, opo["pid"]).get("totalGold", 0)
            viradas.append((d_ag - d_ant, m))
        if viradas:
            pior, melhor = min(viradas), max(viradas)
            if pior[0] <= -350:
                linhas.append(f"Pior momento da lane: entre {pior[1] - 2} e {pior[1]} min você perdeu "
                              f"{-pior[0]:,} de ouro de vantagem {art(opo_nome, 'pro')} {opo_nome}.")
            if melhor[0] >= 350:
                linhas.append(f"Melhor momento da lane: entre {melhor[1] - 2} e {melhor[1]} min você abriu "
                              f"{melhor[0]:,} de ouro de vantagem.")
        # quem chegou no 2 e no 6 primeiro
        for nv in (2, 6):
            meu_t = next((m for m in range(len(frames)) if pf(m, eu["pid"]).get("level", 0) >= nv), None)
            opo_t = next((m for m in range(len(frames)) if pf(m, opo["pid"]).get("level", 0) >= nv), None)
            if meu_t is not None and opo_t is not None and meu_t != opo_t:
                linhas.append(f"Nível {nv}: {'você chegou primeiro' if meu_t < opo_t else art(opo_nome) + ' ' + opo_nome + ' chegou primeiro'}"
                              f" (no minuto {min(meu_t, opo_t)}).")
        secoes.append((f"1. Lane contra {opo_nome}, minuto a minuto", linhas))
        primeiro6 = [l for l in linhas if l.startswith("Nível 6: você chegou primeiro")]
        if primeiro6:
            mantenha.append((1, "Chegou no nível 6 antes do oponente."))
        if viradas and max(viradas)[0] >= 350:
            melhor = max(viradas)
            mantenha.append((1, f"Começo de lane forte: +{melhor[0]:,} de ouro entre {melhor[1] - 2} e {melhor[1]} min."))
        n_dele, n_meus, vitimas, ajuste14 = abates_fora_da_lane(jg, timeline, eu, opo, ate_min=14)
        if n_dele >= 2:
            nomes_v = sorted({nome[v] for v in vitimas if v in nome})
            linhas.append(f"{art(opo_nome, 'O')} {opo_nome} pegou {n_dele} abates fora da sua lane até os 14 min "
                          f"({', '.join(nomes_v)}): uns {n_dele * OURO_ABATE:,} de ouro que não vieram de você. "
                          "A diferença de ouro na nota já desconta isso.")
        if len(frames) > 14:
            d14 = pf(14, eu["pid"]).get("totalGold", 0) - pf(14, opo["pid"]).get("totalGold", 0) + ajuste14
            if d14 >= 700:
                mantenha.append((3, f"Ganhou a lane: {d14:+,} de ouro sobre {art(opo_nome)} {opo_nome} aos 14 min."))
            elif d14 <= -700:
                pare.append((3, f"Saiu da lane {d14:,} de ouro atrás {art(opo_nome, 'do')} {opo_nome} aos 14 min. Veja nas mortes "
                                "abaixo onde isso aconteceu e jogue pro farm nesse matchup."))

    # ------------------------------------------------ 2. cada morte
    lutas = []  # agrupa abates com até 15 s de diferença
    for ev in sorted((e for e in eventos if e.get("type") == "CHAMPION_KILL"), key=lambda e: e.get("timestamp", 0)):
        p_ev, p_ult = (ev.get("position") or {}), ((lutas[-1][-1].get("position") or {}) if lutas else {})
        perto_mapa = not p_ev or not p_ult or _dist((p_ev.get("x", 0), p_ev.get("y", 0)),
                                                    (p_ult.get("x", 0), p_ult.get("y", 0))) <= 4000
        if lutas and ev["timestamp"] - lutas[-1][-1]["timestamp"] <= 15000 and perto_mapa:
            lutas[-1].append(ev)
        else:
            lutas.append([ev])
    mortes = [e for e in eventos if e.get("type") == "CHAMPION_KILL" and e.get("victimId") == eu["pid"]]
    obj_eventos = [e for e in eventos if e.get("type") in ("ELITE_MONSTER_KILL", "BUILDING_KILL")]
    linhas_m, tipos = [], {}
    for ev in mortes:
        t = ev.get("timestamp", 0)
        m = int(t // 60000)
        n_ini = 1 + len(ev.get("assistingParticipantIds") or [])
        assassino = nome.get(ev.get("killerId"), "torre/minion")
        onde = _regiao(ev.get("position"), meu_time)
        bolso = pf(m, eu["pid"]).get("currentGold", 0)
        nv_eu, nv_ele = pf(m, eu["pid"]).get("level", 0), pf(m, ev.get("killerId")).get("level", 0)
        luta = next((l for l in lutas if ev in l), [ev])
        primeiro = len(luta) >= 3 and luta[0] is ev
        depois = [o for o in obj_eventos if 0 < o.get("timestamp", 0) - t <= 90000
                  and time_de.get(o.get("killerId")) != meu_time and o.get("killerId") in time_de]
        txt = f"{_mm(t)} — morreu {art(assassino, 'pro')} {assassino}"
        txt += " no 1x1" if n_ini == 1 else f" ({n_ini} inimigos)"
        txt += f", {onde}"
        if nv_ele - nv_eu >= 2:
            txt += f", {nv_ele - nv_eu} níveis abaixo {art(assassino, 'do')} {assassino}"
        if bolso >= 1200:
            txt += f", com {bolso:,} de ouro no bolso"
        if primeiro:
            txt += ", primeiro a cair na luta"
        if depois:
            o = depois[0]
            alvo = {"DRAGON": "o dragão", "BARON_NASHOR": "o Barão", "RIFTHERALD": "o Arauto",
                    "HORDE": "os Vastilarvas"}.get(o.get("monsterType"), "uma torre")
            txt += f"; logo depois eles pegaram {alvo}"
        # lição
        if _na_torre(ev.get("position"), meu_time):
            dif_nv = nv_ele - nv_eu
            tipo = "dive"
            licao = ("Te mergulharam embaixo da sua torre — estar ali não foi o erro. Contra mergulho: fique atrás "
                     "da torre (não saia pra pegar minion), deixe a torre tomar o primeiro alvo, guarde flash e "
                     "Curar/Barreira pra hora que a torre bater, e avise o time quando o jungle deles sumir.")
            if dif_nv >= 1:
                licao += (f" Eles estavam {dif_nv} {'nível' if dif_nv == 1 else 'níveis'} na frente: nessa hora, "
                          "entregue o farm e fique fora do alcance.")
            txt = txt.replace(", " + onde, ", embaixo da sua torre", 1)
        elif m < 14 and n_ini >= 3:
            tipo, licao = "gank", "Na lane, olhe o minimapa a cada wave; sem visão no rio, jogue atrás da wave."
        elif "selva deles" in onde or "base deles" in onde:
            tipo, licao = "fundo", "ADC não entra na selva deles sem visão e sem o time na frente."
        elif "do lado deles" in onde:
            tipo, licao = "avancado", ("Lane empurrada até a torre deles sem visão: é onde o jungle deles te pega. "
                                       "Empurre e recue, ou só fique lá com sentinela no rio.")
        elif m < 14 and n_ini == 2 and "bot lane" in onde:
            tipo, licao = "2x2", (f"Troca perdida no 2x2 da lane: respeite o engage do suporte deles e o pico "
                                  f"{art(assassino, 'do')} {assassino} (nível 2, 3 e 6, e quando fecha item).")
        elif primeiro:
            tipo, licao = "primeiro", "Na luta, você estava na frente: deixe a frontline entrar primeiro e bata no mais perto."
        elif n_ini == 1 and m < 14:
            tipo, licao = "1x1", f"Troca ruim contra {assassino}: respeite o pico de {assassino} (nível/item) e o cooldown das skills."
        elif m >= 14 and n_ini <= 2 and ("bot lane" in onde or "topo" in onde or "meio" in onde):
            tipo, licao = "sozinho", "Farmando sozinho no meio do jogo: só vá pra lane do lado se souber onde estão os 5 deles."
        else:
            tipo, licao = "luta", "Morte em luta: confira se dava pra ficar mais atrás batendo no mais perto."
        if bolso >= 1200:
            tipos["bolso"] = tipos.get("bolso", 0) + 1
        tipos[tipo] = tipos.get(tipo, 0) + 1
        if tipos[tipo] > 1:
            licao = {"dive": "Mergulho de novo: mesma dica da primeira vez.",
                     "luta": "Outra morte em luta: mesma dica.",
                     "2x2": "Outra troca perdida no 2x2: mesma dica."}.get(tipo, licao)
        linhas_m.append(txt + ". " + licao)
    if linhas_m:
        secoes.append((f"2. Suas {len(mortes)} mortes, uma por uma", linhas_m))
    if tipos.get("bolso", 0) >= 2:
        pare.append((4, f"Morrer com ouro no bolso ({tipos['bolso']}x com 1.200+). Antes de lutar ou avançar sem visão, "
                        "volte e gaste: item fechado ganha a luta, ouro no bolso some."))
    if tipos.get("gank", 0) >= 2:
        pare.append((4, f"Tomar gank na lane ({tipos['gank']}x com 3+ inimigos antes dos 14 min). Quando o jungle "
                        "deles some do mapa ou a sua sentinela do rio acaba, recue pra trás da wave."))
    if tipos.get("fundo", 0) >= 1:
        pare.append((4, f"Morrer na selva deles ({tipos['fundo']}x). ADC sem visão na selva deles é abate de graça."))
    if tipos.get("avancado", 0) >= 2:
        pare.append((3, f"Morrer com a lane empurrada até a torre deles ({tipos['avancado']}x). Empurre e recue "
                        "se não houver sentinela no rio."))
    if tipos.get("2x2", 0) >= 2:
        pare.append((3, f"Perder trocas no 2x2 da lane ({tipos['2x2']}x). Antes de trocar, confira o nível de vocês "
                        "contra o deles e onde está o engage do suporte deles."))
    if tipos.get("primeiro", 0) >= 2:
        pare.append((4, f"Ser o primeiro a cair nas lutas ({tipos['primeiro']}x). Posicione atrás da sua frontline "
                        "e guarde o flash pra quem pular em você."))
    if tipos.get("sozinho", 0) >= 2:
        pare.append((3, f"Morrer sozinho farmando no meio do jogo ({tipos['sozinho']}x). Lane do lado só com visão "
                        "ou sabendo onde eles estão."))
    if tipos.get("dive", 0) >= 2:
        melhore.append((3, f"Defesa contra mergulho ({tipos['dive']} mortes embaixo da sua torre). Não é erro estar lá; "
                           "o que muda é ficar atrás da torre, segurar flash/Curar pro momento certo e pedir ajuda "
                           "quando o jungle deles some."))
    if tipos.get("1x1", 0) >= 2:
        pare.append((3, f"Perder trocas 1x1 na lane ({tipos['1x1']}x). Respeite os picos de poder do oponente."))
    if minutos >= 20 and eu["d"] / minutos * 10 <= 1.2:
        mantenha.append((3, f"Morreu só {eu['d']}x em {int(minutos)} min: seu posicionamento te manteve vivo."))
    if kda >= 4:
        mantenha.append((2, f"KDA {kda:.1f}: abates e assistências sem se entregar."))

    # ------------------------------------------------ 3. lutas do jogo
    linhas_l, ausente, boas = [], 0, 0
    for luta in lutas:
        if len(luta) < 3:
            continue
        t0 = luta[0]["timestamp"]
        nossos = sum(1 for e in luta if time_de.get(e.get("killerId")) == meu_time)
        deles = len(luta) - nossos
        part = [e for e in luta if e.get("killerId") == eu["pid"] or eu["pid"] in (e.get("assistingParticipantIds") or [])]
        morri = any(e.get("victimId") == eu["pid"] for e in luta)
        onde = _regiao(luta[0].get("position"), meu_time)
        if part or morri:
            papel = (f"você participou de {len(part)} abate{'s' if len(part) != 1 else ''}" if part else "você não pegou abate")
            papel += " e morreu" if morri else " e sobreviveu"
            if part and not morri and nossos > deles:
                boas += 1
        else:
            m = int(t0 // 60000)
            pos = pf(m, eu["pid"]).get("position")
            lp = luta[0].get("position") or {}
            longe = pos and lp and _dist((pos["x"], pos["y"]), (lp.get("x", 0), lp.get("y", 0))) > 3500
            if t0 < 14 * 60000 and "bot lane" in _regiao(pos, meu_time):
                papel = "você estava na sua lane (normal na fase de rota)"
            else:
                papel = f"você ficou de fora ({_regiao(pos, meu_time)})" if longe else "você estava perto mas não entrou"
                ausente += 1
        linhas_l.append(f"{_mm(t0)} {onde}: {nossos} × {deles} pra {'nós' if nossos > deles else 'eles' if deles > nossos else 'ninguém'} — {papel}.")
    if linhas_l:
        secoes.append(("3. Lutas grandes (3+ abates)", linhas_l))
        if ausente >= 2:
            pare.append((4, f"Ficar de fora das lutas ({ausente} lutas grandes sem você). Quando o objetivo vai nascer, "
                            "termine a wave e ande com o time."))
        if boas >= 2:
            mantenha.append((3, f"Lutou bem: {boas} lutas ganhas com abates seus e sem morrer."))

    # ------------------------------------------------ 4. farm por fase
    if frames:
        linhas_f = []
        fases = [(0, 14, "lane (0–14)"), (14, 25, "meio de jogo (14–25)"), (25, len(frames) - 1, "fim (25+)")]
        ritmos = []
        for a, b, rot in fases:
            if b <= a or a >= len(frames):
                continue
            b = min(b, len(frames) - 1)
            ritmo = (cs_em(b, eu["pid"]) - cs_em(a, eu["pid"])) / max(b - a, 1)
            ritmos.append(ritmo)
            linhas_f.append(f"{rot[0].upper() + rot[1:]}: {ritmo:.1f} CS/min.")
        if len(ritmos) >= 2 and ritmos[0] - ritmos[1] >= 1.0:
            melhore.append((2, f"Seu farm caiu depois da lane ({ritmos[0]:.1f} → {ritmos[1]:.1f} CS/min). "
                               "No meio do jogo, a wave do lado é ouro garantido entre um objetivo e outro."))
        # buracos de farm: 3 minutos seguidos com menos de 12 CS, vivo, depois dos 14
        mortes_min = {int(e["timestamp"] // 60000) for e in mortes}
        ocupado = set()   # minutos em que você estava lutando ou o time pegou objetivo
        for e in eventos:
            if e.get("type") == "CHAMPION_KILL" and (e.get("killerId") == eu["pid"]
                                                     or eu["pid"] in (e.get("assistingParticipantIds") or [])):
                ocupado.add(int(e["timestamp"] // 60000))
            elif e.get("type") in ("ELITE_MONSTER_KILL", "BUILDING_KILL") and time_de.get(e.get("killerId")) == meu_time:
                ocupado.add(int(e["timestamp"] // 60000))
        buracos, m = [], 14
        while m + 3 < len(frames):
            if cs_em(m + 3, eu["pid"]) - cs_em(m, eu["pid"]) < 12 and not mortes_min & set(range(m, m + 3)) \
                    and not ocupado & set(range(m, m + 3)):
                buracos.append(m)
                m += 3
            else:
                m += 1
        for m in buracos[:4]:
            linhas_f.append(f"Do {m} ao {m + 3} min: só {cs_em(m + 3, eu['pid']) - cs_em(m, eu['pid'])} CS, vivo. "
                            f"Onde você estava: {_regiao(pf(m + 1, eu['pid']).get('position'), meu_time)}.")
        if len(frames) > 10:
            cs10 = cs_em(10, eu["pid"])
            linhas_f.append(f"Aos 10 min: {cs10} CS de ~107 possíveis ({cs10 / 107:.0%}).")
            if cs10 >= R["cs10"]["otimo"]:
                mantenha.append((3, f"Farm de lane excelente: {cs10} CS aos 10 min."))
            elif cs10 >= R["cs10"]["bom"]:
                mantenha.append((2, f"Farm de lane bom: {cs10} CS aos 10 min."))
            elif cs10 < R["cs10"]["baixo"]:
                melhore.append((3, f"Farm de lane: {cs10} CS aos 10 min (meta 70+). Last hit primeiro, troca depois."))
            elif cs10 < R["cs10"]["bom"]:
                melhore.append((2, f"Farm de lane quase lá: {cs10} CS aos 10 min (bom é 70+, ótimo 80+)."))
        if len(buracos) >= 2:
            pare.append((3, f"Parar de farmar no meio do jogo ({len(buracos)} trechos de 3 min com quase nada de CS). "
                            "Entre um objetivo e outro, pegue a wave mais perto."))
        secoes.append(("4. Farm", linhas_f))

    # ------------------------------------------------ 5. compras, tempo de item e ouro parado
    if frames:
        linhas_c = []
        compras = sorted((e for e in eventos if e.get("type") == "ITEM_PURCHASED" and e.get("participantId") == eu["pid"]),
                         key=lambda e: e["timestamp"])
        desfeitos = {(e.get("beforeId"), e.get("timestamp")) for e in eventos if e.get("type") == "ITEM_UNDO"
                     and e.get("participantId") == eu["pid"]}
        meus_lend = [(e["timestamp"], e["itemId"]) for e in compras if lendario(e.get("itemId"))]
        opo_lend = [(e["timestamp"], e["itemId"]) for e in eventos if e.get("type") == "ITEM_PURCHASED"
                    and opo and e.get("participantId") == opo["pid"] and lendario(e.get("itemId"))]
        metas = [11, 19, 26]
        for i, (t, iid) in enumerate(meus_lend[:5]):
            linha = f"{i + 1}º item: {nome_item(iid)} aos {_mm(t)}"
            if i < len(opo_lend):
                linha += f" ({art(opo_nome)} {opo_nome} fechou o {i + 1}º aos {_mm(opo_lend[i][0])})"
            linhas_c.append(linha + ".")
        if meus_lend:
            t1 = meus_lend[0][0] / 60000
            if t1 <= metas[0]:
                mantenha.append((2, f"1º item rápido ({nome_item(meus_lend[0][1])} aos {_mm(meus_lend[0][0])})."))
            elif t1 <= 14:
                melhore.append((1, f"1º item aos {_mm(meus_lend[0][0])}: dá pra fechar até os 11–12 min com farm melhor."))
            elif t1 > 14:
                melhore.append((3, f"1º item demorou ({_mm(meus_lend[0][0])}; o bom é até 11–12 min). Farm na lane e "
                                   "backs na hora certa aceleram."))
        botas = next((e for e in compras if "Boots" in cats_item(e.get("itemId")) and preco(e.get("itemId")) > 300), None)
        if botas:
            linhas_c.append(f"Botas evoluídas: {nome_item(botas['itemId'])} aos {_mm(botas['timestamp'])}.")
        controles = max(eu.get("controle") or 0, sum(1 for e in compras if e.get("itemId") == 2055))
        linhas_c.append(f"Sentinelas de controle compradas: {controles}.")
        if not any(e.get("type") == "ITEM_PURCHASED" for e in eventos):
            linhas_c.insert(0, "O client não mandou os horários de compra dessa partida; build final: "
                            + ", ".join(nome_item(i) for i in eu["itens"] if i and lendario(i)) + ".")
        # núcleo recomendado x o que você fez
        info_eu = an.info(eu["champ"])
        nuc = (regras.get("nucleo") or {}).get(an.perfis.get(info_eu["chave"], {}).get("nome", ""), [])
        if nuc and meus_lend:
            certos = {e["padrao"] for e in nuc} | {e.get("alternativo") for e in nuc}
            fora = [nome_item(iid) for _, iid in meus_lend[:3] if iid not in certos]
            if fora:
                linhas_c.append(f"Fora do núcleo do patch: {', '.join(fora)} (núcleo: "
                                + " → ".join(nome_item(e["padrao"]) for e in nuc) + ").")
        # ouro parado: 2+ minutos seguidos com 1.500+ no bolso, vivo; fora dos momentos decisivos
        # (Barão nosso, inibidor deles caindo, fim de jogo ganho): aí ficar era o certo
        decisivo = set()
        for e in eventos:
            mm = int(e.get("timestamp", 0) // 60000)
            if time_de.get(e.get("killerId")) != meu_time:
                continue
            if e.get("type") == "ELITE_MONSTER_KILL" and e.get("monsterType") == "BARON_NASHOR":
                decisivo |= set(range(mm, mm + 4))
            elif e.get("type") == "BUILDING_KILL" and e.get("buildingType") == "INHIBITOR_BUILDING":
                decisivo |= set(range(mm, mm + 5))
        if eu["vitoria"]:
            decisivo |= set(range(len(frames) - 3, len(frames) + 1))
        parado, seq = [], []
        for m in range(1, len(frames)):
            if pf(m, eu["pid"]).get("currentGold", 0) >= 1500 and m not in decisivo:
                seq.append(m)
            else:
                if len(seq) >= 2:
                    parado.append((seq[0], seq[-1], max(pf(x, eu["pid"]).get("currentGold", 0) for x in seq)))
                seq = []
        if len(seq) >= 2:
            parado.append((seq[0], seq[-1], max(pf(x, eu["pid"]).get("currentGold", 0) for x in seq)))
        for a, b, g in parado[:4]:
            linhas_c.append(f"Ouro parado: do {a} ao {b} min com até {g:,} no bolso.")
        if len(parado) >= 2 or any(b - a >= 3 for a, b, _ in parado):
            pare.append((3, f"Ficar com ouro parado ({len(parado)} vez{'es' if len(parado) > 1 else ''} com 1.500+ "
                            "por 2 min ou mais). Ouro só vira força quando vira item: volte depois da wave."))
        if controles == 0 and minutos >= 20 and st.get("visionWardsBoughtInGame") is not None:
            pare.append((2, "Jogar sem sentinela de controle (nenhuma na partida). Uma por back, no rio ou no arbusto da lane."))
        elif controles >= 3:
            mantenha.append((1, f"Comprou {controles} sentinelas de controle."))
        # itens de situação x o que eles fecharam
        armadura = sum(1 for p in inimigos for iid in p["itens"] if iid and lendario(iid) and "Armor" in cats_item(iid))
        pen = any("ArmorPenetration" in cats_item(i) and lendario(i) for i in eu["itens"] if i)
        if armadura >= 3 and not pen and an.info(eu["champ"])["dano"] != "AP":
            melhore.append((3, f"Eles terminaram com {armadura} itens de armadura e você sem penetração (Dominik/Sussurro)."))
        secoes.append(("5. Compras e ouro", linhas_c))

    # ------------------------------------------------ 6. objetivos
    linhas_o, longe_obj, ultimo_obj = [], 0, None
    for e in sorted(obj_eventos, key=lambda e: e.get("timestamp", 0)):
        if e.get("type") != "ELITE_MONSTER_KILL":
            continue
        if e.get("monsterType") == "HORDE":
            if ultimo_obj and e.get("timestamp", 0) - ultimo_obj.get("timestamp", 0) <= 90000:
                continue   # as Vastilarvas de uma leva contam como um objetivo só (mesmo com dragão no meio)
            ultimo_obj = e
        t = e.get("timestamp", 0)
        m = int(t // 60000)
        quem = "nós" if time_de.get(e.get("killerId")) == meu_time else "eles"
        alvo = {"DRAGON": "Dragão", "BARON_NASHOR": "Barão", "RIFTHERALD": "Arauto", "HORDE": "Vastilarvas",
                "ATAKHAN": "Atakhan"}.get(e.get("monsterType"), e.get("monsterType", "objetivo"))
        morto = any(0 <= t - x["timestamp"] <= 30000 + 2000 * m for x in mortes)
        pos = pf(m, eu["pid"]).get("position")
        local = DRAGAO_POS if alvo == "Dragão" else BARAO_POS if alvo in ("Barão", "Arauto", "Atakhan") else None
        perto = pos and local and _dist((pos.get("x", 0), pos.get("y", 0)), local) <= 5000
        situacao = "você estava morto" if morto else "você estava lá" if perto else f"você estava longe ({_regiao(pos, meu_time)})"
        # na fase de rota (antes dos 14), ADC na bot quando o dragão sai é decisão do jungle/suporte: não cobra
        if alvo in ("Dragão", "Barão") and not morto and not perto and quem == "eles" and t >= 14 * 60000:
            longe_obj += 1
        linhas_o.append(f"{_mm(t)} — {alvo} pra {quem}; {situacao}.")
    torres = [e for e in obj_eventos if e.get("type") == "BUILDING_KILL"]
    minhas_t = sum(1 for e in torres if e.get("killerId") == eu["pid"] or eu["pid"] in (e.get("assistingParticipantIds") or []))
    linhas_o.append(f"Estruturas: você participou de {minhas_t} de {sum(1 for e in torres if time_de.get(e.get('killerId')) == meu_time)} "
                    f"derrubadas pelo seu time; {st.get('damageDealtToTurrets', 0):,} de dano em estruturas.")
    if linhas_o:
        secoes.append(("6. Objetivos", linhas_o))
    if longe_obj >= 2:
        pare.append((3, f"Estar longe quando eles pegaram dragão/Barão ({longe_obj}x vivo e longe). Um minuto antes, empurre a "
                        "wave e vá pro rio com o time."))

    # ------------------------------------------------ 7. dano, visão e números finais
    dano_time = sum(p["dano"] for p in aliados) or 1
    parte = eu["dano"] / dano_time
    rank = sorted(aliados, key=lambda p: -p["dano"]).index(eu) + 1
    kp = (eu["k"] + eu["a"]) / max(sum(p["k"] for p in aliados), 1)
    recebido = eu["dano_recebido"] / max(sum(p["dano_recebido"] for p in aliados), 1)
    linhas_d = [
        f"Dano em campeões: {eu['dano']:,} ({parte:.0%} do time, {rank}º do time, {eu['dano'] / minutos:,.0f}/min).",
        f"Físico {st.get('physicalDamageDealtToChampions', 0):,} · mágico {st.get('magicDamageDealtToChampions', 0):,} "
        f"· verdadeiro {st.get('trueDamageDealtToChampions', 0):,}.",
        f"Dano por ouro: {eu['dano'] / max(eu['ouro'], 1):.2f}. Participação nos abates: {kp:.0%}.",
        f"Dano recebido: {eu['dano_recebido']:,} ({recebido:.0%} do time); mitigado: {st.get('damageSelfMitigated', 0):,}; "
        f"cura: {st.get('totalHeal', 0):,}.",
        f"Maior tempo vivo: {_mm(st.get('longestTimeSpentLiving', 0) * 1000)}. Maior sequência: {st.get('largestKillingSpree', 0)}; "
        f"maior multi-abate: {st.get('largestMultiKill', 0)}.",
        f"Visão: {eu['visao']} ({eu['visao'] / minutos:.1f}/min), {eu['sentinelas']} sentinelas, "
        f"{eu['sentinelas_mortas']} destruídas.",
    ]
    if opo:
        linhas_d.append(f"{opo_nome}: {opo['k']}/{opo['d']}/{opo['a']}, {opo['dano']:,} de dano, {opo['cs']} CS, "
                        f"{opo['ouro']:,} de ouro.")
    secoes.append(("7. Dano, visão e números", linhas_d))
    if parte >= R["dano_time"]["otimo"]:
        mantenha.append((3, f"Carregou no dano: {parte:.0%} do time ({rank}º)."))
    elif parte < R["dano_time"]["baixo"] or rank >= 4:
        melhore.append((3, f"Dano baixo: {parte:.0%} do time ({rank}º). Fique vivo na luta batendo no mais perto, "
                           "do alcance máximo."))
    if kp >= R["kp"]["bom"]:
        mantenha.append((2, f"Participou de {kp:.0%} dos abates do time."))
    elif kp < R["kp"]["baixo"] and minutos >= 20:
        melhore.append((2, f"Participação baixa ({kp:.0%} dos abates): esteja nas lutas dos objetivos."))
    if st.get("damageDealtToTurrets", 0) >= 8000:
        mantenha.append((2, f"Pressão em estruturas: {st.get('damageDealtToTurrets', 0):,} de dano em torres."))
    if eu["visao"] / minutos >= R["visao_min"]["bom"]:
        mantenha.append((1, f"Boa visão: {eu['visao']} ({eu['visao'] / minutos:.1f}/min)."))
    if eu["visao"] / minutos < R["visao_min"]["baixo"]:
        melhore.append((1, f"Visão baixa ({eu['visao']}): use o trinket sempre que estiver pronto."))
    cs_min = eu["cs"] / minutos
    if cs_min >= R["cs_min"]["bom"]:
        mantenha.append((2, f"Farm do jogo todo: {cs_min:.1f} CS/min."))
    elif cs_min < R["cs_min"]["baixo"]:
        melhore.append((3, f"Farm do jogo todo: {cs_min:.1f} CS/min (meta 7+)."))

    # ------------------------------------------------ notas
    todos = sorted(jg["jogadores"], key=lambda p: -p["dano"])
    med_do = sum(p["dano"] / max(p["ouro"], 1) for p in aliados if p is not eu) / max(len(aliados) - 1, 1)
    n_imp, n_fund, n_mac = notas(dict({
        "parte_dano": parte, "rank_jogo": todos.index(eu) + 1, "kp": kp, "kda": kda,
        "dano_ouro_rel": (eu["dano"] / max(eu["ouro"], 1)) / max(med_do, 0.01), "vitoria": eu["vitoria"],
        "cs_min": cs_min, "cs10": cs_em(10, eu["pid"]) if len(frames) > 10 else None,
        "dif_cs10": (cs_em(10, eu["pid"]) - cs_em(10, opo["pid"])) if opo and len(frames) > 10 else None,
        "dif_ouro15": (pf(15, eu["pid"]).get("totalGold", 0) - pf(15, opo["pid"]).get("totalGold", 0)
                       + abates_fora_da_lane(jg, timeline, eu, opo)[3]) if opo and len(frames) > 15 else None,
        "visao_min": eu["visao"] / minutos, "controle": eu.get("controle"), "minutos": minutos},
        **dados_macro(jg, timeline, eu)))
    secoes[0][1].append(f"Notas: impacto {n_imp} (o quanto você carregou), fundamentos {n_fund} (a lane: farm "
                        f"comparado ao oponente, mortes cedo, ouro aos 15), macro {n_mac} (meio e fim de jogo: "
                        "mortes depois dos 15, ouro no bolso, objetivos, visão).")
    if todos.index(eu) == 0:
        mantenha.append((3, f"Maior dano da partida inteira: {eu['dano']:,}, dos 10 jogadores."))

    # ------------------------------------------------ veredito
    pare.sort(key=lambda x: -x[0])
    mantenha.sort(key=lambda x: -x[0])
    melhore.sort(key=lambda x: -x[0])
    if pare or melhore:
        coach.salvar_foco((pare or melhore)[0][1])
    veredito = []
    if pare:
        veredito.append(("🛑 PARE IMEDIATAMENTE", [t for _, t in pare[:5]]))
    if mantenha:
        veredito.append(("✅ MANTENHA", [t for _, t in mantenha[:5]]))
    if melhore:
        veredito.append(("📈 MELHORE", [t for _, t in melhore[:5]]))
    secoes = secoes[:1] + veredito + secoes[1:]
    fala = (f"Análise detalhada da {res.lower()} de {an.falar_nome(an.info(eu['champ'])['chave'])}: "
            f"impacto {n_imp}, fundamentos {n_fund}, macro {n_mac}.")
    if pare:
        fala += " Pare imediatamente: " + pare[0][1].split(".")[0].split(" (")[0].lower() + "."
    if mantenha:
        fala += " Mantenha: " + mantenha[0][1].split(":")[0].split(" (")[0].lower() + "."
    secoes = [(t, [numeros_br(l) for l in ls]) for t, ls in secoes]
    return {"titulo": f"Análise detalhada — {res} de {meu_nome} ({eu['k']}/{eu['d']}/{eu['a']}) — "
                      f"impacto {n_imp}, fundamentos {n_fund}, macro {n_mac}",
            "secoes": secoes, "fala": fala, "id": jg["id"]}
