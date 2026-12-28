# -*- coding: utf-8 -*-
"""
Leitura ao vivo da partida pela API oficial do jogo (Live Client Data, porta 2999).
Mostra só o que você já vê no TAB/tela de carregamento: runas, feitiços e itens.
Com isso dá dicas de lane pelas runas do ADC/suporte deles e ajusta a build conforme o que eles compram.
"""
import json
import os
import re
import ssl
import time
import unicodedata
import sys
import urllib.request

from coach import art

URL = "https://127.0.0.1:2999/liveclientdata/allgamedata"

RUNAS_PADRAO = [
    {"ids": [8005], "nomes": ["Press the Attack", "Pressione o Ataque"], "adc": "troca explosiva em 3 ataques: não aceite troca longa no começo da lane.", "sup": None},
    {"ids": [8008], "nomes": ["Lethal Tempo", "Ritmo Fatal"], "adc": "fica forte em luta longa: troque curto e saia.", "sup": None},
    {"ids": [8021], "nomes": ["Fleet Footwork", "Agilidade nos Pés"], "adc": "tem cura e fuga: difícil de matar cedo, foque no farm e na pressão de torre.", "sup": None},
    {"ids": [8010], "nomes": ["Conqueror", "Conquistador"], "adc": "ganha luta longa: troque curto.", "sup": "ganha luta longa: troque curto."},
    {"ids": [8112], "nomes": ["Electrocute", "Eletrocutar"], "adc": "burst rápido: guarde Barreira/flash pro all-in.", "sup": "burst e poke: fique atrás dos minions."},
    {"ids": [8128], "nomes": ["Dark Harvest", "Colheita Sombria"], "adc": "pune quem fica com pouca vida: volte pra base cedo.", "sup": "pune vida baixa: volte pra base cedo."},
    {"ids": [9923], "nomes": ["Hail of Blades", "Chuva de Lâminas"], "adc": "all-in rápido: respeite o nível 2 e o 6.", "sup": "engage com burst rápido: não fique na frente da wave."},
    {"ids": [8369], "nomes": ["First Strike", "Primeiro Ataque"], "adc": "ganha ouro trocando primeiro: não deixe ele abrir as trocas de graça.", "sup": "poke cedo: respeite a primeira troca."},
    {"ids": [8229], "nomes": ["Arcane Comet", "Cometa Arcano"], "adc": "poke constante: fique atrás da wave e compre poção.", "sup": "suporte de poke: fique atrás dos minions e compre poção."},
    {"ids": [8214], "nomes": ["Summon Aery", "Invocar Aery"], "adc": "poke e escudo: trocas curtas são dele.", "sup": "encantador/poke: trocas curtas são deles, espere o all-in do seu suporte."},
    {"ids": [8230], "nomes": ["Phase Rush", "Rapidez de Fase"], "adc": "kita e foge fácil: não gaste tudo perseguindo.", "sup": "foge fácil: não persiga."},
    {"ids": [8437], "nomes": ["Grasp of the Undying", "Aperto dos Mortos-Vivos"], "adc": None, "sup": "tanque de troca longa: não fique perto dele."},
    {"ids": [8439], "nomes": ["Aftershock", "Pós-choque"], "adc": None, "sup": "suporte de engage: respeite o alcance do engage e não fique na frente da wave."},
    {"ids": [8465], "nomes": ["Guardian", "Guardião"], "adc": None, "sup": "protege o ADC deles: foque quem estiver sem escudo."},
    {"ids": [8351], "nomes": ["Glacial Augment", "Incursão Glacial"], "adc": "slow forte: cuidado com o combo do suporte.", "sup": "muito slow: cuidado com o combo."},
    {"ids": [8360], "nomes": ["Unsealed Spellbook", "Grimório Desselado"], "adc": "troca de feitiço durante o jogo: fique de olho no que ele pega.", "sup": "troca de feitiço: fique de olho."},
    {"ids": [], "nomes": ["Deathfire Touch"], "adc": "dano contínuo nas trocas: não fique trocando por muito tempo.", "sup": "dano contínuo: evite trocas longas."},
    {"ids": [], "nomes": ["Stormraider's Surge"], "adc": "explode e corre: respeite o burst e não persiga.", "sup": "burst com velocidade: não persiga."},
]

FEITICOS_PADRAO = [
    {"chave": "SummonerDot", "quem": "bot", "texto": "{champ} com Incendiar: querem all-in cedo. Cuidado no nível 2–3; Barreira ajuda."},
    {"chave": "SummonerExhaust", "quem": "bot", "texto": "{champ} com Exaustão: seu dano cai no all-in, guarde o flash."},
    {"chave": "SummonerHaste", "quem": "adc", "texto": "{champ} com Fantasma: não persiga, ele vai te alcançar ou fugir."},
    {"chave": "SummonerBoost", "quem": "adc", "texto": "{champ} com Purificar: o CC do seu suporte pode ser limpo, espere o feitiço sair."},
    {"chave": "SummonerTeleport", "quem": "bot", "texto": "{champ} com Teleporte: pode chegar reforço do nada na bot."},
]

ANTICURA = ["Lembrete Mortal", "Mortal Reminder", "Chamado do Carrasco", "Executioner's Calling", "Morellonomicon",
            "Orbe do Oblívio", "Oblivion Orb", "Chempunk", "Quimiopunk"]
# anti-cura que um ALIADO pode ter (item = conta 1; Incendiar = conta meio, só corta enquanto queima)
ANTICURA_TIME = ANTICURA + ["Armadura de Espinhos", "Thornmail", "Colete de Espinhos", "Bramble Vest",
                            "Lâmina de Quimiopunk", "Chempunk Chainsword"]
CURA_INIMIGA = ["Céu Partido", "Sundered Sky", "Semblante Espiritual", "Spirit Visage", "Sedenta por Sangue",
                "Bloodthirster", "Hidra Voraz", "Ravenous Hydra", "Criador de Fendas", "Riftmaker", "Ampulheta",
                "Fio da Noite"]


# o que comprar pra cada ameaça: pelo CÓDIGO do item (não muda com o idioma do client); o nome é só reserva
ALVOS = {
    "pen": {"AD": [3036, "Lembranças do Lorde Dominik", "Lord Dominik's Regards"], "AP": [3135, "Cajado do Vazio", "Void Staff"],
            "cat": "penetracao"},
    "cura": {"AD": [3033, "Lembrete Mortal", "Mortal Reminder"], "AP": [3165, "Morellonomicon"], "cat": "anticura"},
    "defensivo": {"AD": [3026, "Anjo Guardião", "Guardian Angel"], "AP": [3157, "Ampulheta de Zhonya", "Zhonya's Hourglass"],
                  "cat": "defensivo"},
    "rm": {"AD": [3156, "Presa de Malmortius", "Maw of Malmortius"], "AP": [3102, "Véu da Banshee", "Banshee's Veil"],
           "cat": "resist_magica"},
    "qss": {"AD": [3139, "Cimitarra Mercurial", "Mercurial Scimitar"], "AP": [3157, "Ampulheta de Zhonya", "Zhonya's Hourglass"],
            "cat": "qss"},
}
# ults que te prendem sem chance de reagir: só a Mercurial (ou Zhonya, se AP) salva
# família do Último Sussurro: o jogo só deixa UM (Dominik ou Lembrete Mortal). Com um deles,
# o anti-cura de ADC vira só o Chamado do Carrasco, e o Lembrete já conta como penetração.
SUSSURRO = {3036, 3033, 3035}
SUSSURRO_NOMES = ["Dominik", "Lembrete Mortal", "Mortal Reminder", "Último Sussurro", "Last Whisper"]
URGENTE = 4  # urgência a partir da qual o item de situação fura o núcleo (entra já no próximo item)
SUPRESSAO = {"malzahar","mordekaiser", "skarner", "warwick", "urgot"}
# itens deles que mudam o seu jogo (pelo nome; vale pt-BR e inglês)
ITENS_AVISO = [
    {"nomes": ["Presságio de Randuin", "Randuin"], "quando": "crit",
     "fala": "{O} {champ} comprou Randuin: seu crítico rende menos nesse alvo, bata em outro se der."},
    {"nomes": ["Armadura de Espinhos", "Thornmail"], "quando": "cura",
     "fala": "{O} {champ} comprou Armadura de Espinhos: bater nesse alvo corta sua cura."},
    {"nomes": ["Coração Congelado", "Frozen Heart"], "quando": "sempre",
     "fala": "{O} {champ} comprou Coração Congelado: perto desse alvo seu ataque fica mais lento."},
    {"nomes": ["Anjo Guardião", "Guardian Angel"], "quando": "carry",
     "fala": "{O} {champ} tem Anjo: depois que reviver, não gaste tudo de novo, espere a segunda vida."},
    {"nomes": ["Cimitarra Mercurial", "Mercurial Scimitar", "Faixa de Mercúrio", "Quicksilver Sash"], "quando": "sempre",
     "fala": "{O} {champ} tem Mercurial: o CC do seu time pode ser limpo, espere ela ser usada pra prender de novo."},
    {"nomes": ["Ampulheta de Zhonya", "Zhonya"], "quando": "sempre",
     "fala": "{O} {champ} tem Zhonya: quando ficar dourado, não gaste skill, espere sair."},
    {"nomes": ["Arco-escudo Imortal", "Immortal Shieldbow"], "quando": "sempre",
     "fala": "{O} {champ} tem Arco-escudo: o primeiro burst vira escudo, a luta com ele é mais longa."},
    {"nomes": ["Véu da Banshee", "Banshee"], "quando": "sempre",
     "fala": "{O} {champ} tem Banshee: a primeira skill nesse alvo é bloqueada, gaste uma barata antes."},
    {"nomes": ["Lembrete Mortal", "Mortal Reminder", "Quimiopunk", "Chempunk"], "quando": "cura",
     "fala": "{O} {champ} comprou anti-cura: sua cura vai render menos nas lutas."},
]
# como a voz chama cada item (do jeito que se fala no jogo). Dá pra completar no regras.json -> "apelidos_itens".
APELIDOS_ITENS = {
    3031: "o Gume", 3153: "a Espada do Rei", 6676: "a Coletora", 6672: "o Kraken", 3046: "a Dançarina",
    3094: "o Canhão", 3085: "o Furacão", 3072: "a Sedenta", 3036: "o Dominik", 3033: "o Lembrete",
    6675: "a Navori", 3124: "a Guinsoo", 3123: "o Chamado do Carrasco", 3035: "o Último Sussurro",
    3026: "o Anjo", 6673: "o Arco-escudo", 3157: "a Zhonya", 3135: "o Cajado do Vazio", 3165: "o Morello",
    3916: "o Orbe", 3156: "a Malmortius", 3102: "a Banshee", 3139: "a Cimitarra", 3091: "o Fim da Razão",
    1038: "a B.F.", 2523: "a Hexótica", 6697: "a Húbris", 3071: "o Cutelo Negro", 3161: "a Lança de Shojin",
    3087: "a Statikk", 3042: "a Muramana", 3070: "a Lágrima", 6665: "o Jak'Sho", 2503: "a Tocha",
    3095: "o Stormrazor", 3032: "a Yun Tal", 3004: "a Manamune", 3078: "a Trinity", 3115: "o Nashor", 3118: "a Malignância",
    3047: "as Galvanizadas", 3155: "o Bebedor de Feitiços", 3140: "a Faixa de Mercúrio", 3111: "os Passos de Mercúrio",
    6655: "o Luden", 4645: "a Chama Sombria", 3089: "o Rabadon", 3302: "a Terminus", 3508: "o Ceifador", 6694: "o Rancor",
}
# itens de dano de ADC, na ordem em que costumam ser fechados (pra fase núcleo: "já pode fechar o Gume")
NUCLEO_ADC = [3031, 6676, 3153, 6672, 3046, 3094, 3085, 6675, 3124, 3072, 3508, 3302, 6694]
# versão barata (só o componente) pra quando a ameaça aperta antes da hora dos itens de situação
ALVOS_BARATOS = {"cura": {"AD": [3123, "Chamado do Carrasco", "Executioner's Calling"], "AP": [3916, "Orbe do Oblívio", "Oblivion Orb"]}}
# defesa BARATA pra quando a ameaça aperta antes do 3º item: o defensivo completo (Anjo, Malmortius,
# Mercurial) no 2º item tira dano demais do ADC; isso aqui segura sem atrasar o núcleo
DEFESA_BARATA = {
    "defensivo": {"AD": [3047, "Botas Galvanizadas", "Plated Steelcaps"], "AP": [3047, "Botas Galvanizadas", "Plated Steelcaps"]},
    "rm": {"AD": [3155, "Bebedor de Feitiços", "Hexdrinker"], "AP": [3111, "Passos de Mercúrio", "Mercury's Treads"]},
    "qss": {"AD": [3140, "Faixa de Mercúrio", "Quicksilver Sash"], "AP": [3140, "Faixa de Mercúrio", "Quicksilver Sash"]},
}
COND_ALVO = {"cura": "cura", "tanque": "pen", "mergulho": "defensivo", "ap": "rm", "ad": "defensivo"}
CAT_NOMES = {
    "penetracao": ["Dominik", "Último Sussurro", "Last Whisper", "Lembrete Mortal", "Mortal Reminder",
                   "Cajado do Vazio", "Void Staff", "Rompe-céu",
                   "Serylda", "Rancor"],
    "anticura": ANTICURA,
    "defensivo": ["Anjo Guardião", "Guardian Angel", "Arco-escudo", "Shieldbow", "Zhonya", "Cimitarra Mercurial",
                  "Mercurial", "Malmortius", "Banshee", "Dança da Morte", "Death's Dance"],
    "resist_magica": ["Malmortius", "Cimitarra Mercurial", "Mercurial", "Banshee", "Fim da Razão", "Wit's End"],
    "qss": ["Cimitarra Mercurial", "Mercurial", "Zhonya"],
}


def _tenho(nomes_itens, cat):
    """Você já tem algum item dessa categoria? (pelos nomes dos seus itens, já normalizados)"""
    return any(_n(x) in n for n in nomes_itens for x in CAT_NOMES.get(cat, []))


# tempos dos objetivos (em segundos de jogo). Ficam também no regras.json ("objetivos"),
# pra dar pra corrigir num patch sem mexer no código.
OBJETIVOS_PADRAO = {"dragao_inicio": 300, "dragao_respawn": 300, "anciao_respawn": 360,
                    "barao_inicio": 1500, "barao_respawn": 360}
DRAGOES = {"Fire": "infernal", "Water": "oceano", "Earth": "montanha", "Air": "nuvem",
           "Hextech": "hextec", "Chemtech": "quimtec", "Elder": "ancião"}
MULTI = {2: "Double kill!", 3: "Triple kill!", 4: "Quadra kill! Vai que é sua!", 5: "PENTA KILL! Que jogada!"}


def _mmss(seg):
    seg = max(int(seg), 0)
    return f"{seg // 60}:{seg % 60:02d}"


def _n(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def dica_contra(contra, meu, nome, grupos, modo):
    """Como jogar contra 'nome' com o SEU campeão 'meu' (regras.json, "contra").
    modo "lane" (começo da partida) ou "forte" (quando ele está carregando; sem 'forte', usa a de lane).
    Junta: a dica do campeão + a dica só pro seu ADC ('com') + o que o seu kit responde à habilidade
    'chave' dele (escudo bloqueia, 'corta' para quem entra, fuga depois do combo). None se não tiver nada."""
    contra = contra or {}
    c = next((v for k, v in contra.items() if not k.startswith("_") and _n(k) == _n(nome)), None)
    if not c:
        return None
    base = c.get(modo) or (c.get("lane") if modo == "forte" else None)
    if not base:
        return None
    partes = [base]
    especial = next((v for k, v in (c.get("com") or {}).items() if _n(k) == _n(meu)), None)
    if especial:
        partes.append(especial)
    kit = next((v for k, v in (contra.get("_meu_kit") or {}).items() if _n(k) == _n(meu)), None) or {}
    chave = c.get("chave")
    if chave and not especial:
        entra = bool({"engage", "mergulho"} & set(grupos or ()))
        if kit.get("escudo"):
            partes.append(f"Guarde o seu {kit['escudo']} pro {chave}.")
        elif kit.get("corta") and entra:
            partes.append(f"Use o seu {kit['corta']} quando {art(nome)} {nome} entrar.")
        elif kit.get("fuga"):
            partes.append(f"Guarde o seu {kit['fuga']} pra depois do {chave}.")
    return " ".join(partes)


def e_aram(dados):
    """Partida no Abismo Uivante (ARAM normal ou Caos/Mayhem), pela API ao vivo."""
    gd = (dados or {}).get("gameData") or {}
    return "ARAM" in str(gd.get("gameMode", "")).upper() or gd.get("mapNumber") == 12


# quem ameaça mais primeiro (pra ordem das dicas no ARAM, onde o time deles inteiro está na sua frente)
ORDEM_AMEACA = ("mergulho", "engage", "poke")


FALAS_HUMOR_PADRAO = {}   # preenchido pelo assistente_draft (frases da voz dinâmica)


class AoVivo:
    def __init__(self, regras, analise):
        self.analise = analise
        cfg = regras.get("ao_vivo", {})
        self.runas = cfg.get("runas", RUNAS_PADRAO)
        self.feiticos = cfg.get("feiticos", FEITICOS_PADRAO)
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False   # certificado próprio do jogo, só em 127.0.0.1
        self.ctx.verify_mode = ssl.CERT_NONE
        self.alertas = set()
        self.obj = {**OBJETIVOS_PADRAO, **regras.get("objetivos", {})}
        self.apelidos_itens = {int(k): v for k, v in (regras.get("apelidos_itens") or {}).items() if str(k).isdigit()}
        self.nucleos = {_n(k): v for k, v in (regras.get("nucleo") or {}).items() if not k.startswith("_")}
        self.contra = regras.get("contra") or {}
        self.dicas_aram = (regras.get("aram") or {}).get("dicas") or []
        self.aram = False
        self.cfg = {}
        self.nova_partida()

    def plano_nucleo(self, chave_champ, contexto, meus_ids=()):
        """Núcleo do campeão adaptado à partida: [(etapa, item escolhido, motivo da troca ou None, já tem?)]."""
        plano = []
        for n, etapa in enumerate(self.nucleos.get(chave_champ, []), 1):
            item, motivo = etapa["padrao"], None
            alt = etapa.get("alternativo")
            if alt and alt in meus_ids:
                item = alt
            elif alt and etapa["padrao"] not in meus_ids:
                bate = [c for c in etapa.get("alt_quando", []) if c in contexto]
                if bate:
                    item = alt
                    motivo = {"na_frente": "você está na frente", "atras": "você está atrás",
                              "poucos_tanques": "eles têm pouco tanque", "muitos_tanques": "eles têm muito tanque"}[bate[0]]
            plano.append((n, item, motivo, item in meus_ids))
        return plano

    def nova_partida(self):
        """Zera o que a narração lembra (chamado no começo de cada partida)."""
        self.alertas = set()
        self.ultimo_evento = -1
        self.avisados = set()
        self.cooldown = {}
        self.morto = False
        self.nivel = 0
        self.log = None
        self.alvos_vivos = []
        self.ouro_avisado = {}
        self.morto_ouro = False
        self.motivos = {}          # por que cada item de situação entrou ("o Malphite tem 2 itens de armadura")
        self.diagnostico = None    # ("sobreviver", "você morreu 3 vezes pro Zed") ou None (precisa de dano)
        self.ultimo_rec = 0
        self.estado_vivos = None
        self.anticura_time = []
        self.ignorados = set()     # item de situação que você preferiu não fazer (comprou outro lendário no lugar)
        self.vezes_comp = {}       # quantas vezes já sugeriu componente pra cada item (máx. 2)
        self.lend_antes = 0
        self.alvo_sit = None
        self.rec_falada = {}     # quando cada mudança de build foi falada (pra não repetir o motivo logo depois)
        self.urgencia = {}         # quão urgente é cada item de situação (>= URGENTE fura o núcleo)
        self.armadura_deles = 0    # itens de armadura fechados pelo time deles (muda o núcleo pra 'muitos tanques')
        self.ultimo_aviso_compra = 0
        self.ameaca_forte = None   # ficha de quem está carregando o time deles (pra dica de como jogar contra)
        self.humor = "coach"       # voz dinâmica: coach -> calma (morrendo/atrás) ou provocante (embalado)
        self.mortes_vistas = []    # quando cada morte sua foi vista (pra "morreu 2 vezes em 4 minutos")
        self.falas_humor = 0
        self.humor_lido = False    # 1ª leitura da partida (se abriu no meio do jogo, o passado não conta)

    def _registrar(self, t, texto):
        """Guarda o que o jogo mandou e o que a assistente falou em logs/partida_*.txt,
        pra dar pra entender depois por que ela falou alguma coisa."""
        try:
            if not self.log:
                base = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))
                pasta = os.path.join(base, "logs")
                os.makedirs(pasta, exist_ok=True)
                self.log = os.path.join(pasta, time.strftime("partida_%Y-%m-%d_%H-%M.txt"))
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(f"[{_mmss(t)}] {texto}\n")
        except Exception:
            pass

    def _rearmar(self, iid, ouro, custo, itens_client):
        """Libera um novo aviso de compra do item só depois que você GASTOU o ouro
        (o ouro caiu abaixo do que foi avisado). Antes era 40% do item, e com componente
        de ~1000 num item de ~3000 isso repetia a mesma frase a cada leitura."""
        aviso = self.ouro_avisado.get(iid)
        if aviso is None:
            return
        limite = custo if aviso == "inteiro" else (itens_client.get(aviso) or {}).get("preco", 0)
        if ouro < limite:
            self.ouro_avisado.pop(iid, None)

    def _pode(self, chave, segundos):
        agora = time.time()
        if agora - self.cooldown.get(chave, -1e9) < segundos:
            return False
        self.cooldown[chave] = agora
        return True

    def humor_do_jogo(self, dados, meu_campeao=None):
        """Voz dinâmica: lê o seu placar (e o do time) e diz em que clima a voz deve estar.
        Devolve (humor, frase curta ou None). Só fala na VIRADA de clima, com pausa de 2 min entre falas:
        nada de narrar o jogo inteiro."""
        eu = self._quem_sou(dados, meu_campeao)
        if not eu:
            return self.humor, None
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        sc = eu.get("scores") or {}
        k, d, a = sc.get("kills", 0), sc.get("deaths", 0), sc.get("assists", 0)
        while len(self.mortes_vistas) < d:   # abriu com o jogo rolando: mortes antigas não contam como recentes
            self.mortes_vistas.append(t if self.humor_lido or t < 90 else -999)
        self.humor_lido = True
        recentes = sum(1 for x in self.mortes_vistas if t - x <= 240)
        jogadores = dados.get("allPlayers", [])
        nos = sum((j.get("scores") or {}).get("kills", 0) for j in jogadores if j.get("team") == eu.get("team"))
        eles = sum((j.get("scores") or {}).get("kills", 0) for j in jogadores if j.get("team") != eu.get("team"))
        if recentes >= 2 or d - k >= 3 or (eles - nos >= 8 and d >= k):
            novo = "calma"
        elif (k + a / 2) - d >= 4 or (k >= 3 and d == 0) or (nos - eles >= 8 and k >= d):
            novo = "provocante"
        elif self.humor != "coach" and abs((k + a / 2) - d) <= 1 and recentes == 0:
            novo = "coach"         # jogo equilibrou: volta ao normal, sem falar nada
        else:
            novo = self.humor
        if novo == self.humor:
            return self.humor, None
        self.humor = novo
        if novo == "coach" or not self._pode("humor", 120):
            return novo, None
        frases = FALAS_HUMOR_PADRAO.get(novo) or []
        self.falas_humor += 1
        return novo, (frases[(self.falas_humor - 1) % len(frases)] if frases else None)

    def _quem_sou(self, dados, meu_campeao=None):
        jogadores = dados.get("allPlayers", [])
        ativo = dados.get("activePlayer") or {}
        ids = {ativo.get("riotId"), ativo.get("summonerName")} - {None, ""}
        eu = next((j for j in jogadores if {j.get("riotId"), j.get("summonerName")} & ids), None)
        if not eu and meu_campeao:
            eu = next((j for j in jogadores if self._champ(j)["chave"] == meu_campeao), None)
        return eu

    def ler(self):
        try:
            with urllib.request.urlopen(URL, context=self.ctx, timeout=3) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            return None

    def _runa(self, jogador):
        k = (jogador.get("runes") or {}).get("keystone") or {}
        for r in self.runas:
            if k.get("id") in r["ids"] or _n(k.get("displayName", "")) in {_n(x) for x in r["nomes"]}:
                return r, k.get("displayName") or r["nomes"][-1]
        return None, k.get("displayName")

    def _feiticos(self, jogador):
        s = jogador.get("summonerSpells") or {}
        return " ".join((s.get(k) or {}).get("rawDisplayName", "") for k in ("summonerSpellOne", "summonerSpellTwo"))

    def _champ(self, jogador):
        """Liga o campeão da API ao vivo com os dados do client (pelo nome interno)."""
        bruto = jogador.get("rawChampionName", "").replace("game_character_displayname_", "")
        chave = _n(bruto or jogador.get("championName", ""))
        for cid, c in self.analise.fonte.campeoes().items():
            if _n(c.get("alias", "")) == chave or _n(c.get("name", "")) == chave \
                    or _n(c.get("name", "")) == _n(jogador.get("championName", "")):
                return self.analise.info(cid)
        return {"nome": jogador.get("championName", "?"), "chave": chave, "funcoes": set(), "grupos": set(),
                "dano": "AD"}

    def analisar(self, dados, meu_campeao=None, itens_client=None):
        """Devolve seções pra janela e falas (cada fala só uma vez por partida)."""
        itens_client = itens_client or {}
        jogadores = dados.get("allPlayers", [])
        eu = self._quem_sou(dados, meu_campeao)
        if not eu:
            return {"secoes": [], "falas": []}
        inimigos = [j for j in jogadores if j.get("team") != eu.get("team")]
        info_eu = self._champ(eu)
        secoes, falas = [], []
        self.aram = e_aram(dados)

        # --- runas e feitiços da bot deles
        minha_pos = eu.get("position") or ""
        if self.aram:
            adc = sup = None   # ARAM: sem rota; as dicas vão pro time deles inteiro (mais abaixo)
        elif minha_pos in ("TOP", "MIDDLE", "JUNGLE"):
            # caiu em outra rota: lê o seu oponente direto (o texto de 'adc' serve pra qualquer duelo)
            adc = next((j for j in inimigos if j.get("position") == minha_pos), None)
            sup = None
        else:
            adc = next((j for j in inimigos if j.get("position") == "BOTTOM"), None) or \
                next((j for j in inimigos if self._champ(j)["chave"] in self.analise.match), None)
            sup = next((j for j in inimigos if j.get("position") == "UTILITY"), None)
        linhas = []
        for j, papel in ((adc, "adc"), (sup, "sup")):
            if not j:
                continue
            ci = self._champ(j)
            r, nome_runa = self._runa(j)
            if r and r.get(papel):
                linhas.append(f"{ci['nome']} de {nome_runa}: {r[papel]}")
            elif nome_runa:
                linhas.append(f"{ci['nome']} de {nome_runa}.")
            raw = self._feiticos(j)
            for f in self.feiticos:
                if f["chave"] in raw and (f["quem"] == "bot" or f["quem"] == papel):
                    linhas.append(f["texto"].format(champ=ci["nome"]))
        # assassinos com runa de burst (meio e selva)
        for j in inimigos:
            if j in (adc, sup):
                continue
            ci = self._champ(j)
            r, nome_runa = self._runa(j)
            if r and r["ids"] and r["ids"][0] in (8112, 8128, 9923, 8369) and "mergulho" in ci["grupos"]:
                linhas.append(f"{ci['nome']} de {nome_runa}: burst na backline, fique perto do time.")
        if linhas:
            secoes.append(("Runas e feitiços deles", linhas))
            if "runas" not in self.alertas:
                self.alertas.add("runas")
                primeira = linhas[0].rstrip(".")
                if ":" in primeira:
                    quem, resto = primeira.split(":", 1)
                    primeira = quem + ", " + resto.split(":")[-1].strip()
                falas.append(primeira)

        # --- como jogar contra o ADC e o suporte deles (com o seu campeão): na janela até os 15 min,
        # falado uma vez no começo
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        contra_l, contra_f = [], []
        for j in (adc, sup):
            if not j:
                continue
            ci = self._champ(j)
            d = dica_contra(self.contra, info_eu["nome"], ci["nome"], ci.get("grupos"), "lane")
            if d:
                contra_l.append(f"{ci['nome']}: {d}")
                contra_f.append(f"Contra {art(ci['nome'])} {ci['nome']}: {d}")
        if self.aram:
            # o time deles inteiro: quem entra em você primeiro, depois o poke
            def peso(j):
                g = self._champ(j).get("grupos") or set()
                return next((n for n, x in enumerate(ORDEM_AMEACA) if x in g), len(ORDEM_AMEACA))
            for j in sorted(inimigos, key=peso):
                ci = self._champ(j)
                d = dica_contra(self.contra, info_eu["nome"], ci["nome"], ci.get("grupos"), "forte")
                if d:
                    contra_l.append(f"{ci['nome']}: {d}")
                    if len(contra_f) < 2 and peso(j) < len(ORDEM_AMEACA):   # fala só as 2 maiores ameaças
                        contra_f.append(f"Cuidado com {art(ci['nome'])} {ci['nome']}: {d}")
            if t < 300 and self.dicas_aram:
                secoes.append(("Dicas de ARAM", self.dicas_aram))
        if contra_l and (t < 900 or self.aram):
            secoes.append(("Como jogar contra" + (" (time deles)" if self.aram else ""), contra_l))
        if contra_f and "contra_lane" not in self.alertas:
            self.alertas.add("contra_lane")
            falas += contra_f

        # --- build ao vivo: lê o que CADA inimigo comprou, quem está carregando o time deles,
        # e reordena o que você precisa. Não fica preso ao núcleo: ameaça grande passa na frente.
        r = self.ler_build_deles(dados, eu, info_eu, inimigos, itens_client)
        if r["linhas"]:
            secoes.append(("Build ao vivo", r["linhas"]))
        # --- quem está forte do lado deles e como jogar contra ele com o que você tem
        f = self.ameaca_forte
        if f:
            d = dica_contra(self.contra, info_eu["nome"], f["nome"], f["ci"].get("grupos"), "forte")
            if d:
                secoes.append((f"{f['nome']} tá forte ({f['k']}/{f['d']})", [d]))
                marca = ("forte", f["ci"]["chave"])
                if marca not in self.alertas and not r["falas"] and t >= 150:
                    self.alertas.add(marca)
                    r["falas"].append(f"{art(f['nome'], 'O')} {f['nome']} tá forte. {d}")
                    self._registrar(t, f"falou (contra): {r['falas'][-1]}")
        return {"secoes": secoes, "falas": falas, "falas_build": r["falas"]}

    def ler_build_deles(self, dados, eu, info_eu, inimigos, itens_client):
        """Ficha de cada inimigo pelos itens fechados (igual ao TAB) e o que isso pede na sua build.
        Preenche self.alvos_vivos (na ordem de urgência), self.motivos e self.urgencia, que o ouro() usa
        pra escolher o próximo item. Devolve linhas pra janela e falas novas (cada coisa uma vez)."""
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        tipo = "AP" if info_eu.get("dano") == "AP" else "AD"
        sou_ap = tipo == "AP"

        def info_item(iid):
            d = itens_client.get(iid) or {}
            return set(d.get("categorias", [])), d.get("preco", 0), d.get("nome", "")

        meus = [info_item(i.get("itemID")) for i in eu.get("items", [])]
        meus_nomes = [_n(n) for _, _, n in meus]
        tenho_crit = any("CriticalStrike" in c for c, p, _ in meus if p >= 2200) or tipo == "AD"
        tenho_cura = any({"LifeSteal", "SpellVamp"} & c for c, p, _ in meus if p >= 2200)

        fichas = []
        for j in inimigos:
            ci = self._champ(j)
            sc = j.get("scores") or {}
            f = {"j": j, "ci": ci, "nome": ci["nome"], "k": sc.get("kills", 0), "d": sc.get("deaths", 0),
                 "arm": 0, "rm": 0, "cura": 0, "ap": 0, "ad": 0, "lend": 0, "valor": 0, "nomes_itens": []}
            for it in j.get("items", []):
                c, preco, nome = info_item(it.get("itemID"))
                f["valor"] += preco
                if preco < 2200 or "Boots" in c:
                    continue
                f["lend"] += 1
                f["nomes_itens"].append(nome)
                f["arm"] += "Armor" in c
                f["rm"] += "SpellBlock" in c
                f["cura"] += bool({"LifeSteal", "SpellVamp"} & c) or any(_n(x) in _n(nome) for x in CURA_INIMIGA)
                f["ap"] += "SpellDamage" in c
                f["ad"] += bool({"Damage", "CriticalStrike"} & c)
            f["dano"] = "AP" if f["ap"] > f["ad"] else "AD" if f["ad"] > f["ap"] else ci.get("dano", "AD")
            # o quanto ele está carregando: itens + placar
            f["perigo"] = f["valor"] / 1000 + (f["k"] - f["d"]) * 0.7
            fichas.append(f)
        if not fichas:
            return {"linhas": [], "falas": []}

        recs = {}  # chave -> (urgência, motivo)

        def pede(chave, urg, motivo):
            if chave not in recs or urg > recs[chave][0]:
                recs[chave] = (urg, motivo)

        # 1) resistência: olha quem empilhou, não só o total do time
        res = "rm" if sou_ap else "arm"
        nome_res = "resistência mágica" if sou_ap else "armadura"
        total_res = sum(f[res] for f in fichas)
        self.armadura_deles = sum(f["arm"] for f in fichas)
        top_res = max(fichas, key=lambda f: f[res])
        if not _tenho(meus_nomes, "penetracao") and (total_res >= 3 or top_res[res] >= 2):
            n = top_res[res]
            motivo = f"{art(top_res['nome'])} {top_res['nome']} tem {n} {'itens' if n > 1 else 'item'} de {nome_res}"
            if total_res > n:
                motivo += f" e o time deles {total_res}"
            pede("pen", 1.5 + total_res * 0.6 + n * 0.5, motivo)

        # 2) cura: itens de roubo de vida + campeões que se curam e estão bem
        cura_itens = sum(f["cura"] for f in fichas)
        curandeiros = [f for f in fichas if "cura" in f["ci"]["grupos"] and f["k"] - f["d"] >= 1]
        # seu time já corta cura? Então seu ouro vai pra dano (a não ser que a cura deles esteja absurda)
        fontes_time, quem_corta = 0.0, []
        for j in dados.get("allPlayers", []):
            if j.get("team") != eu.get("team") or j is eu:
                continue
            nomes_j = [_n((itens_client.get(it.get("itemID")) or {}).get("nome", "")) for it in j.get("items", [])]
            if any(_n(x) in n for n in nomes_j for x in ANTICURA_TIME):
                fontes_time += 1
                quem_corta.append(j.get("championName", "?"))
            elif "SummonerDot" in self._feiticos(j):
                fontes_time += 0.5
                quem_corta.append(f"{j.get('championName', '?')} (Incendiar)")
        impossivel = cura_itens >= 4 or any(f["k"] - f["d"] >= 6 for f in curandeiros)
        self.anticura_time = quem_corta if fontes_time >= 1 else []
        if not _tenho(meus_nomes, "anticura") and (cura_itens >= 2 or curandeiros and cura_itens >= 1
                                                    or len(curandeiros) >= 2) and (fontes_time < 1 or impossivel):
            quem = max(fichas, key=lambda f: f["cura"] * 2 + ("cura" in f["ci"]["grupos"]) + f["perigo"] / 5)
            motivo = f"{art(quem['nome'])} {quem['nome']} se cura muito"
            if fontes_time >= 1:
                motivo += ", tanto que só o anti-cura do seu time não segura"
            pede("cura", 1 + cura_itens + len(curandeiros), motivo)

        # 3) quem está carregando o time deles e que tipo de dano ele dá
        ameaca = max(fichas, key=lambda f: f["perigo"])
        kd = ameaca["k"] - ameaca["d"]
        # pra dica "como jogar contra": só quando ele se destaca de verdade (placar, ou bem à frente em itens)
        segundo = max([f["perigo"] for f in fichas if f is not ameaca] or [0])
        placar = max(fichas, key=lambda f: (f["k"] - f["d"], f["perigo"]))
        if placar["k"] - placar["d"] >= 3:
            self.ameaca_forte = placar
        elif ameaca["lend"] >= 2 and ameaca["perigo"] - segundo >= 2.5:
            self.ameaca_forte = ameaca
        else:
            self.ameaca_forte = None
        if kd >= 3 or (ameaca["lend"] >= 2 and ameaca["perigo"] >= 7):
            urg = 1.5 + kd * 0.5
            if ameaca["dano"] == "AP" and not _tenho(meus_nomes, "resist_magica"):
                pede("rm", urg, f"{art(ameaca['nome'])} {ameaca['nome']} tá forte e o dano é mágico")
            elif ameaca["dano"] != "AP" and ("mergulho" in ameaca["ci"]["grupos"] or kd >= 5) \
                    and not _tenho(meus_nomes, "defensivo"):
                pede("defensivo", urg, f"{art(ameaca['nome'])} {ameaca['nome']} tá forte e vai em você")
        # ult de supressão nas mãos de alguém que está bem
        for f in fichas:
            if f["ci"]["chave"] in SUPRESSAO and f["k"] - f["d"] >= 2 and not _tenho(meus_nomes, "qss"):
                pede("qss", 2 + (f["k"] - f["d"]) * 0.4, f"a ult {art(f['nome'], 'do')} {f['nome']} te prende e só a "
                     + ("Zhonya" if sou_ap else "Mercurial") + " escapa")
        # você morrendo demais: QUEM está te matando decide o item (a pergunta "do que eu preciso?")
        sc_eu = eu.get("scores") or {}
        mapa = {}
        for j in dados.get("allPlayers", []):
            for k in ("riotIdGameName", "summonerName", "riotId", "championName"):
                if j.get(k):
                    mapa[_n(str(j[k]).split("#")[0])] = j
        mortes_por = {}
        for ev in (dados.get("events") or {}).get("Events", []) or []:
            if ev.get("EventName") == "ChampionKill" and mapa.get(_n(str(ev.get("VictimName", "")).split("#")[0])) is eu:
                assassino = mapa.get(_n(str(ev.get("KillerName", "")).split("#")[0]))
                if assassino and assassino.get("team") != eu.get("team"):
                    ch = self._champ(assassino)["chave"]
                    mortes_por[ch] = mortes_por.get(ch, 0) + 1
        self.diagnostico = None
        if mortes_por:
            ch, n = max(mortes_por.items(), key=lambda kv: kv[1])
            f = next((x for x in fichas if x["ci"]["chave"] == ch), None)
            if f and n >= 2 and sc_eu.get("deaths", 0) >= 3:
                motivo = f"você morreu {n} vezes {art(f['nome'], 'pro')} {f['nome']}"
                self.diagnostico = ("sobreviver", motivo)
                if f["dano"] == "AP" and not _tenho(meus_nomes, "resist_magica"):
                    pede("rm", 2.5 + n * 0.75, motivo + ", e o dano dele é mágico")
                elif f["dano"] != "AP" and not _tenho(meus_nomes, "defensivo"):
                    pede("defensivo", 2.5 + n * 0.75, motivo)
        if sc_eu.get("deaths", 0) - sc_eu.get("kills", 0) >= 4 and not _tenho(meus_nomes, "defensivo"):
            pede("defensivo", 2 + (sc_eu.get("deaths", 0) - sc_eu.get("kills", 0)) * 0.3,
                 "você tá morrendo muito, sobreviver vale mais que dano agora")
            self.diagnostico = self.diagnostico or ("sobreviver", "você tá morrendo muito")

        if tipo == "AD" and "pen" in recs and "cura" in recs:
            u_p, m_p = recs.pop("pen")
            u_c, m_c = recs["cura"]
            recs["cura"] = (max(u_p, u_c) + 0.5, f"{m_c} e {m_p}; o Lembrete dá anti-cura e penetração juntos")
        ordem = sorted(recs.items(), key=lambda kv: -kv[1][0])
        self.alvos_vivos = [k for k, _ in ordem]
        self.motivos = {k: m for k, (u, m) in ordem}
        self.urgencia = {k: u for k, (u, m) in ordem}

        linhas, falas = [], []
        meus_ids_b = [i.get("itemID") for i in eu.get("items", [])]
        no_nucleo = sum(1 for c, p, _ in meus if p >= 2200 and "Boots" not in c) < 2
        for chave, (urg, motivo) in ordem:
            iid, nota_item = self.item_do_alvo(chave, tipo, meus_ids_b, itens_client, nucleo=no_nucleo and urg >= URGENTE)
            adiar = False
            if not iid:   # sem versão barata possível: o defensivo completo espera o núcleo
                iid, _ = self.item_do_alvo(chave, tipo, meus_ids_b, itens_client)
                adiar = no_nucleo and chave in DEFESA_BARATA
            if nota_item:
                motivo = f"{motivo} ({nota_item})"
            nome_item = (itens_client.get(iid) or {}).get("nome") or ALVOS[chave][tipo][1]
            linhas.append(f"{nome_item}: {motivo}." + (" (urgente)" if urg >= URGENTE else ""))
            marca = ("rec", chave)
            if marca not in self.alertas and t >= 150 and not falas \
                    and time.time() - self.ultimo_rec >= 45:  # uma mudança por vez, com espaço entre elas
                self.alertas.add(marca)
                self.ultimo_rec = time.time()
                self.rec_falada[chave] = time.time()
                item_fala = self.apelido(iid, itens_client) if iid else nome_item
                if adiar:
                    falas.append(f"{item_fala[0].upper() + item_fala[1:]} como 3º item, porque {motivo}. "
                                 "Até lá, jogue mais atrás nas lutas.")
                elif urg >= URGENTE:
                    falas.append(f"Muda a build: próximo item, {item_fala}, porque {motivo}")
                else:
                    falas.append(f"Pra depois do núcleo: {item_fala}, porque {motivo}")

        if self.anticura_time and "cura" not in recs and cura_itens >= 2:
            linhas.append(f"Anti-cura: seu time já tem ({', '.join(self.anticura_time)}). Seu ouro vai pra dano.")
        # compras deles que mudam o seu jogo (só se não falou de build agora; no máximo a cada 30 s)
        for f in fichas:
            if falas:
                break
            for aviso in ITENS_AVISO:
                if not any(_n(x) in _n(n) for n in f["nomes_itens"] for x in aviso["nomes"]):
                    continue
                if aviso["quando"] == "crit" and not tenho_crit or aviso["quando"] == "cura" and not tenho_cura:
                    continue
                if aviso["quando"] == "carry" and "tanque" in f["ci"]["grupos"]:
                    continue  # Anjo em tanque não muda quem focar
                marca = ("compra", f["ci"]["chave"], aviso["nomes"][-1])
                if marca in self.alertas:
                    continue
                if time.time() - self.ultimo_aviso_compra >= 30 and not falas:
                    self.alertas.add(marca)
                    self.ultimo_aviso_compra = time.time()
                    falas.append(aviso["fala"].format(champ=f["nome"], O=art(f["nome"], "O")))
        # pico de item contra o ADC deles: hora de forçar (ou de respeitar)
        adc = next((f for f in fichas if f["j"].get("position") == "BOTTOM"), None) or \
            next((f for f in fichas if f["ci"]["chave"] in self.analise.match), None)
        meus_lend = sum(1 for c, p, _ in meus if p >= 2200 and "Boots" not in c)
        mo = self.momento(dados, eu)
        if adc and t >= 300 and not falas and mo["vivos_nos"] >= mo["vivos_eles"] and not self.aram:
            nome_a = f"{art(adc['nome'])} {adc['nome']}"
            dif_i = meus_lend - adc["lend"]
            if dif_i > 0 and ("pico", dif_i) not in self.alertas:   # só quando a vantagem AUMENTA
                self.alertas.add(("pico", dif_i))
                falas.append(f"Você tá com {dif_i} {'item' if dif_i == 1 else 'itens'} a mais que {nome_a}: "
                             "hora de forçar a troca ou o objetivo.")
            elif adc["lend"] > meus_lend and ("respeita", adc["lend"]) not in self.alertas:
                self.alertas.add(("respeita", adc["lend"]))
                falas.append(f"{nome_a[0].upper() + nome_a[1:]} fechou o {adc['lend']}º item e você ainda não: "
                             "respeita a troca até fechar o seu.")
        # visão: dica da Lente Azul uma vez, depois do 1º item, se ainda estiver com o totem amarelo
        meus_ids_v = [i.get("itemID") for i in eu.get("items", [])]
        if meus_lend >= 1 and 3340 in meus_ids_v and "lente" not in self.alertas and not falas and not self.aram \
                and (getattr(self, "cfg", None) or {}).get("dica_lente", True):
            self.alertas.add("lente")
            falas.append("Dica de visão: na próxima base, troque o totem pela Lente Azul. "
                         "Ela põe visão de longe, sem você se expor.")
        for fala in falas:
            self._registrar(t, f"falou (build): {fala}")
        return {"linhas": linhas, "falas": falas}

    # ------------------------------------------------------------------ ouro
    def _achar_item(self, chaves, itens_client):
        """Acha o item pelo código (o jeito certo); se o código não existir mais, tenta pelo nome."""
        for c in chaves:
            if isinstance(c, int) and c in itens_client:
                return c
        alvo = {_n(x) for x in chaves if isinstance(x, str)}
        achados = [i for i, d in itens_client.items() if _n(d.get("nome", "")) in alvo and d.get("preco", 0) > 0]
        return min(achados) if achados else None

    def momento(self, dados, eu):
        """Quem está vivo de cada lado (igual ao placar do TAB) e se é momento decisivo
        (vantagem de 2+ vivos, Barão nosso ativo, inibidor deles caído): aí ouro parado não é erro."""
        jogadores = dados.get("allPlayers", [])
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        nos = [j for j in jogadores if j.get("team") == eu.get("team")]
        eles = [j for j in jogadores if j.get("team") != eu.get("team")]
        vivos_nos = sum(1 for j in nos if not j.get("isDead"))
        vivos_eles = sum(1 for j in eles if not j.get("isDead"))
        respawn_eles = max([j.get("respawnTimer", 0) or 0 for j in eles if j.get("isDead")] or [0])
        nomes_nos = {_n(str(j.get(k, "")).split("#")[0]) for j in nos
                     for k in ("riotIdGameName", "summonerName", "riotId", "championName") if j.get(k)}
        barao = inib = False
        for ev in (dados.get("events") or {}).get("Events", []) or []:
            quando = ev.get("EventTime", 0)
            if ev.get("EventName") == "BaronKill" and t - quando <= 180 \
                    and _n(str(ev.get("KillerName", "")).split("#")[0]) in nomes_nos:
                barao = True
            elif ev.get("EventName") == "InhibKilled" and t - quando <= 300:
                lado_inib = "ORDER" if "_T1_" in str(ev.get("InhibKilled")) else "CHAOS"
                inib = inib or lado_inib != eu.get("team")
        decisivo = vivos_nos - vivos_eles >= 2 or barao or inib
        return {"vivos_nos": vivos_nos, "vivos_eles": vivos_eles, "respawn_eles": respawn_eles,
                "decisivo": decisivo, "barao": barao, "inib": inib}

    def item_do_alvo(self, chave, tipo, meus_ids, itens_client, nucleo=False):
        """O item que resolve o pedido. Anti-cura de ADC com Dominik já comprado: o Lembrete não dá
        (mesma família do Sussurro), então é o Chamado do Carrasco, que fica como item final.
        Defesa antes de fechar o núcleo (nucleo=True): só a versão barata (botas/Bebedor/Faixa);
        o defensivo completo fica pro 3º item. Sem versão barata possível (já tem botas), devolve None."""
        if nucleo and chave in DEFESA_BARATA:
            barato = self._achar_item(DEFESA_BARATA[chave][tipo], itens_client)
            d = itens_client.get(barato) or {}
            tem_botas = any("Boots" in (itens_client.get(i) or {}).get("categorias", [])
                            and (itens_client.get(i) or {}).get("preco", 0) > 300 for i in meus_ids)
            if barato and "Boots" in d.get("categorias", []) and tem_botas and barato not in meus_ids:
                return None, None   # já tem outras botas: não dá pra trocar de graça
            if barato:
                completo = self.apelido(self._achar_item(ALVOS[chave][tipo], itens_client), itens_client)
                return barato, f"{completo.split(' ', 1)[-1]} completo só como 3º item, pra não perder dano"
            return None, None
        if chave == "cura" and tipo == "AD":
            nomes = [_n((itens_client.get(i) or {}).get("nome", "")) for i in meus_ids]
            tem_sussurro = any(i in SUSSURRO and i != 3035 for i in meus_ids) or \
                any(_n(x) in n for n in nomes for x in SUSSURRO_NOMES[:1])
            if tem_sussurro:
                return self._achar_item(ALVOS_BARATOS["cura"]["AD"], itens_client), \
                    "com o Dominik, o Lembrete não dá: o jogo só deixa um da família do Sussurro"
        return self._achar_item(ALVOS[chave][tipo], itens_client), None

    def apelido(self, iid, itens_client):
        """Nome curto pra voz: 'o Gume', 'a Coletora'. Sem apelido, usa o nome do client."""
        return self.apelidos_itens.get(iid) or APELIDOS_ITENS.get(iid) or (itens_client.get(iid) or {}).get("nome", "o item")

    def estado(self, dados, eu, itens_client):
        """Como está o jogo pra você: itens fechados, valor em itens contra o seu oponente e abates do time."""
        def valor(j):
            return sum((itens_client.get(it.get("itemID")) or {}).get("preco", 0) for it in j.get("items", []))

        def lendario(it):
            d = itens_client.get(it.get("itemID")) or {}
            return d.get("preco", 0) >= 2200 and "Boots" not in d.get("categorias", [])
        jogadores = dados.get("allPlayers", [])
        inimigos = [j for j in jogadores if j.get("team") != eu.get("team")]
        pos = eu.get("position") or "BOTTOM"
        opo = next((j for j in inimigos if j.get("position") == pos), None)
        meus_abates = sum((j.get("scores") or {}).get("kills", 0) for j in jogadores if j.get("team") == eu.get("team"))
        abates_deles = sum((j.get("scores") or {}).get("kills", 0) for j in inimigos)
        dif = valor(eu) - valor(opo) if opo else 0
        lend = sum(1 for it in eu.get("items", []) if lendario(it))
        nota = dif / 1000 + (meus_abates - abates_deles) / 4  # itens contra o oponente + placar do time
        if nota >= 1:
            rotulo = "na frente"
        elif nota <= -1.5:
            rotulo = "atrás"
        else:
            rotulo = "equilibrado"
        return {"lendarios": lend, "dif": dif, "opo": self._champ(opo)["nome"] if opo else None,
                "abates": (meus_abates, abates_deles), "rotulo": rotulo}

    def ouro(self, dados, meu_campeao=None, itens_client=None, conds=None, cfg=None):
        """Avisos de ouro (funcionam com ou sem a narração ligada):
        - 'Já dá pra comprar X': X é o item que a partida está pedindo (alertas ao vivo e do draft),
          descontando os componentes que você já tem; se não dá o item inteiro, sugere o componente;
        - morto na base com ouro: lembra de gastar;
        - muito ouro parado: lembra de voltar.
        Devolve (falas [(prioridade, texto)], linha pra janela ou None)."""
        cfg = cfg or {}
        itens_client = itens_client or {}
        eu = self._quem_sou(dados, meu_campeao)
        if not eu:
            return [], None
        ativo = dados.get("activePlayer") or {}
        ouro = int(ativo.get("currentGold", 0) or 0)
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        aram = e_aram(dados)   # ARAM: sem voltar pra base e sem sentinela; luta de time desde o começo
        tipo = "AP" if self._champ(eu).get("dano") == "AP" else "AD"
        meus_ids = [it.get("itemID") for it in eu.get("items", [])]
        meus_nomes = [_n((itens_client.get(i) or {}).get("nome", "")) for i in meus_ids]

        def tenho(cat):
            return _tenho(meus_nomes, cat)

        # o que a partida pede, na ordem: o que eles compraram AGORA (por urgência), depois o draft
        pedidos = list(self.alvos_vivos)
        for cond in ("cura", "tanque", "mergulho", "ap", "ad"):
            if cond in (conds or {}) and COND_ALVO[cond] not in pedidos:
                pedidos.append(COND_ALVO[cond])
        # FASES DA BUILD: primeiro o núcleo de dano (2 itens lendários); item de situação depois.
        # Mas não fica preso: depois do 1º item, o que estiver URGENTE pelo jogo (eles empilhando armadura,
        # alguém muito forte, ult de supressão) fura o núcleo; atrás com ameaça, o defensivo também.
        # Cura pesada deles libera só o componente barato (Chamado do Carrasco) depois do 1º item.
        est = self.estado(dados, eu, itens_client)
        nucleo = est["lendarios"] < 2
        # a ordem já vem por urgência (ler_build_deles), igual à que a voz anuncia
        # comprou outro lendário enquanto ela pedia um item de situação: você escolheu outro caminho,
        # ela para de insistir nele (continua só na janela)
        if est["lendarios"] > self.lend_antes and self.alvo_sit:
            chave_ant, iid_ant = self.alvo_sit
            if iid_ant not in meus_ids:
                self.ignorados.add(chave_ant)
        self.lend_antes = est["lendarios"]
        liberados, nota_cura = [], None
        for chave in pedidos:
            if tenho(ALVOS[chave]["cat"]) or chave in self.ignorados:
                continue
            if not nucleo:
                liberados.append((chave, ALVOS[chave]))
            elif est["lendarios"] >= 1 and self.urgencia.get(chave, 0) >= URGENTE:
                liberados.append((chave, ALVOS[chave]))
            elif est["lendarios"] >= 1 and chave == "defensivo" and est["rotulo"] == "atrás" \
                    and "defensivo" in self.alvos_vivos:
                liberados.append((chave, ALVOS[chave]))
            elif est["lendarios"] >= 1 and chave == "cura" and "cura" in self.alvos_vivos and not tenho("anticura"):
                barato = self._achar_item(ALVOS_BARATOS["cura"][tipo], itens_client)
                if barato:  # só lembrete na janela: o núcleo continua sendo a prioridade
                    nota_cura = (f"Se a cura deles apertar: {itens_client[barato].get('nome')} "
                                 f"({itens_client[barato].get('preco', 0)} de ouro) num back com sobra.")
        resolvidos = []
        for chave, alvo in liberados:
            iid_r, nota_r = self.item_do_alvo(chave, tipo, meus_ids, itens_client, nucleo=nucleo)
            if iid_r and iid_r not in meus_ids:
                resolvidos.append((chave, alvo, iid_r, nota_r))
        liberados = [(c, a) for c, a, _, _ in resolvidos]
        falas, linha, alvo_iid, comp_possivel = [], None, None, None
        if not liberados:
            # núcleo do SEU campeão, adaptado à partida (regras.json -> "nucleo"); depois do 2º item,
            # se nada de situação estiver pedido, segue pro 3º item do núcleo em vez de ficar calada
            linha = None
            info_eu = self._champ(eu)
            tanques = sum(1 for j in dados.get("allPlayers", [])
                          if j.get("team") != eu.get("team") and "tanque" in self._champ(j)["grupos"])
            # 'muitos tanques' também quando eles empilharam armadura, mesmo sem ser tanque de verdade
            muitos = tanques >= 2 or self.armadura_deles >= 3
            contexto = {est["rotulo"].replace("na frente", "na_frente").replace("atrás", "atras"),
                        "muitos_tanques" if muitos else "poucos_tanques"}
            plano = self.plano_nucleo(info_eu["chave"], contexto, meus_ids)
            proxima = next(((n, it, mot) for n, it, mot, tem in plano if not tem and it in itens_client), None)
            if proxima:
                n, iid, mot = proxima
                d = itens_client[iid]
                comps = [c for c in (d.get("de") or []) if c in meus_ids]
                custo = d.get("preco", 0) - sum((itens_client.get(c) or {}).get("preco", 0) for c in comps)
                resumo = " → ".join(itens_client.get(it, {}).get("nome", str(it)) + (" ✓" if tem else "")
                                    for _, it, _, tem in plano if it in itens_client)
                linha = f"Núcleo de {info_eu['nome']}: {resumo}"
                linha += f"\nPróximo: {d.get('nome')}" + (f" (trocado: {mot})" if mot else "")
                alvo_iid = iid
                if ouro >= custo:
                    linha += " — já dá pra fechar!"
                    if self.ouro_avisado.get(iid) != "inteiro":
                        self.ouro_avisado[iid] = "inteiro"
                        self.cooldown["ouro"] = time.time()
                        falas.append((2, f"Já pode fechar {self.apelido(iid, itens_client)}"
                                      + (f", melhor que o padrão porque {mot}" if mot and n == 1 else "")))
                else:
                    linha += f" — faltam {custo - ouro} de ouro."
                    faltam = [c for c in (d.get("de") or []) if c not in meus_ids and c in itens_client]
                    cabem = [c for c in faltam if 900 <= itens_client[c].get("preco", 0) <= ouro]
                    if cabem:
                        comp = max(cabem, key=lambda c: itens_client[c].get("preco", 0))
                        comp_possivel = comp
                        if self.ouro_avisado.get(iid) not in ("inteiro", comp) and self.vezes_comp.get(iid, 0) < 2:
                            self.ouro_avisado[iid] = comp
                            self.vezes_comp[iid] = self.vezes_comp.get(iid, 0) + 1
                            falas.append((2, f"Dá pra comprar {self.apelido(comp, itens_client)}, que vira "
                                             f"{self.apelido(iid, itens_client).split(' ', 1)[-1]}"))
                    self._rearmar(iid, ouro, custo, itens_client)
            # campeão sem núcleo cadastrado: fecha o item de dano que você já começou ("já pode fechar o Gume")
            for iid in (NUCLEO_ADC if tipo == "AD" and not proxima else []):
                d = itens_client.get(iid)
                if not d or iid in meus_ids:
                    continue
                comps = [c for c in (d.get("de") or []) if c in meus_ids]
                if not comps:
                    continue  # só sugere o item que você já começou
                custo = d.get("preco", 0) - sum((itens_client.get(c) or {}).get("preco", 0) for c in comps)
                if ouro >= custo:
                    alvo_iid = iid
                    linha = f"Próxima compra: {d.get('nome')} — já dá pra fechar!\n" + (linha or "")
                    if self.ouro_avisado.get(iid) != "inteiro":
                        self.ouro_avisado[iid] = "inteiro"
                        self.cooldown["ouro"] = time.time()
                        falas.append((2, f"Já pode fechar {self.apelido(iid, itens_client)}"))
                else:
                    self._rearmar(iid, ouro, custo, itens_client)
                break
        for chave, alvo, iid, nota_item in resolvidos:
            if not iid:
                continue
            d = itens_client[iid]
            comps = [c for c in (d.get("de") or []) if c in meus_ids]
            custo = d.get("preco", 0) - sum((itens_client.get(c) or {}).get("preco", 0) for c in comps)
            nome = d.get("nome")
            alvo_iid = iid
            motivo = self.motivos.get(chave)
            if nota_item:
                motivo = f"{motivo} ({nota_item})" if motivo else nota_item
            por_que = f" — porque {motivo}" if motivo else ""
            if ouro >= custo:
                linha = f"Próxima compra: {nome} — já dá pra comprar!{por_que}"
                if self.ouro_avisado.get(iid) != "inteiro":
                    self.ouro_avisado[iid] = "inteiro"
                    self.cooldown["ouro"] = time.time()  # não repete com 'ouro parado' logo em seguida
                    acabou_de_explicar = time.time() - self.rec_falada.get(chave, 0) < 60
                    falas.append((2, f"Já pode fechar {self.apelido(iid, itens_client)}"
                                     + (f", porque {motivo}" if motivo and not acabou_de_explicar else "")))
            else:
                linha = f"Próxima compra: {nome} — faltam {custo - ouro} de ouro.{por_que}"
                # componente mais caro que ainda não tem e que cabe no bolso
                faltam = [c for c in (d.get("de") or []) if c not in meus_ids and c in itens_client]
                cabem = [c for c in faltam if 900 <= itens_client[c].get("preco", 0) <= ouro]
                if cabem:
                    comp = max(cabem, key=lambda c: itens_client[c].get("preco", 0))
                    comp_possivel = comp
                    if self.ouro_avisado.get(iid) not in ("inteiro", comp) and self.vezes_comp.get(iid, 0) < 2:
                        self.ouro_avisado[iid] = comp
                        self.vezes_comp[iid] = self.vezes_comp.get(iid, 0) + 1
                        falas.append((2, f"Dá pra comprar {self.apelido(comp, itens_client)}, que vira "
                                         f"{self.apelido(iid, itens_client).split(' ', 1)[-1]}"))
                self._rearmar(iid, ouro, custo, itens_client)  # gastou: pode avisar de novo depois
            self.alvo_sit = (chave, iid)
            break
        if not liberados:
            self.alvo_sit = None
        da_pra = linha is not None and ("já dá pra comprar!" in linha or "já dá pra fechar!" in linha)
        if nucleo and not liberados and linha is None:
            linha = f"Fase da build: núcleo — feche seus itens de dano ({est['lendarios']} de 2)."
        if eu.get("isDead") and not self.morto_ouro and falas and 2055 not in meus_ids and ouro >= 975 and t >= 180 \
                and not aram:
            p_, txt_ = falas[-1]   # já ia falar do componente: aproveita e lembra da visão
            falas[-1] = (p_, txt_ + ". Leva uma sentinela de controle também")
        if eu.get("isDead"):
            # acabou de morrer: aproveita a loja (sem anunciar a morte)
            if not self.morto_ouro and not falas and ouro >= 900:
                # a pergunta do back: "do que eu preciso agora?", já respondida com o que a partida mostra
                diag = getattr(self, "diagnostico", None)
                item = self.apelido(alvo_iid, itens_client) if alvo_iid else None
                defensivo_agora = bool(liberados) and liberados[0][0] in ("defensivo", "rm", "qss")
                if diag and diag[0] == "sobreviver" and not defensivo_agora:
                    # ainda no começo do núcleo: o defensivo vem logo depois do 1º item
                    pergunta = f"Do que você precisa? Sobreviver, {diag[1]}. Fica mais atrás nas lutas;" \
                               f" o item defensivo completo entra como 3º item."
                elif diag and diag[0] == "sobreviver":
                    pergunta = f"Do que você precisa? Sobreviver: {diag[1]}."
                elif not nucleo and liberados:
                    motivo = self.motivos.get(liberados[0][0])
                    pergunta = "Do que você precisa? " + (f"Responder a eles: {motivo}." if motivo else "Item de situação.")
                else:
                    pergunta = "Do que você precisa? Dano: feche seu núcleo."
                if 2055 not in meus_ids and ouro >= 975 and t >= 180 and not aram:
                    pergunta += " Leva uma sentinela de controle."
                if da_pra and item:
                    falas.append((2, f"{pergunta} Aproveita a base e fecha {item}"))
                elif item and comp_possivel:
                    falas.append((2, f"{pergunta} Aproveita a base: compra {self.apelido(comp_possivel, itens_client)}"
                                     f", que vira {item.split(' ', 1)[-1]}"))
                elif item:
                    falas.append((2, f"{pergunta} Vai juntando " + ("pro " + item[2:] if item.startswith("o ") else "pra " + item[2:] if item.startswith("a ") else "pra " + item)))
                else:
                    falas.append((2, f"Tem {ouro} de ouro pra gastar"))
            self.morto_ouro = True
        else:
            self.morto_ouro = False
            mo = self.momento(dados, eu)
            # quantos vivos de cada lado (só depois da fase de rota, quando a luta é de time)
            if t >= (120 if aram else 840) and cfg.get("aviso_vivos", True):
                nos_v, eles_v = mo["vivos_nos"], mo["vivos_eles"]
                if nos_v == 1 and eles_v >= 2:
                    estado_v, fala_v, prio_v = ("so", eles_v), \
                        f"Você é o único vivo e eles têm {eles_v}: recua e espera o time voltar.", 1
                elif eles_v - nos_v >= 2:
                    estado_v, fala_v, prio_v = ("menos", nos_v, eles_v), \
                        f"Vocês estão {nos_v} contra {eles_v}: não força, segura a torre.", 1
                elif nos_v - eles_v >= 2 and eles_v <= 3:
                    seg = int(mo["respawn_eles"])
                    estado_v, fala_v, prio_v = ("mais", nos_v, eles_v), \
                        f"Vocês estão {nos_v} contra {eles_v}" + (f" por uns {seg} segundos" if seg >= 10 else "") \
                        + ": hora de forçar torre ou objetivo.", 2
                else:
                    estado_v, fala_v, prio_v = None, None, None
                if estado_v and estado_v != self.estado_vivos and self._pode("vivos", 15):
                    falas.insert(0, (prio_v, fala_v))
                self.estado_vivos = estado_v
            limite = cfg.get("aviso_ouro", 1600)
            if not falas and (linha is None or da_pra) and limite and ouro >= limite and t > 240 \
                    and not mo["decisivo"] and not aram and self._pode("ouro", 180):
                if da_pra:
                    falas.append((3, f"Ouro parado, se a wave deixar, volta e fecha {self.apelido(alvo_iid, itens_client)}"))
                else:
                    falas.append((3, f"{ouro} de ouro parado, se a wave deixar, volta e fecha seu item de dano"
                                  if nucleo else f"{ouro} de ouro parado, se a wave deixar, volta e compra"))
        for p, f in falas:
            self._registrar(t, f"falou: {f} (ouro {ouro})")
        if nota_cura:
            linha = (linha + "\n" + nota_cura) if linha else nota_cura
        jogo = "Jogo: equilibrado" if est["rotulo"] == "equilibrado" else f"Jogo: você {est['rotulo']}"
        if est["opo"]:
            jogo += f" ({'+' if est['dif'] >= 0 else ''}{est['dif']:,} em itens contra {art(est['opo'])} {est['opo']}".replace(",", ".")
            jogo += f"; abates {est['abates'][0]} × {est['abates'][1]})"
        return falas, (linha + "\n" + jogo) if linha else jogo

    # ------------------------------------------------------------------ narração
    def acompanhar(self, dados, meu_campeao=None):
        """Roda a cada ~2 s durante a partida. Lê os eventos do jogo (abates, dragão, barão, ace...)
        e o seu estado (morte, nível, ouro, vida, farm) e devolve:
          secoes: [("Objetivos", [...])] pra janela
          falas:  [(prioridade, texto)]  1 = urgente, 2 = normal, 3 = dica
        Usa só o que o jogo mostra pra você (kill feed, placar, sua tela)."""
        cfg = self.cfg
        t = (dados.get("gameData") or {}).get("gameTime", 0) or 0
        jogadores = dados.get("allPlayers", [])
        eu = self._quem_sou(dados, meu_campeao)
        if not eu:
            return {"secoes": [], "falas": []}
        meu_time = eu.get("team")
        ativo = dados.get("activePlayer") or {}
        falas = []

        # nome (como aparece nos eventos) -> jogador
        mapa = {}
        for j in jogadores:
            for k in ("riotIdGameName", "summonerName", "riotId", "championName"):
                if j.get(k):
                    mapa[_n(str(j[k]).split("#")[0])] = j

        def jogador(nome):
            return mapa.get(_n(str(nome or "").split("#")[0]))

        def aliado(nome):
            j = jogador(nome)
            return None if not j else j.get("team") == meu_time

        def sou_eu(nome):
            return jogador(nome) is eu

        bot_deles = [j for j in jogadores if j.get("team") != meu_time and j.get("position") in ("BOTTOM", "UTILITY")]

        # --- estado dos objetivos (a partir de todo o histórico de eventos)
        eventos = (dados.get("events") or {}).get("Events", []) or []
        drag = {True: 0, False: 0}
        ultimo_drag = ultimo_barao = None
        for ev in eventos:
            if ev.get("EventName") == "DragonKill":
                lado = aliado(ev.get("KillerName"))
                if ev.get("DragonType") != "Elder" and lado is not None:
                    drag[lado] += 1
                ultimo_drag = ev
            elif ev.get("EventName") == "BaronKill":
                ultimo_barao = ev
        alma = max(drag.values()) >= 4
        if ultimo_drag is None:
            prox_drag = self.obj["dragao_inicio"]
        elif alma or ultimo_drag.get("DragonType") == "Elder":
            prox_drag = ultimo_drag.get("EventTime", 0) + self.obj["anciao_respawn"]
        else:
            prox_drag = ultimo_drag.get("EventTime", 0) + self.obj["dragao_respawn"]
        nome_drag = "Dragão Ancião" if alma else "Dragão"
        prox_barao = (ultimo_barao.get("EventTime", 0) + self.obj["barao_respawn"]) if ultimo_barao \
            else self.obj["barao_inicio"]

        # --- eventos novos (se o programa abriu com a partida já rolando, não narra o passado)
        pular = self.ultimo_evento < 0 and t > 90
        for ev in eventos:
            eid = ev.get("EventID", -1)
            if eid <= self.ultimo_evento:
                continue
            self.ultimo_evento = eid
            self._registrar(ev.get("EventTime", t), "evento " + json.dumps(ev, ensure_ascii=False))
            if pular:
                continue
            nome = ev.get("EventName")
            comemorar = cfg.get("comemorar", False)   # "Double kill!" e cia: desligado (é barulho na hora de decidir)
            if nome == "Multikill" and sou_eu(ev.get("KillerName")):
                if comemorar:
                    falas.append((1, MULTI.get(ev.get("KillStreak"), "Multi kill!")))
            elif nome == "FirstBlood" and sou_eu(ev.get("Recipient")):
                if comemorar:
                    falas.append((2, "First blood! Começou bem."))
            elif nome == "ChampionKill":
                vit = jogador(ev.get("VictimName"))
                if vit in bot_deles and aliado(ev.get("KillerName")) and self._pode("bot_morto", 40):
                    falas.append((2, f"{vit.get('championName', 'A bot deles')} caiu. Empurra a wave e pressiona a torre."))
            elif nome == "Ace":
                if ev.get("AcingTeam") == meu_time:
                    # não afirma que o objetivo está vivo: o tempo é só estimativa pelo kill feed
                    falas.append((1, "Ace! Time deles todo morto. Se tiver dragão ou Barão no mapa, "
                                     "é a hora; se não, derruba torre."))
                else:
                    falas.append((1, "Tomamos ace. Defende a base e espera o time voltar."))
            elif nome == "DragonKill":
                tipo = DRAGOES.get(ev.get("DragonType"), "")
                roubado = " Roubado!" if str(ev.get("Stolen")).lower() == "true" else ""
                lado = aliado(ev.get("KillerName"))
                if ev.get("DragonType") == "Elder":
                    txt = "Ancião nosso! Agrupa e luta agora." if lado else "Ancião deles: não aceite luta por um tempo."
                elif lado:
                    txt = f"Pegamos o dragão {tipo}.{roubado}" + (" Alma garantida!" if drag[True] >= 4 else "")
                else:
                    txt = f"Eles pegaram o dragão {tipo}.{roubado}" + (" Eles têm a alma." if drag[False] >= 4 else "")
                falas.append((2, txt))
            elif nome == "BaronKill":
                if aliado(ev.get("KillerName")):
                    falas.append((1, "Barão nosso! Agrupa e empurra com o buff."))
                else:
                    falas.append((1, "Barão deles. Não lute sem visão, defenda as torres junto do time."))
            elif nome == "InhibKilled":
                lado_inib = "ORDER" if "_T1_" in str(ev.get("InhibKilled")) else "CHAOS"
                if lado_inib == meu_time:
                    falas.append((2, "Perdemos um inibidor. Cuidado com as super tropas."))
                else:
                    falas.append((2, "Inibidor deles caiu! Mantém a pressão."))

        aram = e_aram(dados)
        # --- avisos de objetivo (1 minuto antes; no ARAM não tem dragão nem Barão)
        for chave, quando, nome_obj, dica in () if aram else (
                ("drag", prox_drag, nome_drag, "Empurra a bot e prepara a visão no rio."),
                ("barao", prox_barao, "Barão", "Agrupa com o time e não morra antes.")):
            falta = quando - t
            marca = (chave, int(quando))
            if 0 < falta <= 60 and marca not in self.avisados:
                self.avisados.add(marca)
                if not pular:
                    falas.append((2, f"{nome_obj} nasce em 1 minuto. {dica}"))

        # --- você
        if eu.get("isDead"):
            self.morto = True  # não anuncia a morte; o ouro pra gastar é avisado em ouro()
        else:
            self.morto = False
            stats = ativo.get("championStats") or {}
            vida, vmax = stats.get("currentHealth", 0) or 0, stats.get("maxHealth", 0) or 0
            if cfg.get("aviso_vida_baixa", True) and vmax and vida / vmax < 0.25 and self._pode("vida", 45):
                falas.append((1, "Vida baixa, recua!"))

        nivel = int(ativo.get("level") or eu.get("level") or 0)
        if nivel > self.nivel:
            if self.nivel and nivel in (6, 11, 16):
                falas.append((2, {6: "Nível 6! Ultimate liberada, procura a troca.",
                                  11: "Nível 11, sua ultimate ficou mais forte.",
                                  16: "Nível 16, ultimate no máximo."}[nivel]))
            self.nivel = nivel
        for j in bot_deles:
            if (j.get("level") or 0) >= 6 and nivel < 6 and ("seis", j.get("championName")) not in self.avisados:
                self.avisados.add(("seis", j.get("championName")))
                falas.append((2, f"{j.get('championName')} chegou no 6 antes de você. Cuidado com o all-in."))

        if 600 <= t < 660 and "cs10" not in self.avisados and not aram:
            self.avisados.add("cs10")
            cs = int((eu.get("scores") or {}).get("creepScore", 0) or 0)
            if cs >= 80:
                falas.append((3, f"Dez minutos e {cs} de farm. Ótimo ritmo!"))
            elif cs >= 65:
                falas.append((3, f"Dez minutos, {cs} de farm. Dá pra apertar um pouco mais."))
            else:
                falas.append((3, f"Dez minutos e só {cs} de farm. Foca nas waves."))

        # --- janela
        def situacao(quando):
            return "no mapa" if t >= quando else f"em {_mmss(quando - t)} (nasce {_mmss(quando)})"
        linhas = [] if aram else [f"{nome_drag}: {situacao(prox_drag)}",
                                  f"Barão: {situacao(prox_barao)}",
                                  f"Dragões: nós {drag[True]} × {drag[False]} eles"]
        for p, f in falas:
            self._registrar(t, f"falou: {f}   (dragão em {_mmss(prox_drag)}, barão em {_mmss(prox_barao)})")
        return {"secoes": [("Objetivos", linhas)] if linhas else [], "falas": falas}
