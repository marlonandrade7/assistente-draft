# -*- coding: utf-8 -*-
"""
Assistente de Draft — ADC (bot lane)
------------------------------------
Lê a seleção de campeões pelo client do LoL (API local, só leitura),
analisa composição + bans e sugere o melhor ADC, com voz e janelinha flutuante.

Só usa a biblioteca padrão do Python (nada pra instalar).
Uso:
    python assistente_draft.py            -> modo normal (espera o client)
    python assistente_draft.py --simular  -> seleção de campeões de mentira, pra testar
    python assistente_draft.py --sem-janela  -> só texto no terminal
"""
import argparse
import base64
import json
import os
import queue
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request

import ao_vivo as av
import coach as cm
import urllib.error

PASTA = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))


def norm(nome):
    """'Kog'Maw' -> 'kogmaw', 'Nunu & Willump' -> 'nunuwillump'."""
    s = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def carregar_json(nome):
    with open(os.path.join(PASTA, nome), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- atualização do programa
# arquivos do programa que se atualizam sozinhos (nunca o config.json: lá ficam seu pool e seus favoritos)
ARQUIVOS_CODIGO = ["assistente_draft.py", "ao_vivo.py", "coach.py", "analisar_historico.bat", "LEIA-ME.txt"]


def atualizar_codigo(cfg):
    """Baixa a versão nova do programa do mesmo lugar do regras.json (GitHub) e devolve True se trocou algo.
    Só troca se TODOS os arquivos baixarem e os .py novos compilarem; a versão antiga fica em backup_codigo/.
    Desliga com "atualizar_codigo": false no config.json."""
    if getattr(sys, "frozen", False) or not cfg.get("atualizar_codigo", True) \
            or os.environ.get("ASSISTENTE_ATUALIZADO"):
        return False
    url = (cfg.get("url_regras") or "").strip()
    if not url.endswith("regras.json"):
        return False
    base = url[: -len("regras.json")]
    novos = {}
    try:
        for nome in ARQUIVOS_CODIGO:
            with urllib.request.urlopen(base + nome, timeout=8) as r:
                conteudo = r.read()
            try:
                with open(os.path.join(PASTA, nome), "rb") as f:
                    atual = f.read()
            except OSError:
                atual = None
            if conteudo and conteudo != atual:
                novos[nome] = conteudo
    except Exception as e:  # sem internet: segue com a versão que já tem
        print("Não consegui procurar atualização do programa:", e)
        return False
    if not novos:
        return False
    for nome, conteudo in novos.items():
        if nome.endswith(".py"):
            try:
                compile(conteudo.decode("utf-8"), nome, "exec")
            except Exception as e:
                print("A versão nova veio com erro, mantive a atual:", nome, e)
                return False
    backup = os.path.join(PASTA, "backup_codigo", time.strftime("%Y-%m-%d_%H%M%S"))
    try:
        os.makedirs(backup, exist_ok=True)
        for nome, conteudo in novos.items():
            caminho = os.path.join(PASTA, nome)
            if os.path.exists(caminho):
                shutil.copy2(caminho, os.path.join(backup, nome))
            with open(caminho + ".novo", "wb") as f:
                f.write(conteudo)
            os.replace(caminho + ".novo", caminho)
    except Exception as e:
        print("Não consegui gravar a atualização:", e)
        return False
    print("Programa atualizado:", ", ".join(novos))
    return True


# ---------------------------------------------------------------- regras / config
# Ajustes de config que chegam junto com a atualização do programa (o config.json não se atualiza sozinho).
# Cada um roda UMA vez (marca "config_versao") e guarda uma cópia do config antigo em backup_codigo/.
MIGRACOES_CONFIG = [
    (2, "pool do Marlon primeiro (dez/2026): só os campeões que rendem na sua mão, com o seu win rate do OP.GG", {
        "pool": ["Caitlyn", "Vayne", "Twitch", "Kai'Sa", "Ashe"],
        "fora_da_ranked": ["Jinx", "Xayah", "Aphelios", "Ezreal"],
        "favoritos": ["Caitlyn"],
        "prioridade": "pool",
        "elo": "prata",
        "suporte_confiavel": False,
        # seu win rate de verdade (OP.GG ICARNAGEI#Mrlo, dez/2026): [vitórias, derrotas]
        "taxas_opgg": {"Caitlyn": [44, 38], "Vayne": [13, 5], "Twitch": [8, 5], "Kai'Sa": [9, 9],
                       "Jinx": [11, 21]},
        # o que você sabe da sua mão e a tabela geral não sabe: vale mais que o regras.json
        "matchups_pessoais": {"Caitlyn": {"perde": ["Jhin", "Ezreal", "Samira"]},
                              "Vayne": {"bom_contra": ["Jhin", "Ezreal", "Samira"]},
                              "Twitch": {"bom_contra": ["Jhin", "Ezreal", "Samira"]}},
        "ban_por_campeao": {"Caitlyn": "Jhin"},
    }),
    (3, "voz feminina estilo Evelynn (a mesma voz, mais grave e provocante; \"voz_estilo\": \"animada\" volta)", {
        "voz_estilo": "evelynn",
    }),
    (4, "voz neural local Kokoro (pf_dora, feminina, sem internet depois de baixar; se falhar, fica em silêncio)", {
        "voz_provedor": "kokoro",
        "voz_neural": "pf_dora",
        "voz_fallback_autorizado": None,
    }),
    (5, "volta pra Thalita (o Kokoro em português não ficou bom), com ajuste leve: um pouco mais lenta, quase sem mexer no tom", {
        "voz_provedor": "edge",
        "voz_neural": "pt-BR-ThalitaMultilingualNeural",
        "voz_evelynn_velocidade": "-5%",
        "voz_evelynn_tom": "-2Hz",
        "voz_fallback_autorizado": None,
    }),
    (6, "automação: aceita a partida, deixa ban e pick sugeridos em hover e exporta runas/feitiços quando todo mundo "
        "escolher (confirmar ban/pick sozinho fica desligado: \"auto_travar\")", {
        "auto_aceitar": True,
        "auto_ban": "hover",
        "auto_escolher": "hover",
        "auto_travar": "nunca",
        "runas_auto": "todos",
        "feitico_padrao": "curar",
    }),
]


def migrar_config(cfg):
    versao = cfg.get("config_versao", 1)
    feitas = [(v, txt, novo) for v, txt, novo in MIGRACOES_CONFIG if v > versao]
    if not feitas:
        return cfg
    try:
        backup = os.path.join(PASTA, "backup_codigo")
        os.makedirs(backup, exist_ok=True)
        shutil.copy2(os.path.join(PASTA, "config.json"),
                     os.path.join(backup, time.strftime("config_%Y-%m-%d_%H%M%S.json")))
        for v, txt, novo in feitas:
            cfg.update(novo)
            cfg["config_versao"] = v
            print("Config ajustado:", txt)
        with open(os.path.join(PASTA, "config.json.novo"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        os.replace(os.path.join(PASTA, "config.json.novo"), os.path.join(PASTA, "config.json"))
    except Exception as e:  # não conseguiu gravar: usa o ajuste só nesta sessão
        print("Não consegui gravar o config ajustado (vale só nesta sessão):", e)
    return cfg


def carregar_config():
    cfg = migrar_config(carregar_json("config.json"))
    url = (cfg.get("url_regras") or "").strip()
    if url:  # atualização opcional das regras a partir de um link (ex.: GitHub raw)
        try:
            with urllib.request.urlopen(url, timeout=8) as r:
                novo = json.loads(r.read().decode("utf-8"))
            atual = carregar_json("regras.json")
            if novo.get("versao", "") > atual.get("versao", ""):
                with open(os.path.join(PASTA, "regras.json"), "w", encoding="utf-8") as f:
                    json.dump(novo, f, ensure_ascii=False, indent=1)
                print("Regras atualizadas para a versão", novo.get("versao"))
        except Exception as e:  # sem internet: segue com o arquivo local
            print("Não consegui atualizar as regras:", e)
    return cfg, carregar_json("regras.json")


# ---------------------------------------------------------------- conexão com o client
class ClientLoL:
    CAMINHOS = [
        r"C:\Riot Games\League of Legends\lockfile",
        r"D:\Riot Games\League of Legends\lockfile",
        r"E:\Riot Games\League of Legends\lockfile",
        r"C:\Program Files\Riot Games\League of Legends\lockfile",
        r"C:\Program Files (x86)\Riot Games\League of Legends\lockfile",
    ]

    def __init__(self, cfg):
        self.cfg = cfg
        self.base = None
        self.auth = None
        # O client usa um certificado próprio em 127.0.0.1; a conexão nunca sai do seu PC.
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE
        self.cache_det = {}
        self.resumo = None

    def _credenciais(self):
        caminhos = [self.cfg.get("lockfile")] if self.cfg.get("lockfile") else []
        for c in caminhos + self.CAMINHOS:
            if c and os.path.exists(c):
                try:
                    partes = open(c, encoding="utf-8").read().strip().split(":")
                    return partes[2], partes[3]
                except Exception:
                    pass
        if os.name == "nt":  # procura a linha de comando do client
            try:
                cmd = ["powershell", "-NoProfile", "-Command",
                       "Get-CimInstance Win32_Process -Filter \"name='LeagueClientUx.exe'\" | "
                       "Select-Object -ExpandProperty CommandLine"]
                saida = subprocess.run(cmd, capture_output=True, text=True, timeout=10,
                                       creationflags=0x08000000).stdout
                porta = re.search(r"--app-port=(\d+)", saida)
                token = re.search(r"--remoting-auth-token=([\w-]+)", saida)
                if porta and token:
                    return porta.group(1), token.group(1)
            except Exception:
                pass
        return None

    def conectar(self):
        cred = self._credenciais()
        if not cred:
            return False
        porta, senha = cred
        self.base = f"https://127.0.0.1:{porta}"
        self.auth = "Basic " + base64.b64encode(f"riot:{senha}".encode()).decode()
        return True

    def get(self, caminho):
        req = urllib.request.Request(self.base + caminho, headers={"Authorization": self.auth})
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=4) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def enviar(self, metodo, caminho, dados=None):
        """POST/PUT/PATCH/DELETE no client (só usado quando VOCÊ pede: exportar runas e feitiços)."""
        corpo = json.dumps(dados).encode("utf-8") if dados is not None else None
        req = urllib.request.Request(self.base + caminho, data=corpo, method=metodo,
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, context=self.ctx, timeout=6) as r:
            txt = r.read().decode("utf-8")
            return json.loads(txt) if txt.strip() else None

    # dados de campeão vêm do próprio client, então acompanham o patch sozinhos
    def campeoes(self):
        if self.resumo is None:
            lista = self.get("/lol-game-data/assets/v1/champion-summary.json") or []
            self.resumo = {c["id"]: c for c in lista if c.get("id", -1) > 0}
        return self.resumo

    def detalhe(self, cid):
        if cid not in self.cache_det:
            try:
                self.cache_det[cid] = self.get(f"/lol-game-data/assets/v1/champions/{cid}.json") or {}
            except Exception:
                self.cache_det[cid] = {}
        return self.cache_det[cid]

    def sessao(self):
        return self.get("/lol-champ-select/v1/session")

    def fase(self):
        return self.get("/lol-gameflow/v1/gameflow-phase") or "None"

    def id_partida(self):
        s = self.get("/lol-gameflow/v1/session") or {}
        return (s.get("gameData") or {}).get("gameId")

    def puuid(self):
        return (self.get("/lol-summoner/v1/current-summoner") or {}).get("puuid")

    def partida(self, gid):
        return self.get(f"/lol-match-history/v1/games/{gid}")

    def lista_partidas(self, n=20):
        """Suas últimas partidas no histórico do client (o client guarda ~20)."""
        r = self.get(f"/lol-match-history/v1/products/lol/current-summoner/matches?begIndex=0&endIndex={n}") or {}
        jogos = (r.get("games") or {}).get("games") or []
        return [{"id": g.get("gameId"), "fila": g.get("queueId"), "criada": g.get("gameCreation")}
                for g in jogos if g.get("gameId")]

    def linha_do_tempo(self, gid):
        try:
            return self.get(f"/lol-match-history/v1/game-timelines/{gid}")
        except Exception:
            return None

    def fim_de_jogo(self):
        return self.get("/lol-end-of-game/v1/eog-stats-block")

    def itens(self):
        return {i: d["nome"] for i, d in self.itens_detalhados().items()}

    def itens_detalhados(self):
        if not getattr(self, "_itens", None):
            lista = self.get("/lol-game-data/assets/v1/items.json") or []
            self._itens = {i["id"]: {"nome": i.get("name", ""), "categorias": i.get("categories") or [],
                                     "preco": i.get("priceTotal", 0), "de": i.get("from") or []} for i in lista}
        return self._itens

    def fila(self):
        s = self.get("/lol-gameflow/v1/session") or {}
        return ((s.get("gameData") or {}).get("queue") or {}).get("description", "")

    def e_aram(self):
        """A partida/seleção atual é ARAM (normal ou Caos/Mayhem)? Pelo modo e pelo mapa (Abismo Uivante = 12)."""
        s = self.get("/lol-gameflow/v1/session") or {}
        q = (s.get("gameData") or {}).get("queue") or {}
        return "ARAM" in str(q.get("gameMode", "")).upper() or q.get("mapId") == 12 or q.get("id") in FILAS_ARAM


FILAS_ARAM = {450, 720, 2400}   # ARAM, ARAM do Clash, ARAM: Caos (Mayhem)
NOTA_TXT = {5: "S", 4: "A", 3: "B", 2: "C", 1: "D"}
ROTAS = {"top": "topo", "jungle": "selva", "middle": "meio", "bottom": "atirador", "utility": "suporte"}


# ---------------------------------------------------------------- runas e feitiços (lista na tela, você escolhe)
FEITICOS = {4: "Flash", 7: "Curar", 21: "Barreira", 1: "Purificar", 3: "Exaustão", 14: "Incendiar", 6: "Fantasma",
            11: "Golpear", 12: "Teleporte"}


# runas menores e fragmentos que mudam conforme o time deles (códigos das runas)
GOLPE, DILACERAR, ULTIMO_ESFORCO = 8014, 8017, 8299
OSSO, VENTOS, CRESCIMENTO = 8473, 8444, 8451
FRAG_VIDA, FRAG_TENACIDADE = 5011, 5013
NOMES_RUNA = {GOLPE: "Golpe de Misericórdia", DILACERAR: "Dilacerar", ULTIMO_ESFORCO: "Último Esforço",
              OSSO: "Osso Revestido", VENTOS: "Ventos Revigorantes", CRESCIMENTO: "Crescimento Excessivo",
              FRAG_TENACIDADE: "fragmento de Tenacidade", 8139: "Gosto de Sangue", 8135: "Caçador de Tesouros",
              8242: "Inabalável", 8453: "Revitalizar"}


def ajustes_contra(analise, ini, ini_inf):
    """O que o time deles pede nas runas menores. Devolve {"linha3": código, "secundaria": [2 códigos] ou None,
    "frag3": código} e as explicações com os nomes dos campeões deles."""
    nomes = ini.get("nomes", {})
    tanques, assassinos = nomes.get("tanque", []), nomes.get("mergulho", [])
    engage = [i["nome"] for i in ini_inf if i["chave"] in analise.GANCHO]
    poke = [i["nome"] for i in ini_inf if i["chave"] in analise.POKE_SUP] + \
        [n for n in nomes.get("poke", []) if n not in [i["nome"] for i in ini_inf if i["chave"] in analise.POKE_SUP]]
    cc_total = sum(i.get("cc", 1) for i in ini_inf)
    aj, notas = {}, []
    # 3ª runa da Precisão: tanque pede Dilacerar; mergulho em você pede Último Esforço; o resto, Golpe de Misericórdia
    if len(tanques) >= 2:
        aj["linha3"] = DILACERAR
        notas.append(f"Dilacerar contra os tanques ({', '.join(tanques[:2])})")
    elif len(assassinos) >= 2:
        aj["linha3"] = ULTIMO_ESFORCO
        notas.append(f"Último Esforço contra quem mergulha em você ({', '.join(assassinos[:2])})")
    # secundária de Determinação: dano explosivo em você pede Osso Revestido; poke pede Ventos Revigorantes
    if len(assassinos) >= 2 or (engage and len(assassinos) >= 1):
        aj["secundaria"] = [OSSO, CRESCIMENTO]
        notas.append(f"Osso Revestido contra o dano explosivo ({', '.join((assassinos + engage)[:2])})")
    elif len(poke) >= 2:
        aj["secundaria"] = [VENTOS, CRESCIMENTO]
        notas.append(f"Ventos Revigorantes contra o poke ({', '.join(poke[:2])})")
    # fragmento: muito controle pede Tenacidade
    if cc_total >= 11:
        aj["frag3"] = FRAG_TENACIDADE
        notas.append("fragmento de Tenacidade contra tanto controle")
    return aj, notas


def adaptar_pagina(pg, aj):
    """Cópia da página com os ajustes do time deles (só onde a página permite)."""
    perks, sub = list(pg["perks"]), pg["secundaria"]
    trocou = False
    if aj.get("linha3") and pg["primaria"] == 8000 and perks[3] in (GOLPE, DILACERAR, ULTIMO_ESFORCO) \
            and perks[3] != aj["linha3"]:
        perks[3], trocou = aj["linha3"], True
    # troca a secundária pra Determinação só se a página já usa uma secundária "de suporte" (não a da Dominação
    # de quem precisa dela pro dano, nem a Precisão das páginas de Chuva de Lâminas/Primeiro Ataque)
    if aj.get("secundaria") and pg["primaria"] == 8000 and sub in (8200, 8300, 8400) and perks[4:6] != aj["secundaria"]:
        perks[4:6], sub, trocou = aj["secundaria"], 8400, True
    if aj.get("frag3") and perks[8] != aj["frag3"]:
        perks[8], trocou = aj["frag3"], True
    return dict(pg, perks=perks, secundaria=sub, adaptada=trocou)


# suportes (e alguns magos de rota) que quase sempre levam Incendiar: ele corta a cura do Curar pela metade
SUP_INCENDIAR = {"brand", "zyra", "lux", "xerath", "velkoz", "pyke", "swain", "leona", "nautilus", "blitzcrank",
                 "seraphine", "morgana", "hwei", "neeko", "zilean", "maokai", "rell"}
# controle que o Purificar tira (atordoar, enraizar, provocar, lentidão...; arremesso e supressão ele não tira)
CC_DURO = {"leona", "nautilus", "morgana", "lux", "rell", "alistar", "maokai", "amumu", "sejuani", "ashe",
           "malzahar", "skarner", "warwick", "zyra", "neeko", "seraphine", "thresh", "blitzcrank", "rakan",
           "lissandra", "twistedfate", "annie", "veigar", "sion", "nami", "vex", "ahri"}


def escolher_feiticos(analise, p, ini, ini_inf):
    """Feitiço junto do Flash pra ESSE jogo. Na seleção os feitiços deles não aparecem: deduz pelo campeão.
    - Purificar: 3+ campeões de controle duro (ou 2 com suporte de engage) e você é um ADC que morre preso.
    - Barreira: suporte que costuma ir de Incendiar (corta o Curar), ou 2+ assassinos.
    - Curar: o resto (ou o que você preferir em "feitico_padrao": "curar" / "barreira")."""
    tags = set((p or {}).get("tags") or [])
    duro = [i["nome"] for i in ini_inf if i["chave"] in CC_DURO]
    engage = [i["nome"] for i in ini_inf if i["chave"] in analise.GANCHO]
    incendiar = [i["nome"] for i in ini_inf if i["chave"] in SUP_INCENDIAR]
    preso = bool(tags & {"hipercarry", "imovel", "precisa_peel"}) or not (tags & {"autoprotecao"})
    if preso and (len(duro) >= 3 or (len(duro) >= 2 and engage)):
        return [4, 1], f"Purificar contra o controle de {', '.join(duro[:2])}"
    if incendiar:
        return [4, 21], f"Barreira: {incendiar[0]} costuma ir de Incendiar, que corta o Curar"
    if ini.get("mergulho", 0) >= 2:
        return [4, 21], "Barreira contra os assassinos deles"
    if str(analise.cfg.get("feitico_padrao", "curar")).lower().startswith("barr"):
        return [4, 21], None
    return [4, 7], None


# a runa principal e em que fase do jogo ela rende mais
RUNA_FASE = {8005: "cedo", 9923: "cedo", 8369: "cedo", 8112: "cedo", 8214: "cedo", 8229: "cedo",
             8008: "tarde", 8010: "tarde", 8437: "tarde", 8128: "tarde", 8360: "tarde",
             8021: "seguro", 8230: "seguro", 8439: "seguro", 8465: "seguro", 8351: "seguro"}
RUNAS_TARDIAS = {8236: "Tempestade Crescente", 8451: "Crescimento Excessivo", 8210: "Transcendência"}
APPS_RUNAS = r"porofessor|poro|blitz|u\.gg|ugg|mobalytics|op\.gg|opgg|itero|runeforge"


def plano_do_jogo(analise, ali_inf, ini_inf, eu=None):
    """Quem escala melhor: 'cedo' (eles escalam mais: você precisa ganhar cedo), 'tarde' (o seu time escala
    mais: jogue pro fim) ou None. Devolve (plano, explicação)."""
    tarde, cedo = analise.grupos.get("escala_tardia", set()), analise.grupos.get("forte_cedo", set())
    nos = ali_inf + ([eu] if eu else [])
    def saldo(lst):
        return sum(1 for i in lst if i["chave"] in tarde) - sum(1 for i in lst if i["chave"] in cedo)
    dif = saldo(ini_inf) - saldo(nos)
    if len(ini_inf) < 3:
        return None, ""
    if dif >= 2:
        quem = [i["nome"] for i in ini_inf if i["chave"] in tarde][:2]
        return "cedo", "eles escalam mais" + (f" ({', '.join(quem)})" if quem else "")
    if dif <= -2:
        quem = [i["nome"] for i in nos if i["chave"] in tarde][:2]
        return "tarde", "o seu time escala mais" + (f" ({', '.join(quem)})" if quem else "")
    return None, ""


def pagina_de_app(fonte):
    """A página que outro app (Porofessor, Blitz, U.GG...) colocou no client, se tiver. Prefere a que está em uso."""
    try:
        paginas = fonte.get("/lol-perks/v1/pages") or []
    except Exception:
        return None
    apps = [p for p in paginas if re.search(APPS_RUNAS, str(p.get("name", "")), re.I)
            and not str(p.get("name", "")).startswith("Assistente") and len(p.get("selectedPerkIds") or []) == 9]
    apps.sort(key=lambda p: not p.get("current"))
    return apps[0] if apps else None


def revisar_pagina(analise, pag, chave, ini, ini_inf, adcs_ini, ali_inf, eu):
    """Olha a página do outro app pra ESSE jogo: o que não encaixa e uma versão ajustada (mantém a principal dele,
    muda só o que o jogo pede). Devolve (app, [observações], opção pronta pra exportar ou None)."""
    app = re.search(APPS_RUNAS, pag.get("name", ""), re.I).group(0)
    app = {"poro": "Porofessor", "porofessor": "Porofessor"}.get(app.lower(), app.capitalize())
    perks = [int(x) for x in pag["selectedPerkIds"]]
    nomes = analise.nomes_runas()
    nome = lambda x: nomes.get(x) or NOMES_RUNA.get(x) or str(x)
    pg = {"nome": f"{app} ajustada", "primaria": pag.get("primaryStyleId"), "secundaria": pag.get("subStyleId"),
          "perks": perks}
    obs = []
    principal = perks[0]
    # 1) em que fase a runa principal rende x quem escala melhor nesse jogo
    plano, porque = plano_do_jogo(analise, ali_inf, ini_inf, eu)
    fase = RUNA_FASE.get(principal)
    if plano == "cedo" and fase in ("tarde", "seguro"):
        obs.append(f"{nome(principal)} rende mais no fim, mas {porque}: uma runa de pressão cedo encaixa mais")
    elif plano == "tarde" and fase == "cedo":
        obs.append(f"{nome(principal)} te deixa forte cedo e cai no fim, e {porque}: uma runa que escala encaixa mais")
    tardias = [RUNAS_TARDIAS[x] for x in perks[4:6] if x in RUNAS_TARDIAS]
    if plano == "cedo" and tardias:
        obs.append(f"a secundária tem {tardias[0]}, que só rende no fim: {porque}")
    # 2) lane difícil com runa de all-in
    m, pes = analise.match.get(chave, {}), analise.pessoal.get(chave, {})
    perde = [a["nome"] for a in adcs_ini if a["chave"] in m.get("perde", ()) or a["chave"] in pes.get("perde", ())]
    if perde and fase == "cedo" and principal in (9923, 8369):
        obs.append(f"{nome(principal)} é runa de briga, e a lane contra {perde[0]} é difícil")
    # 3) runas menores e fragmento pelo time deles (as mesmas regras das páginas do assistente)
    aj, notas = ajustes_contra(analise, ini, ini_inf)
    nova = adaptar_pagina(pg, aj)
    # eles escalam mais e a secundária só rende no fim: troca por Dominação (dano cedo)
    if plano == "cedo" and nova["primaria"] == 8000 and any(x in RUNAS_TARDIAS for x in nova["perks"][4:6]):
        if nova["secundaria"] == 8400 and OSSO in nova["perks"][4:6]:   # mantém o Osso, troca só a que escala
            nova["perks"][5] = 8242
        else:
            nova["perks"][4:6], nova["secundaria"] = [8139, 8135], 8100
        nova["adaptada"] = True
    trocas = [f"{nome(a)} → {nome(b)}" for a, b in zip(perks, nova["perks"]) if a != b]
    if trocas:
        obs.append("eu trocaria: " + "; ".join(trocas)
                   + (f" ({'; '.join(re.sub(r' *\(.*?\)', '', n) for n in notas)})" if notas else ""))
    opcao = None
    if nova.get("adaptada"):
        f1, f2 = escolher_feiticos(analise, analise.perfis.get(chave), ini, ini_inf)[0]
        opcao = {"nome": f"{app} ajustada", "pagina": nova, "feiticos": [f1, f2], "motivo_f": None,
                 "porque": "a do " + app + " com as trocas acima", "pts": 0, "ajustes": []}
    return app, obs, opcao, nome(principal)


POSICAO_CLIENT = {"top": "TOP", "jungle": "JUNGLE", "middle": "MIDDLE", "bottom": "BOTTOM", "utility": "UTILITY"}


def opcoes_runas_client(fonte, cid, pos):
    """Páginas recomendadas pelo PRÓPRIO client pra qualquer campeão e rota (pras rotas fora da bot,
    ou ADC sem páginas no regras.json). Mesmo formato do opcoes_runas."""
    try:
        recs = fonte.get(f"/lol-perks/v1/recommended-pages/champion/{cid}/position/"
                         f"{POSICAO_CLIENT.get(pos, 'NONE')}/map/11") or []
    except Exception:
        return []
    res = []
    for r in recs[:3]:
        perks = [p.get("id") if isinstance(p, dict) else p for p in (r.get("perks") or [])]
        if len(perks) != 9 or not r.get("primaryPerkStyleId"):
            continue
        nome = (r.get("keystone") or {}).get("name") or (r.get("perks")[0].get("name") if isinstance(
            r.get("perks")[0], dict) else "") or "Recomendada"
        feit = [x for x in (r.get("summonerSpellIds") or []) if x][:2]
        res.append({"nome": nome, "feiticos": feit if len(feit) == 2 else [4, 14], "motivo_f": None,
                    "porque": "recomendada pelo client pra essa rota", "pts": 0, "ajustes": [],
                    "pagina": {"nome": nome, "perks": perks, "primaria": r["primaryPerkStyleId"],
                               "secundaria": r.get("secondaryPerkStyleId")}})
    return res


# campeões simples e que se resolvem sozinhos, por rota (base quando você ainda não jogou a rota).
# Os seus de verdade vêm do histórico; "pool_por_rota" no config.json troca essa lista.
POOL_ROTA_PADRAO = {
    "top": ["Garen", "Malphite", "Darius", "Mordekaiser", "Sett", "Ornn", "Nasus"],
    "jungle": ["Warwick", "Amumu", "Vi", "Jarvan IV", "Xin Zhao", "Nunu & Willump", "Sejuani"],
    "middle": ["Annie", "Malzahar", "Lux", "Ahri", "Veigar", "Galio", "Viktor"],
    "utility": ["Leona", "Nautilus", "Lulu", "Thresh", "Braum", "Morgana", "Brand"],
}


def opcoes_runas(analise, chave, ini, adcs_ini, ini_inf):
    """Páginas de runa do regras.json -> "runas" pra esse campeão, ordenadas pra ESSE jogo.
    Devolve [{"nome", "pagina", "feiticos", "porque", "pts"}] (até 3)."""
    p = analise.perfis.get(chave)
    paginas = ((analise.r.get("runas") or {}).get(p["nome"]) if p else None) or []
    if not paginas:
        return []
    m = analise.match.get(chave, {})
    pes = analise.pessoal.get(chave, {})
    ganha = any(a["chave"] in m.get("ganha", ()) or a["chave"] in pes.get("bom_contra", ()) for a in adcs_ini)
    perde = any(a["chave"] in m.get("perde", ()) or a["chave"] in pes.get("perde", ()) for a in adcs_ini)
    engage = [i["nome"] for i in ini_inf if i["chave"] in analise.GANCHO]
    poke = [i["nome"] for i in ini_inf if i["chave"] in analise.POKE_SUP]
    feit, motivo_f = escolher_feiticos(analise, p, ini, ini_inf)
    aj, notas = ajustes_contra(analise, ini, ini_inf)
    res = []
    for pg in paginas:
        q = set(pg.get("quando", []))
        pts, motivos = 0.0, []
        if "padrao" in q:
            pts += 1
        if pg.get("wr"):
            pts += (pg["wr"] - 50) * 0.5
        if "lane_forte" in q and ganha:
            pts += 2
            motivos.append("você ganha essa lane: pune cedo")
        if "seguro" in q and (perde or engage):
            pts += 2.5
            motivos.append("lane difícil: aguenta" + (f" o engage de {engage[0]}" if engage else " a pressão"))
        if "seguro" in q and poke:
            pts += 1
            motivos.append(f"recupera vida contra o poke de {poke[0]}")
        if "anti_tanque" in q and ini.get("tanque", 0) >= 2:
            pts += 2.5
            motivos.append("luta longa contra os tanques deles")
        if "burst" in q and ini.get("tanque", 0) <= 1 and ini_inf:
            pts += 1.5
            motivos.append("time deles é frágil: dano rápido")
        if "seguro" in q and not (perde or engage or poke):
            pts -= 1
        porque = "; ".join(motivos[:2]) or pg.get("porque", "")
        if pg.get("wr"):
            porque += f" ({str(pg['wr']).replace('.', ',')}% de vitória)"
        res.append({"nome": pg["nome"], "pagina": adaptar_pagina(pg, aj), "feiticos": pg.get("feiticos") or feit,
                    "motivo_f": motivo_f if not pg.get("feiticos") else None, "porque": porque, "pts": pts})
    res.sort(key=lambda r: -r["pts"])
    for r in res:
        r["ajustes"] = notas if r["pagina"].get("adaptada") else []
    return res[:3]


def exportar_runas(fonte, opcao, nome_champ, cfg):
    """Cria (ou atualiza) a SUA página "Assistente" no client e coloca os feitiços. Nunca apaga páginas suas;
    sem espaço, só substitui a página atual se "runas_substituir_atual": true. Devolve (ok, mensagem)."""
    pg = opcao["pagina"]
    perks = [int(x) for x in pg["perks"]]
    prim, sub = int(pg["primaria"]), int(pg["secundaria"])
    # confere as runas com o próprio client (patch novo pode ter mudado alguma)
    try:
        estilos = {e["id"]: {pk for slot in e.get("slots", []) for pk in slot.get("perks", [])}
                   for e in (fonte.get("/lol-perks/v1/styles") or [])}
    except Exception:
        estilos = {}
    if estilos:
        ruins = [x for x in perks[:4] if x not in estilos.get(prim, set())] + \
                [x for x in perks[4:6] if x not in estilos.get(sub, set())]
        if ruins:
            return False, f"a página {pg['nome']} ficou desatualizada no patch (runas {ruins}); não exportei"
    dados = {"name": f"Assistente: {nome_champ}"[:25], "primaryStyleId": prim, "subStyleId": sub,
             "selectedPerkIds": perks, "current": True}
    try:
        paginas = fonte.get("/lol-perks/v1/pages") or []
        minhas = [x for x in paginas if str(x.get("name", "")).startswith("Assistente") and x.get("isDeletable")]
        # páginas que OUTROS apps criam sozinhos (Porofessor, Blitz, U.GG...): podem ser reaproveitadas
        de_app = [x for x in paginas if x.get("isEditable") and x.get("isDeletable") and
                  re.search(r"porofessor|poro|blitz|u\.gg|ugg|mobalytics|op\.gg|opgg|itero|runeforge",
                            str(x.get("name", "")), re.I) and x not in minhas]
        if minhas:
            fonte.enviar("DELETE", f"/lol-perks/v1/pages/{minhas[0]['id']}")
            paginas = [x for x in paginas if x.get("id") != minhas[0]["id"]]
        livres = ((fonte.get("/lol-perks/v1/inventory") or {}).get("ownedPageCount", 0)
                  - sum(1 for x in paginas if x.get("isDeletable")))
        nova = None
        if livres > 0 or minhas:
            nova = fonte.enviar("POST", "/lol-perks/v1/pages", dados)
        elif de_app:   # sem espaço: usa a página de outro app (ela é refeita por ele mesmo, não é sua)
            fonte.enviar("PUT", f"/lol-perks/v1/pages/{de_app[0]['id']}", dict(dados, id=de_app[0]["id"]))
            nova = {"id": de_app[0]["id"]}
        elif cfg.get("runas_substituir_atual", False):
            atual = next((x for x in paginas if x.get("current") and x.get("isEditable")), None)
            if not atual:
                return False, "sem espaço pra página nova e a página atual não pode ser editada"
            fonte.enviar("PUT", f"/lol-perks/v1/pages/{atual['id']}", dict(dados, id=atual["id"]))
            nova = {"id": atual["id"]}
        else:
            return False, ("sem espaço pra página nova: apague uma página de runas ou coloque "
                           "\"runas_substituir_atual\": true no config.json")
        if isinstance(nova, dict) and nova.get("id"):   # deixa ela como a página em uso
            try:
                fonte.enviar("PUT", "/lol-perks/v1/currentpage", nova["id"])
            except Exception:
                pass
            opcao["id_exportada"] = nova["id"]
    except Exception as e:
        return False, f"o client recusou a página de runas ({type(e).__name__}: {str(e)[:80]})"
    # feitiços: mantém o Flash na tecla em que você já usa
    f1, f2 = opcao["feiticos"]
    if not cfg.get("feiticos_auto", True):
        return True, f"{pg['nome']} (feitiços: você escolhe)"
    try:
        eu = next((m for m in (fonte.get("/lol-champ-select/v1/session") or {}).get("myTeam", [])
                   if m.get("cellId") == (fonte.get("/lol-champ-select/v1/session") or {}).get("localPlayerCellId")), {})
        flash_no_f = eu.get("spell2Id") == 4 or (eu.get("spell1Id") != 4 and
                                                 str(cfg.get("flash_na_tecla", "F")).upper() == "F")
        outro = f2 if f1 == 4 else f1
        if 4 in (f1, f2):   # Flash sempre na tecla em que você já usa
            a, b = (outro, 4) if flash_no_f else (4, outro)
        else:
            a, b = f1, f2
        fonte.enviar("PATCH", "/lol-champ-select/v1/session/my-selection", {"spell1Id": a, "spell2Id": b})
        feit_txt = f"{FEITICOS.get(f1, f1)} e {FEITICOS.get(f2, f2)}"
    except Exception:
        feit_txt = None
    return True, f"{pg['nome']}" + (f", com {feit_txt}" if feit_txt else " (os feitiços não deu pra trocar)")


# ---------------------------------------------------------------- automação da fila e da seleção (opcional)
def acao_minha(sessao):
    """A sua ação em andamento na seleção (ban ou pick ainda não confirmado), ou None."""
    eu = sessao.get("localPlayerCellId")
    for grupo in sessao.get("actions", []):
        for a in grupo:
            if a.get("actorCellId") == eu and a.get("isInProgress") and not a.get("completed"):
                return a
    return None


def tempo_restante(sessao):
    """Segundos que faltam na fase atual da seleção."""
    t = sessao.get("timer") or {}
    falta = (t.get("adjustedTimeLeftInPhase") or 0) / 1000
    agora_client = t.get("internalNowInEpochMs")
    if agora_client:
        falta -= max(0.0, time.time() - agora_client / 1000)
    return falta


class Automacao:
    """O que o assistente faz SOZINHO no client, cada coisa ligada no config.json:
    - "auto_aceitar": aceita a partida quando a fila encontra.
    - "auto_ban" / "auto_escolher": "hover" deixa o ban / o pick sugerido em hover na sua vez (só se você ainda não
      deixou nada em hover: o seu hover sempre vale); "desligado" não mexe.
    - "auto_travar": "nunca" (padrão), "fim_do_tempo" (confirma o que está em hover nos últimos segundos, pra você
      não perder o ban nem dar dodge) ou "na_hora" (confirma logo depois do hover, como quem deixa o PC sozinho).
    Nunca age no ARAM (lá tem banco e troca)."""

    def __init__(self, cfg, analise, fonte, voz):
        self.cfg, self.analise, self.fonte, self.voz = cfg, analise, fonte, voz
        self.feitos = set()        # (id da ação, o que foi feito): cada coisa uma vez só
        self.aceitou_em = 0

    def nova_selecao(self):
        self.feitos = set()

    def fila(self):
        """Fila encontrou partida: aceita (se ligado)."""
        if not self.cfg.get("auto_aceitar", False):
            return
        try:
            rc = self.fonte.get("/lol-matchmaking/v1/ready-check") or {}
            if rc.get("state") == "InProgress" and rc.get("playerResponse") == "None" \
                    and time.time() - self.aceitou_em > 5:
                self.fonte.enviar("POST", "/lol-matchmaking/v1/ready-check/accept")
                self.aceitou_em = time.time()
                self.voz.falar(fala_estilo(self.cfg, "aceitei"), 2, validade=15)
        except Exception as e:
            print("Não consegui aceitar a partida:", e)

    def _id(self, chave):
        try:
            return next(cid for cid, c in self.fonte.campeoes().items() if norm(c.get("name", "")) == chave)
        except StopIteration:
            return 0

    def selecao(self, sessao, out):
        """Na sua vez: hover do sugerido e, se ligado, confirma. Devolve um recado curto pra janela ou None."""
        if self.analise.aram:
            return None
        a = acao_minha(sessao)
        if not a:
            return None
        tipo = a.get("type")
        modo = self.cfg.get("auto_ban" if tipo == "ban" else "auto_escolher", "desligado")
        travar = self.cfg.get("auto_travar", "nunca")
        recado = None
        try:
            cid = a.get("championId") or 0
            if not cid and modo == "hover" and (a["id"], "hover") not in self.feitos:
                alvo = out.get("ban_sugerido") if tipo == "ban" else out.get("sugerido")
                cid_alvo = self._id(alvo) if alvo else 0
                pode = self.fonte.get("/lol-champ-select/v1/" + ("bannable" if tipo == "ban" else "pickable")
                                      + "-champion-ids") or []
                if cid_alvo and cid_alvo in pode:
                    self.fonte.enviar("PATCH", f"/lol-champ-select/v1/session/actions/{a['id']}",
                                      {"championId": cid_alvo})
                    self.feitos.add((a["id"], "hover"))
                    cid = cid_alvo
                    recado = f"Deixei {self.analise.nome(alvo)} em hover pro seu {'ban' if tipo == 'ban' else 'pick'}."
            falta = tempo_restante(sessao)
            if cid and (a["id"], "travou") not in self.feitos and (
                    travar == "na_hora" or (travar == "fim_do_tempo" and falta <= 4)):
                self.fonte.enviar("PATCH", f"/lol-champ-select/v1/session/actions/{a['id']}",
                                  {"championId": cid, "completed": True})
                self.feitos.add((a["id"], "travou"))
                nome = (self.fonte.campeoes().get(cid) or {}).get("name", "")
                recado = f"Confirmei {'o ban' if tipo == 'ban' else 'o pick'}: {nome}."
                self.voz.falar(fala_estilo(self.cfg, "travei_ban" if tipo == "ban" else "travei_pick", n=nome), 2)
        except Exception as e:
            recado = f"Não consegui mexer na seleção ({type(e).__name__})."
        return recado


# ---------------------------------------------------------------- análise
class Analise:
    def __init__(self, cfg, regras, fonte):
        self.cfg = cfg
        self.r = regras
        self.fonte = fonte  # ClientLoL ou Simulador (precisa de campeoes() e detalhe())
        self.aram = None    # True na seleção de ARAM (o trabalhador confere pelo client)
        self.meta_aram = {norm(k): v for k, v in (regras.get("meta_aram") or {}).items() if not k.startswith("_")}
        self.grupos = {g: {norm(x) for x in lst} for g, lst in regras["grupos"].items()}
        self.perfis = {norm(k): dict(v, nome=k) for k, v in regras["perfis"].items()}
        self.match = {norm(k): {"ganha": {norm(x) for x in v["ganha"]},
                                "perde": {norm(x) for x in v["perde"]}}
                      for k, v in regras["matchups"].items()}
        # pool da ranked: só o que você joga. "fora_da_ranked" fica de fora até você colocar de volta no pool.
        fora = {norm(x) for x in cfg.get("fora_da_ranked", [])}
        self.pool = [norm(x) for x in cfg.get("pool", []) if norm(x) not in fora] or list(self.perfis)
        self.pool_conforto = set(self.pool) | fora   # no ARAM, tudo que você já sabe jogar conta
        self.favs = {norm(x) for x in cfg.get("favoritos", [])}
        # sua mão: win rate do OP.GG (soma com o histórico local quando ele tiver mais jogos), matchups e bans seus
        self.taxas_opgg = {norm(k): tuple(v) for k, v in (cfg.get("taxas_opgg") or {}).items()}
        self.pessoal = {norm(k): {t: {norm(x) for x in v.get(t, [])} for t in ("perde", "bom_contra")}
                        for k, v in (cfg.get("matchups_pessoais") or {}).items()}
        self.ban_por = {norm(k): norm(v) for k, v in (cfg.get("ban_por_campeao") or {}).items()}
        self.elo_baixo = norm(cfg.get("elo", "")) in ("ferro", "bronze", "prata", "ouro")
        self.escolha_tela = None   # campeão clicado na tela do assistente (vale quando não tem hover no client)
        self.apelidos = {norm(k): v for k, v in cfg.get("apelidos", {}).items()}
        self.recorde = {}
        self.atualizar_recorde()
        # meta do patch (regras.json -> "meta") e como pesar favoritos e suporte (config.json)
        self.meta = {norm(k): v for k, v in (regras.get("meta") or {}).items() if not k.startswith("_")}
        # "meta": tier do patch pesa 2 por nível; "pool": sua mão primeiro, o tier só desempata (0,5 por nível)
        self.prioridade = cfg.get("prioridade", "meta")
        self.por_meta = self.prioridade == "meta"
        self.sup_confiavel = cfg.get("suporte_confiavel", True)
        sin = regras.get("sinergias") or {}
        self.sinergias = [{"lado": lado, "adcs": {norm(a) for a in r["adcs"]}, "com": {norm(c) for c in r["com"]},
                           "pts": r["pts"], "motivo": r["motivo"]}
                          for lado in ("aliados", "inimigos") for r in sin.get(lado, [])]

    def atualizar_recorde(self):
        """Vitórias/derrotas por campeão, das últimas 60 partidas salvas pelo coach."""
        self.recorde, self.contra, self.contra_com = {}, {}, {}
        try:
            with open(os.path.join(PASTA, "historico_partidas.json"), encoding="utf-8") as f:
                hist = json.load(f)[-60:]
        except Exception:
            return
        for h in hist:
            v, d = self.recorde.get(h.get("campeao"), (0, 0))
            self.recorde[h.get("campeao")] = (v + 1, d) if h.get("vitoria") else (v, d + 1)
            if h.get("oponente") and h.get("rota", "atirador") == "atirador":
                v, d = self.contra.get(h["oponente"], (0, 0))
                self.contra[h["oponente"]] = (v + 1, d) if h.get("vitoria") else (v, d + 1)
                par = (h.get("campeao"), h["oponente"])
                v, d = self.contra_com.get(par, (0, 0))
                self.contra_com[par] = (v + 1, d) if h.get("vitoria") else (v, d + 1)

    @staticmethod
    def porque(r, n=2):
        """Uma frase curta com o porquê do pick: motivos do JOGO (comp, lane, sua mão) antes de 'tier no patch'."""
        jogo = [p for p in r[2] if not p.startswith("tier")]
        return " e ".join((jogo or r[2])[:n])

    def nomes_runas(self):
        """Nome de cada runa pelo client (no idioma do seu client); cache da sessão."""
        if getattr(self, "_nomes_runas", None) is None:
            try:
                self._nomes_runas = {p["id"]: p.get("name", "") for p in (self.fonte.get("/lol-perks/v1/perks") or [])}
            except Exception:
                self._nomes_runas = {}
        return self._nomes_runas

    def minha_taxa(self, chave):
        """(vitórias, derrotas) com o campeão: o OP.GG do config ou as partidas salvas, a que tiver mais jogos."""
        opgg = self.taxas_opgg.get(chave)
        local = self.recorde.get(chave)
        cand = [x for x in (opgg, local) if x and x[0] + x[1] > 0]
        return max(cand, key=lambda x: x[0] + x[1]) if cand else None

    def _nome_base(self, chave):
        if chave in self.perfis:
            return self.perfis[chave]["nome"]
        try:  # campeão fora do pool de ADC: pega o nome do client
            return next(c.get("name") for c in self.fonte.campeoes().values() if norm(c.get("name", "")) == chave)
        except Exception:
            return chave

    def nome(self, chave):
        base = self._nome_base(chave)
        ap = self.apelidos.get(chave)
        return f"{base} ({ap})" if ap else base

    def falar_nome(self, chave):
        return self.apelidos.get(chave) or self._nome_base(chave)

    # --- informação de um campeão
    def info(self, cid):
        resumo = self.fonte.campeoes().get(cid, {})
        nome = resumo.get("name", str(cid))
        chave = norm(nome)
        det = self.fonte.detalhe(cid) or {}
        tipo = (det.get("tacticalInfo") or {}).get("damageType", "")
        funcoes = set(det.get("roles") or resumo.get("roles") or [])
        estilo = det.get("playstyleInfo") or {}
        if chave in self.perfis:
            dano = self.perfis[chave]["tipo"]
        elif tipo == "kMagic":
            dano = "AP"
        elif tipo == "kMixed":
            dano = "MISTO"
        elif tipo == "kPhysical":
            dano = "AD"
        else:
            dano = "AP" if "mage" in funcoes else "AD"
        g = {k for k, s in self.grupos.items() if chave in s}
        if "tank" in funcoes or estilo.get("durability", 0) >= 3:
            g.add("tanque")
        if "assassin" in funcoes and "marksman" not in funcoes:  # Vayne/Kai'Sa têm 'assassin', mas são ADC
            g.add("mergulho")
        return {"id": cid, "nome": nome, "chave": chave, "dano": dano, "funcoes": funcoes,
                "grupos": g, "cc": estilo.get("crowdControl", 1),
                "atirador": "marksman" in funcoes or chave in self.match}

    # --- lê a sessão do client
    def ler_sessao(self, s):
        eu_cell = s.get("localPlayerCellId")
        aliados, inimigos, eu, sup = [], [], None, None
        for m in s.get("myTeam", []):
            cid = m.get("championId") or 0
            intencao = False
            if not cid:
                cid, intencao = m.get("championPickIntent") or 0, True
            if m.get("cellId") == eu_cell:
                eu = {"id": cid, "intencao": intencao, "posicao": m.get("assignedPosition", "")}
            elif cid:
                aliados.append(cid)
                if m.get("assignedPosition") == "utility":
                    sup = {"id": cid, "intencao": intencao}
        for m in s.get("theirTeam", []):
            if m.get("championId"):
                inimigos.append(m["championId"])
        bans_inim, bans_aliados, minha_acao, fase_acao = [], [], None, None
        travado = False
        for grupo in s.get("actions", []):
            for a in grupo:
                if a.get("type") == "ban" and a.get("completed") and a.get("championId"):
                    (bans_aliados if a.get("isAllyAction") else bans_inim).append(a["championId"])
                if a.get("isInProgress"):
                    fase_acao = a.get("type")
                    if a.get("actorCellId") == eu_cell:
                        minha_acao = a.get("type")
                if a.get("actorCellId") == eu_cell and a.get("type") == "pick" and a.get("completed"):
                    travado = True
        b = s.get("bans") or {}
        for cid in b.get("theirTeamBans", []):
            if cid and cid not in bans_inim:
                bans_inim.append(cid)
        for cid in b.get("myTeamBans", []):
            if cid and cid not in bans_aliados:
                bans_aliados.append(cid)
        fase = (s.get("timer") or {}).get("phase", "")
        return {"eu": eu, "sup": sup, "aliados": aliados, "inimigos": inimigos, "bans_inim": bans_inim,
                "bans_aliados": bans_aliados, "minha_acao": minha_acao, "fase_acao": fase_acao,
                "fase": fase, "travado": travado}

    # --- contagens de uma composição
    def contar(self, infos):
        c = {"AD": 0, "AP": 0, "cc": 0, "cura": 0, "tanque": 0, "mergulho": 0, "engage": 0,
             "poke": 0, "encantador": 0, "nomes": {}}
        for i in infos:
            if i["dano"] == "MISTO":
                c["AD"] += 0.5
                c["AP"] += 0.5
            else:
                c[i["dano"]] += 1
            c["cc"] += i["cc"]
            for g in ("cura", "tanque", "mergulho", "engage", "poke", "encantador"):
                if g in i["grupos"]:
                    c[g] += 1
                    c["nomes"].setdefault(g, []).append(i["nome"])
        c["ad"], c["ap"] = c["AD"], c["AP"]
        return c

    # --- leitura dos bans inimigos
    def ler_bans(self, bans):
        infos = [self.info(b) for b in bans]
        textos, falas, planos = [], [], []
        usados = set()
        for regra in self.r["leitura_bans"]:
            g = regra["grupo"]
            achou = [i["nome"] for i in infos if i["nome"] not in usados and (
                     i["chave"] in self.grupos.get(g, set()) or g in i["grupos"])]
            usados.update(achou)
            if achou:
                champs = ", ".join(achou)
                textos.append(regra["texto"].format(champs=champs))
                falas.append(regra["fala"].format(champs=champs))
                planos.append(regra["plano"])
        meus = [self.nome(i["chave"]) for i in infos if i["chave"] in self.pool]
        if meus:
            textos.append("Do seu pool, banido: " + ", ".join(meus) + ".")
        return textos, falas, planos

    # --- pontua cada ADC do pool
    GANCHO = {"blitzcrank", "thresh", "pyke", "nautilus", "leona", "rell", "alistar", "rakan", "maokai", "braum"}
    POKE_SUP = {"lux", "xerath", "zyra", "brand", "velkoz", "seraphine", "karma", "hwei", "neeko", "swain"}

    def pontuar(self, ali, ini, adcs_inimigos, planos, indisponiveis, meu_sup=None, ini_inf=(), extra=()):
        """Pontua o pool (e 'extra': um campeão que você escolheu fora do pool, pra dizer se vale)."""
        res = []
        gancho = [i["nome"] for i in ini_inf if i["chave"] in self.GANCHO]
        poke_sup = [i["nome"] for i in ini_inf if i["chave"] in self.POKE_SUP]
        for chave in self.pool + [x for x in extra if x not in self.pool]:
            if chave in indisponiveis or chave not in self.perfis:
                continue
            p = self.perfis[chave]
            tags = set(p["tags"])
            pts, motivos = 0.0, []

            def add(v, txt):
                nonlocal pts
                pts += v
                if txt:
                    motivos.append((v, txt))

            # força no patch atual
            tier = self.meta.get(chave)
            if tier:
                rotulo = {5: "S", 4: "A", 3: "B", 2: "C", 1: "D"}.get(tier, "?")
                peso = 2.0 if self.por_meta else 0.5 if self.prioridade == "pool" else 1.0
                add((tier - 3) * peso, f"tier {rotulo} no patch" if tier >= 4 else
                    (f"fraco no patch (tier {rotulo})" if tier <= 2 else None))
            # elo baixo: o time raramente te protege, então vale campeão que causa dano e se resolve sozinho
            if self.elo_baixo:
                if tags & {"duelista", "anti_tanque", "lane_forte", "all_in", "emboscada", "snowball", "dano_misto"}:
                    add(1, "tem dano pra carregar no seu elo")
                if tags & {"utilidade", "precisa_peel", "combo_engage", "combo_encantador"}:
                    add(-1.5, "depende do time pra render")
            # sem confiar no suporte: ADC que se vira sozinho vale mais
            if not self.sup_confiavel:
                if "autoprotecao" in tags or "seguro" in tags:
                    add(1.5, "se vira sem depender do suporte")
                if "precisa_peel" in tags or "combo_engage" in tags:
                    add(-1.5, "depende muito do suporte")
            # sinergia com o SEU suporte (a lista de suportes de cada ADC fica no regras.json)
            if meu_sup:
                combina = {norm(x) for x in p.get("suportes", "").split(",")}
                if meu_sup["chave"] in combina:
                    add(3 if self.sup_confiavel else 1.5, f"combina com {meu_sup['nome']}")
                elif "encantador" in meu_sup["grupos"] and "combo_engage" in tags and "precisa_peel" not in tags:
                    add(-1, f"{meu_sup['nome']} não dá o engage que você precisa")
                elif "engage" in meu_sup["grupos"] and "precisa_peel" in tags:
                    add(-1, f"{meu_sup['nome']} protege pouco um hipercarry")
            # suporte deles
            if gancho:
                if "imovel" in tags:
                    add(-1.5, f"sofre contra o engage de {gancho[0]}")
                elif "autoprotecao" in tags or "anti_all_in" in tags:
                    add(1, f"escapa do engage de {gancho[0]}")
            if poke_sup and ("alcance" in tags or "poke" in tags):
                add(1, f"aguenta o poke de {poke_sup[0]}")
            # duplas famosas e campeões que atrapalham esse ADC (regras.json -> "sinergias")
            for regra in self.sinergias:
                if chave not in regra["adcs"]:
                    continue
                alvo = ali["_lista"] if regra["lado"] == "aliados" else ini_inf
                achou = next((i for i in alvo if i["chave"] in regra["com"]), None)
                if achou:
                    add(regra["pts"], regra["motivo"].format(com=achou["nome"]))
            # matchup de lane
            pes = self.pessoal.get(chave, {})
            for adv in adcs_inimigos:
                m = self.match.get(chave, {})
                # o que você sabe da sua mão passa na frente da tabela geral
                if adv["chave"] in pes.get("perde", ()):
                    v, d = self.contra_com.get((chave, adv["chave"]), (0, 0))
                    add(-6, f"é o seu pior matchup, contra {cm.art(adv['nome'])} {adv['nome']}"
                        + (f" ({v}V {d}D)" if v + d >= 3 else ""))
                elif adv["chave"] in pes.get("bom_contra", ()):
                    add(3, f"na sua mão rende contra {cm.art(adv['nome'])} {adv['nome']}")
                elif adv["chave"] in m.get("ganha", ()):
                    add(2.5, f"ganha a lane {cm.art(adv['nome'], 'do')} {adv['nome']}")
                elif adv["chave"] in m.get("perde", ()):
                    add(-4, f"perde a lane {cm.art(adv['nome'], 'pro')} {adv['nome']}")
            if not adcs_inimigos:
                if "blind_seguro" in tags:
                    add(1.5, "pick seguro sem ver o ADC deles")
                if "escala" in tags and "lane_forte" not in tags:
                    add(-0.5, None)
            # dano do time
            if ali["AP"] >= 3 and p["tipo"] == "AD":
                add(2, "seu time já tem muito AP, falta dano físico")
            if ali["AD"] >= 3 and p["tipo"] in ("AP", "MISTO"):
                add(3 if p["tipo"] == "AP" else 1.5, "seu time tá muito AD, equilibra o dano")
            if ali["AD"] >= 3 and p["tipo"] == "AD":
                add(-0.5, None)
            # tanques inimigos
            if ini["tanque"] >= 2 and "anti_tanque" in tags:
                add(3, "derrete os tanques deles")
            elif ini["tanque"] >= 1 and "anti_tanque" in tags:
                add(1, None)
            if ini["tanque"] >= 3 and "poke" in tags and "anti_tanque" not in tags:
                add(-1, None)
            # assassinos / mergulho inimigo
            if ini["mergulho"] >= 2:
                if "imovel" in tags:
                    add(-2, "sofre com tanto assassino")
                if "autoprotecao" in tags or "anti_all_in" in tags:
                    add(1.5, "se protege bem contra assassino")
            # engage inimigo
            if ini["engage"] >= 2 and "anti_all_in" in tags:
                add(1.5, "segura o engage deles")
            if ini["engage"] >= 2 and "imovel" in tags:
                add(-1, None)
            # nosso time
            if ali["encantador"] >= 1:
                if "precisa_peel" in tags or "hipercarry" in tags:
                    add(1.5, "seu suporte encantador protege hipercarry")
                if "combo_encantador" in tags:
                    add(2, "combina com suporte encantador")
            if ali["engage"] >= 2:
                if "combo_engage" in tags or "all_in" in tags:
                    add(2, "seu time tem engage pra você seguir")
                if "reset" in tags or "teamfight" in tags:
                    add(1, None)
            elif ali["engage"] == 0 and len(ali["_lista"]) >= 3 and "engage_proprio" in tags:
                add(2, "seu time não tem iniciação, o R ajuda")
            if ali["poke"] >= 2 and ("poke" in tags or "cerco" in tags):
                add(2, "fecha uma comp de poke com seu time")
            if ali["tanque"] >= 2 and ("hipercarry" in tags):
                add(1, "tem frontline pra te proteger")
            # o que os bans inimigos sugerem
            if "poke" in planos and ("alcance" in tags or "anti_all_in" in tags):
                add(1, "os bans indicam poke deles, alcance ajuda")
            if "fragil" in planos and ("all_in" in tags or "mergulho" in tags):
                add(1, "os bans indicam backline frágil, all-in pune")
            if "cedo" in planos and "escala" in tags:
                add(1, "eles querem jogo curto, mas você escala")
            if "escala" in planos and "lane_forte" in tags:
                add(1, "ADC deles deve escalar, pressione cedo")
            # seu histórico com o campeão (precisa de 5+ partidas)
            reg = self.minha_taxa(chave)
            if self.prioridade == "pool" and reg:
                # sua mão primeiro: win rate puxado pra 50% quando tem poucos jogos (10 jogos de 50% "a mais"),
                # mais um bônus de conforto por quantidade de jogos
                v, d = reg
                ajust = (v + 5) / (v + d + 10)
                add(max(-3.0, min(3.0, (ajust - 0.5) * 15)) + min(1.5, (v + d) / 40),
                    f"você tem {round(100 * v / (v + d))}% de vitória de {self.perfis[chave]['nome']} ({v + d} jogos)"
                    if v + d >= 8 and v / (v + d) >= 0.55 else None)
                if v + d >= 8 and v / (v + d) <= 0.42:
                    add(-1, f"seu histórico de {self.perfis[chave]['nome']} tá ruim ({v}V {d}D)")
            elif reg and reg[0] + reg[1] >= 5:
                taxa = reg[0] / (reg[0] + reg[1])
                if taxa >= 0.58:
                    add(1.5, f"você vai bem de {self.perfis[chave]['nome']} ({reg[0]}V {reg[1]}D)")
                elif taxa <= 0.40:
                    add(-1.5, f"seu histórico de {self.perfis[chave]['nome']} tá ruim ({reg[0]}V {reg[1]}D)")
            # preferência pessoal
            if chave in self.favs and not self.por_meta:
                bonus = max(self.cfg.get("bonus_favorito", 2.5), 2.5)
                perde = any(adv["chave"] in self.match.get(chave, {}).get("perde", ()) for adv in adcs_inimigos)
                pior = any(adv["chave"] in pes.get("perde", ()) for adv in adcs_inimigos)
                add(0 if pior else bonus / 2 if perde else bonus, None)  # favorito não salva matchup perdido
            motivos.sort(key=lambda m: -abs(m[0]))
            res.append((pts, chave, [t for v, t in motivos if v > 0][:3], [t for v, t in motivos if v < 0][:2]))
        res.sort(key=lambda x: -x[0])
        return res

    # --- sugestão de ban: quem countera mais do seu pool favorito
    def sugerir_ban(self, ja_banidos, para=None):
        """Quem vale banir PRA VOCÊ: pesa os campeões que você realmente joga (favoritos, os que mais jogou,
        os fortes do patch no seu pool), contra quem você mais perde no seu histórico de verdade e a força
        dele no patch. Nunca sugere quem está em "nao_banir" no config (ex.: você já sabe jogar contra);
        "ban_preferido" passa na frente. Devolve [(chave, [motivos])] até 3."""
        nao = {norm(x) for x in self.cfg.get("nao_banir", [])}
        sempre = [norm(x) for x in self.cfg.get("ban_preferido", [])]
        # seus picks prováveis, com peso
        foco = {}
        for c in self.pool:
            v, d = self.minha_taxa(c) or (0, 0)
            peso = min(3.0, (v + d) / 2)                        # o quanto você joga ele
            peso += 1.5 if c in self.favs else 0
            peso += 0.5 if self.meta.get(c, 3) >= 4 else 0      # forte no patch: você deve pegar
            if peso:
                foco[c] = peso
        foco = foco or {c: 1.0 for c in self.pool}
        if para:  # você deixou um campeão em hover: o ban é pra proteger ELE
            foco = {para: 1.0}
        total = sum(foco.values())
        cand = {}
        for c, peso in foco.items():
            pes = self.pessoal.get(c, {})
            perde = (set(self.match.get(c, {}).get("perde", ())) - pes.get("bom_contra", set())) | pes.get("perde", set())
            for x in perde:
                cand.setdefault(x, [0.0, []])
                cand[x][0] += peso * (1.5 if x in pes.get("perde", ()) else 1)
                cand[x][1].append(c)
        # ban padrão de um campeão seu (ex.: Caitlyn -> Jhin): com ele em hover, ou se ele é o seu principal
        principal = max(foco, key=foco.get) if foco else None
        padrao = self.ban_por.get(para) if para else self.ban_por.get(principal)
        if padrao:
            cand.setdefault(padrao, [0.0, []])
        for x in sempre:
            cand.setdefault(x, [0.0, []])
        notas = []
        for x, (soma, quem) in cand.items():
            if x in ja_banidos or x in nao or x in self.favs:
                continue
            motivos, pts = [], 3 * soma / total
            if quem and para:
                motivos.append(f"ganha a lane {cm.art(self.match_nome(para), 'do')} {cm.art(self.match_nome(para), 'seu')} "
                               f"{self.match_nome(para)}")
                pts += 1.0
            elif quem:
                principais = sorted(quem, key=lambda c: -foco[c])[:2]
                motivos.append("countera " + " e ".join(self.match_nome(c) for c in principais)
                               + (f" e mais {len(quem) - 2}" if len(quem) > 2 else ""))
            tier = self.meta.get(x, 3)
            pts += (tier - 3) * 0.8
            if tier >= 4:
                motivos.append(f"tier {'S' if tier == 5 else 'A'} no patch")
            # suas partidas de verdade contra ele (com o campeão em hover, se tiver dado)
            v, d = self.contra_com.get((para, x), (0, 0)) if para else (0, 0)
            if v + d < 2:
                v, d = self.contra.get(x, (0, 0))
            if d >= 2 and d > v:
                pts += min(3.0, 1.5 * (d - v))
                motivos.insert(0, f"te venceu {d} de {v + d} vezes")
            elif v >= d + 2:
                pts -= 1.5
                motivos.append(f"você costuma ganhar dele ({v}V {d}D)")
            if x in sempre:
                pts += 5
                motivos.insert(0, "seu ban preferido")
            if x == padrao:
                dono = para or principal
                pts += 6 if para else 4
                motivos.insert(0, f"seu ban padrão de {self.match_nome(dono)}")
            notas.append((pts, x, motivos))
        notas.sort(key=lambda n: -n[0])
        return [(x, m) for _, x, m in notas[:3]]

    def dicas_build(self, minha, ini):
        tipo = "AP" if minha["dano"] == "AP" else "AD"
        textos, falas, usados = [], [], set()
        for b in self.r["builds"]:
            if b["cond"] in usados:
                continue
            if ini.get(b["cond"], 0) >= b["min"]:
                usados.add(b["cond"])
                textos.append(b[tipo])
                if b.get("fala"):
                    falas.append(b["fala"])
        return textos, falas

    def condicoes(self, ini):
        """Quais ameaças do time inimigo pedem ajuste de build (o coach confere depois)."""
        motivos = {"cura": "eles tinham cura", "tanque": "eles tinham tanques", "mergulho": "eles tinham assassinos",
                   "ap": "eles tinham muito dano mágico", "ad": "eles eram quase todos AD", "cc": "eles tinham muito CC"}
        conds = {}
        for b in self.r["builds"]:
            if b["cond"] not in conds and ini.get(b["cond"], 0) >= b["min"]:
                nomes = ini["nomes"].get(b["cond"])
                conds[b["cond"]] = motivos.get(b["cond"], b["cond"]) + (f" ({', '.join(nomes)})" if nomes else "")
        return conds

    # --- análise completa: devolve o que mostrar e o que falar
    def analisar(self, sessao):
        if self.aram:
            return self.analisar_aram(sessao)
        e = self.ler_sessao(sessao)
        e["_sessao"] = sessao
        ali_inf = [self.info(c) for c in e["aliados"]]
        ini_inf = [self.info(c) for c in e["inimigos"]]
        ali, ini = self.contar(ali_inf), self.contar(ini_inf)
        ali["_lista"] = ali_inf
        adcs_ini = [i for i in ini_inf if i["chave"] in self.match
                    and ("marksman" in i["funcoes"] or not i["funcoes"])]
        if not adcs_ini:
            adcs_ini = [i for i in ini_inf if i["chave"] in self.match]
        bans = [self.info(b) for b in e["bans_inim"] + e["bans_aliados"]]
        indisp = {i["chave"] for i in ali_inf + ini_inf + bans}
        txt_bans, fala_bans, planos = self.ler_bans(e["bans_inim"])

        out = {"secoes": [], "falas": [], "conds": self.condicoes(ini) if ini_inf else {},
               "sugerido": None, "campeao": None}
        fase = {"PLANNING": "Planejamento", "BAN_PICK": "Bans e picks", "FINALIZATION": "Finalização",
                "GAME_STARTING": "Começando"}.get(e["fase"], e["fase"] or "Seleção")
        if e["minha_acao"] == "ban":
            fase = "SUA VEZ DE BANIR"
        elif e["minha_acao"] == "pick":
            fase = "SUA VEZ DE ESCOLHER"
        out["fase"] = fase
        pos = (e["eu"] or {}).get("posicao") or ""
        if pos and pos != "bottom":
            return self.analisar_outra_rota(e, pos, ali, ini, ali_inf, ini_inf, txt_bans, fala_bans, out)

        # ban
        if e["fase"] in ("PLANNING", "BAN_PICK") and (e["fase_acao"] in (None, "ban") and not ini_inf):
            # campeão em hover (seu blind/planejamento): o ban protege ele
            hover = self.info(e["eu"]["id"]) if e["eu"] and e["eu"].get("id") else None
            para = hover["chave"] if hover and hover["chave"] in self.match else None
            if not para and self.escolha_tela in self.match:   # sem hover: vale o campeão clicado na tela
                para = self.escolha_tela
            # nunca sugere banir quem o seu time deixou em hover
            ja = {i["chave"] for i in bans} | {i["chave"] for i in ali_inf}
            sug = self.sugerir_ban(ja, para=para)
            if sug:
                out["ban_sugerido"] = sug[0][0]
                nomes = [self.match_nome(k) for k, m in sug]
                titulo = (f"Ban {cm.art(self.match_nome(para), 'pro')} {cm.art(self.match_nome(para), 'seu')} {self.match_nome(para)} (a escolha é sua)" if para
                          else "Sugestão de ban (a escolha é sua)")
                dica = (["Trocou o hover? O ban muda junto."] if para else
                        ["Deixe seu campeão em hover no começo que eu ajusto o ban pra ele."]
                        if not hover else [f"Ainda não tenho os matchups de {hover['nome']}: ban pelo seu pool."])
                out["secoes"].append((titulo, [
                    f"{self.match_nome(k)}: {', '.join(m) if m else 'forte contra o seu pool'}" for k, m in sug]
                    + dica + ["Já sabe jogar contra algum? Coloque em \"nao_banir\" no config.json."]))
                if e["minha_acao"] == "ban" or (para and e["fase"] == "PLANNING"):
                    if para:
                        frase = fala_estilo(self.cfg, "ban_para", n=self.falar_nome(para), ban=nomes[0],
                                            o_ban=cm.art(nomes[0]), sua=cm.art(self.falar_nome(para), "seu"))
                    else:
                        frase = fala_estilo(self.cfg, "ban_cego", ban=nomes[0], o_ban=cm.art(nomes[0])) \
                                + (f": {sug[0][1][0]}" if sug[0][1] else "")
                    out["falas"].append(("ban", frase, f"{para}-{sug[0][0]}"))

        if txt_bans:
            out["secoes"].append(("Leitura dos bans deles", txt_bans))
            out["falas"].append(("lbans", fala_bans[0]))

        meu_id = e["eu"]["id"] if e["eu"] else 0
        minha = self.info(meu_id) if meu_id else None
        if minha:
            out["campeao"] = minha["chave"]

        meu_sup = self.info(e["sup"]["id"]) if e.get("sup") else None
        if meu_sup:
            out["secoes"].append(("Seu suporte", [f"{meu_sup['nome']}" + (" (ainda escolhendo)" if e["sup"]["intencao"] else "")
                                                  + " — as sugestões já levam em conta."]))
        # sugestão de pick (até travar): 1 ou 2 opções na tela, clicáveis; a voz reage à sua escolha
        if not e["travado"]:
            # sua escolha: o hover no client vale; sem hover, vale o clique na tela do assistente
            escolha = minha if minha and minha["chave"] in self.perfis else None
            if not escolha and self.escolha_tela in self.perfis:
                escolha = {"chave": self.escolha_tela, "nome": self.perfis[self.escolha_tela]["nome"]}
            extra = [escolha["chave"]] if escolha else []
            ranking = self.pontuar(ali, ini, adcs_ini, planos, indisp, meu_sup, ini_inf, extra=extra)
            no_pool = [r for r in ranking if r[1] in self.pool]
            if no_pool:
                # a voz fica nos seus favoritos; só sugere outro se ele for MUITO melhor nesse jogo
                fav = None if self.por_meta else next((r for r in no_pool if r[1] in self.favs), None)
                melhor = no_pool[0]
                fav_perde = fav and any("perde a lane" in c or "pior matchup" in c for c in fav[3])
                if fav and melhor[1] not in self.favs and melhor[0] - fav[0] < (1 if fav_perde else 3):
                    melhor = fav
                vice = next((r for r in no_pool if r is not melhor), None)
                # duas opções; se uma é claramente a melhor (3+ pontos de folga), mostra só ela
                unica = not vice or melhor[0] - vice[0] >= 3
                opcoes = [melhor] if unica else [melhor, vice]
                linhas = []
                for r in opcoes:
                    pq = self.porque(r) or "encaixa bem no geral"
                    linhas.append(f"{self.nome(r[1])} — {pq[0].upper() + pq[1:]}."
                                  + (f" (atenção: {'; '.join(r[3])})" if r[3] else ""))
                titulo = ("Sua escolha" if unica else "Suas opções") + " — clique pra escolher"
                if adcs_ini:
                    titulo += " (contra " + ", ".join(i["nome"] for i in adcs_ini) + ")"
                out["secoes"].append((titulo, linhas))
                out["opcoes"] = [r[1] for r in opcoes]
                top_pts, top, pros, _ = melhor
                out["sugerido"] = top
                if e["fase"] in ("BAN_PICK", "PLANNING") and (ali_inf or ini_inf or e["minha_acao"] == "pick"):
                    pq = self.porque(melhor)
                    if unica:   # tom de coach: confiante, uma frase só com o porquê do jogo
                        frase = fala_estilo(self.cfg, "pick_forte", n=self.falar_nome(top)) + (f": {pq}" if pq else "")
                    else:
                        frase = fala_estilo(self.cfg, "duas", n1=self.falar_nome(top), n2=self.falar_nome(vice[1])) \
                                + (f": {pq}" if pq else "")
                    out["falas"].append(("pick", frase, "-".join(out["opcoes"])))

                # sua escolha (hover ou clique): é a melhor? tem certeza? esse jogo não é pra ele?
                if escolha:
                    meu = next((r for r in ranking if r[1] == escolha["chave"]), None)
                    nome_h = self.falar_nome(escolha["chave"])
                    a_h = cm.art(nome_h)
                    rec = melhor if melhor[1] != escolha["chave"] else None
                    frase, ident, linhas_h = None, None, []
                    if meu is None:   # banido ou pego por alguém
                        frase = f"{nome_h} não tá mais disponível. " + fala_estilo(self.cfg, "vai_de", n=self.falar_nome(top)) \
                                + (f": {self.porque(melhor, 1)}" if melhor[2] else "")
                        ident = f"indisp-{escolha['chave']}-{top}"
                        linhas_h.append(f"{escolha['nome']} foi banido ou escolhido: vá de {self.nome(top)}.")
                    elif not rec:      # escolheu a melhor
                        frase = fala_estilo(self.cfg, "certo", a=a_h, n=nome_h) \
                                + (f": {self.porque(meu, 1)}" if meu[2] else "")
                        ident = f"certo-{escolha['chave']}"
                        linhas_h.append(f"✓ {escolha['nome']} é a melhor escolha desse jogo. Pode travar.")
                    else:
                        perde = [c for c in meu[3] if c.startswith("perde a lane") or "pior matchup" in c]
                        gap = rec[0] - meu[0]
                        motivo_rec = self.porque(rec, 1)
                        if perde or gap >= 4 or escolha["chave"] not in self.pool:
                            problema = perde[0] if perde else (meu[3][0] if meu[3] else
                                                               "tá fora da sua ranked" if escolha["chave"] not in self.pool
                                                               else "outro encaixa bem melhor")
                            frase = fala_estilo(self.cfg, "ruim", a=a_h, n=nome_h, alt=self.falar_nome(top)) \
                                + (f": {motivo_rec}" if motivo_rec else "")
                            ident = f"ruim-{escolha['chave']}-{top}"
                            linhas_h.append(f"⚠ Esse jogo não é bom pra {escolha['nome']} ({problema}). "
                                            f"Melhor: {self.nome(top)}" + (f" — {motivo_rec}" if motivo_rec else "") + ".")
                        elif gap >= 1:
                            frase = fala_estilo(self.cfg, "duvida", a=a_h, n=nome_h, alt=self.falar_nome(top)) \
                                + (f": {motivo_rec}" if motivo_rec else "")
                            ident = f"duvida-{escolha['chave']}-{top}"
                            linhas_h.append(f"? {escolha['nome']} dá, mas {self.nome(top)} é melhor"
                                            + (f" ({motivo_rec})" if motivo_rec else "") + ". Tem certeza?")
                        else:          # praticamente empatado com a melhor
                            frase = fala_estilo(self.cfg, "ok", a=a_h, n=nome_h) \
                                + (f": {self.porque(meu, 1)}" if meu[2] else "")
                            ident = f"ok-{escolha['chave']}"
                            linhas_h.append(f"✓ {escolha['nome']} tá tão bom quanto {self.nome(top)}. Pode travar.")
                    out["escolhido"] = escolha["chave"]
                    out["secoes"].insert(0, (f"Sua escolha: {escolha['nome']}", linhas_h))
                    if frase:
                        # com escolha, a voz fala do SEU campeão em vez de repetir as opções
                        out["falas"] = [f for f in out["falas"] if f[0] != "pick"]
                        out["falas"].append(("pick", frase, ident))
        else:
            self.escolha_tela = None   # travou: o clique da tela não vale mais

        # runas e feitiços pro campeão escolhido (hover, clique na tela ou travado): lista clicável -> exporta
        alvo = minha["chave"] if minha and minha["chave"] in self.perfis else \
            (self.escolha_tela if self.escolha_tela in self.perfis and not e["travado"] else None)
        if alvo and self.cfg.get("runas_auto", "clique") != "desligado":
            ops = opcoes_runas(self, alvo, ini, adcs_ini, ini_inf)
            if ops:
                linhas_r = []
                for n, o in enumerate(ops, 1):
                    f1, f2 = o["feiticos"]
                    linhas_r.append(f"[{n}] {o['nome']} + {FEITICOS.get(f1, f1)}/{FEITICOS.get(f2, f2)} — "
                                    + (o["porque"][0].upper() + o["porque"][1:] if o["porque"] else "boa no geral")
                                    + (f". {o['motivo_f']}." if o.get("motivo_f") else ""))
                # todo mundo escolheu (os 10 campeões travados): agora o time deles está completo, hora da runa
                meu_t = sessao.get("myTeam") or []
                deles = sessao.get("theirTeam") or []
                todos = bool(meu_t) and bool(deles) and all(m.get("championId") for m in meu_t + deles)
                if todos:
                    o1 = ops[0]
                    frase = fala_estilo(self.cfg, "hora_runa", n=o1["nome"])
                    if o1.get("ajustes"):   # na voz, sem a lista de nomes
                        frase += ", com " + re.sub(r"\s*\(.*?\)", "", o1["ajustes"][0])
                    elif o1["porque"]:
                        frase += ": " + re.sub(r"\s*\(.*?\)", "", o1["porque"])
                    out["falas"].append(("runa_hora", frase, f"runa-{alvo}"))
                aj_txt = next((o["ajustes"] for o in ops if o.get("ajustes")), [])
                if aj_txt:   # a mesma adaptação vale pras páginas que aceitam
                    linhas_r.append("Adaptadas pro time deles: " + "; ".join(aj_txt) + ".")
                # a página que o Porofessor (ou outro app) colocou: o que não encaixa nesse jogo
                pag = pagina_de_app(self.fonte) if self.cfg.get("revisar_runas_de_app", True) else None
                if pag:
                    eu_i = minha if minha and minha["chave"] == alvo else None
                    app, obs, op_app, principal = revisar_pagina(self, pag, alvo, ini, ini_inf, adcs_ini, ali_inf, eu_i)
                    if op_app:
                        ops.append(op_app)
                        linhas_r.append(f"[{len(ops)}] {app} ajustada pra esse jogo (mantém {principal})")
                    out["secoes"].append((f"Página do {app}: {principal}",
                                          [o[0].upper() + o[1:] + "." for o in obs] or
                                          [f"✓ A página do {app} encaixa nesse jogo."]))
                    if obs and todos:
                        out["falas"].append(("runa_app", fala_estilo(self.cfg, "runa_app", app=app,
                                                                       o=re.sub(r"\s*\(.*?\)", "", obs[0])),
                                             f"app-{alvo}-{obs[0][:30]}"))
                out["secoes"].append(((f"⏰ Hora da runa! " if todos else "")
                                      + f"Runas pra {self.nome(alvo)} — clique pra exportar", linhas_r))
                out["runas_opcoes"] = ops
                out["runas_champ"] = self.perfis[alvo]["nome"]

        # composição inimiga
        if ini_inf:
            linhas = []
            if ini["tanque"] >= 2:
                linhas.append(f"Muito tanque ({', '.join(ini['nomes']['tanque'])}): luta longa, seu DPS decide.")
            if ini["mergulho"] >= 2:
                linhas.append(f"Muito assassino/mergulho ({', '.join(ini['nomes']['mergulho'])}): fique perto do time e da visão.")
            if ini["poke"] >= 2:
                linhas.append(f"Comp de poke ({', '.join(ini['nomes']['poke'])}): entre rápido ou recue, não fique tomando dano.")
            if ini["engage"] >= 3:
                linhas.append(f"Muito engage ({', '.join(ini['nomes']['engage'][:4])}): guarde flash e não fique na frente.")
            if ini["AP"] >= 3:
                linhas.append("Time deles é bem AP.")
            elif ini["AD"] >= 4:
                linhas.append("Time deles é quase todo AD.")
            if linhas:
                out["secoes"].append(("Composição deles", linhas))

        # depois de travar: lane + build
        if minha and (e["travado"] or e["fase"] == "FINALIZATION"):
            linhas, falas_b = [], []
            m = self.match.get(minha["chave"], {})
            for adv in adcs_ini:
                if adv["chave"] in m.get("perde", ()):
                    linhas.append(f"{adv['nome']} te countera na lane: não troque no nível 1–3, farme perto da torre e jogue pro seu pico.")
                    falas_b.append(f"{adv['nome']} ganha sua lane, jogue seguro no começo")
                elif adv["chave"] in m.get("ganha", ()):
                    linhas.append(f"Você ganha a lane {cm.art(adv['nome'], 'do')} {adv['nome']}: pressione, negue farm e chame o jungle.")
                    falas_b.append(f"você ganha a lane {cm.art(adv['nome'], 'do')} {adv['nome']}, pressione")
                d = av.dica_contra(self.r.get("contra"), minha["nome"], adv["nome"], adv.get("grupos"), "lane")
                if d:  # o suporte deles só aparece na partida (o draft não mostra a rota deles)
                    linhas.append(f"Contra {cm.art(adv['nome'])} {adv['nome']}: {d}")
            p = self.perfis.get(minha["chave"])
            if p:
                linhas.append("Dica: " + p["dica"])
            tb, fb = self.dicas_build(minha, ini)
            nuc = (self.r.get("nucleo") or {}).get(self.perfis.get(minha["chave"], {}).get("nome", ""), [])
            if nuc:
                ctx_t = "muitos_tanques" if ini["tanque"] >= 2 else "poucos_tanques"
                partes = []
                for n, etapa in enumerate(nuc, 1):
                    alt = etapa.get("alternativo")
                    txt = f"{n}º {self.nome_item(etapa['padrao'])}"
                    if alt and ctx_t in etapa.get("alt_quando", []):
                        txt = f"{n}º {self.nome_item(alt)} (eles têm {'muito' if ctx_t == 'muitos_tanques' else 'pouco'} tanque)"
                    elif alt:
                        quando = ", ".join({"na_frente": "se estiver na frente", "atras": "se estiver atrás",
                                            "poucos_tanques": "se tiverem pouco tanque",
                                            "muitos_tanques": "se tiverem muito tanque"}[q] for q in etapa["alt_quando"])
                        txt += f" (ou {self.nome_item(alt)} {quando})"
                    partes.append(txt)
                linhas.append("Núcleo: " + " → ".join(partes) + ". Item de situação depois.")
            if linhas:
                out["secoes"].append((f"Sua lane de {self.nome(minha['chave'])}", linhas))
            if tb:
                out["secoes"].append(("Ajuste de build", tb))
            falas_b += [f.rstrip(".") for f in fb[:2]]
            if falas_b:
                frase = ", ".join(falas_b)
                out["falas"].append(("build", frase[0].upper() + frase[1:]))
        return out

    # ------------------------------------------------------------------ ARAM
    def pontos_aram(self, i, outros):
        """Quanto o campeão 'i' vale nesse time de ARAM: força no ARAM (meta_aram) + o que falta no time."""
        nota = self.meta_aram.get(i["chave"], 3)
        pts, motivos = (nota - 3) * 1.0, [f"tier {NOTA_TXT[nota]} no ARAM"]
        c = self.contar(outros)
        if c["tanque"] == 0 and "tanque" in i["grupos"]:
            pts += 1
            motivos.append("o time não tem tanque")
        if c["engage"] == 0 and "engage" in i["grupos"]:
            pts += 0.7
            motivos.append("falta quem inicie")
        if c["AD"] >= 3 and i["dano"] == "AP":
            pts += 0.7
            motivos.append("o time está muito AD")
        elif c["AP"] >= 3 and i["dano"] == "AD":
            pts += 0.7
            motivos.append("o time está muito AP")
        if "poke" in i["grupos"]:
            pts += 0.3
            motivos.append("poke rende no ARAM")
        return pts, nota, motivos

    def analisar_aram(self, sessao):
        """Seleção do ARAM: não tem pick nem ban, nem rota. Mostra o seu campeão, o banco
        (vale trocar?), o que falta no time e as dicas gerais. O time deles fica escondido até a partida."""
        e = self.ler_sessao(sessao)
        out = {"secoes": [], "falas": [], "conds": {}, "sugerido": None, "campeao": None,
               "fase": "ARAM — seleção"}
        ali_inf = [self.info(c) for c in e["aliados"]]
        minha = self.info(e["eu"]["id"]) if e["eu"] and e["eu"].get("id") else None
        banco = [b.get("championId") if isinstance(b, dict) else b
                 for b in (sessao.get("benchChampions") or sessao.get("benchChampionIds") or [])]
        banco = [self.info(c) for c in banco if c]
        if minha:
            out["campeao"] = minha["chave"]
            pts_eu, nota_eu, mot_eu = self.pontos_aram(minha, ali_inf)
            linhas = [f"{minha['nome']}: " + "; ".join(mot_eu) + "."]
            p = self.perfis.get(minha["chave"])
            if p:
                linhas.append("Dica: " + p["dica"])
            ranking = sorted(((self.pontos_aram(b, ali_inf), b) for b in banco), key=lambda x: -x[0][0])
            if ranking:
                (pts_b, nota_b, mot_b), melhor = ranking[0]
                if pts_b >= pts_eu + 1:
                    linhas.append(f"Vale trocar pel{'a' if cm.art(melhor['nome']) == 'a' else 'o'} "
                                  f"{melhor['nome']} do banco: " + "; ".join(mot_b) + ". Seja rápido, é de quem clicar primeiro.")
                    out["falas"].append(("aram_troca", f"Vale trocar pel{'a' if cm.art(melhor['nome']) == 'a' else 'o'} "
                                         f"{melhor['nome']} do banco, {mot_b[0]}", melhor["chave"]))
                else:
                    linhas.append("Nada no banco é claramente melhor: fique com o seu.")
            # troca com aliado: o time continua o mesmo, então só conta o quanto o campeão rende NA SUA MÃO
            # (força no ARAM + estar no seu pool). Nunca lê nomes de jogador: fala pelo campeão.
            def na_mao(i):
                n = self.meta_aram.get(i["chave"], 3)
                return (n - 3) + (1 if i["chave"] in self.pool_conforto else 0) + (0.5 if i["chave"] in self.perfis else 0), n
            meu_v, _ = na_mao(minha)
            trocas = sorted(((na_mao(a), a) for a in ali_inf), key=lambda x: -x[0][0])
            if trocas and trocas[0][0][0] >= meu_v + 1.5:
                (v_a, n_a), a = trocas[0]
                motivo = f"tier {NOTA_TXT[n_a]} no ARAM" + (", é do seu pool" if a["chave"] in self.pool_conforto else "")
                linhas.append(f"Troca com aliado: {cm.art(a['nome'])} {a['nome']} do seu time rende mais na sua mão "
                              f"({motivo}). Peça a troca no chat; ela só aparece se você tiver esse campeão.")
                out["falas"].append(("aram_aliado", f"Peça a troca {cm.art(a['nome'], 'do')} {a['nome']} no chat, {motivo}",
                                     a["chave"]))
            out["secoes"].append((f"Seu campeão no ARAM — tier {NOTA_TXT[nota_eu]}", linhas))
            if ranking:
                out["secoes"].append(("Banco", [f"{b['nome']} — tier {NOTA_TXT[n]}" + (f" ({'; '.join(m[1:])})" if m[1:] else "")
                                                for (pts, n, m), b in ranking]))
        time_todo = ali_inf + ([minha] if minha else [])
        c = self.contar(time_todo)
        comp = []
        if len(time_todo) >= 4:
            if c["tanque"] == 0:
                comp.append("Ninguém de frontline: lute pra trás e com cuidado no começo.")
            if c["AD"] >= 4:
                comp.append("Time quase todo AD: eles vão fazer armadura.")
            elif c["AP"] >= 4:
                comp.append("Time quase todo AP: eles vão fazer resistência mágica.")
            if c["poke"] >= 2:
                comp.append(f"Time de poke ({', '.join(c['nomes']['poke'])}): desgaste antes de lutar.")
            if c["engage"] >= 2:
                comp.append(f"Bastante iniciação ({', '.join(c['nomes']['engage'])}): siga o engage.")
        if comp:
            out["secoes"].append(("Seu time", comp))
        dicas = (self.r.get("aram") or {}).get("dicas") or []
        if dicas:
            out["secoes"].append(("Dicas de ARAM", dicas))
        return out

    def analisar_outra_rota(self, e, pos, ali, ini, ali_inf, ini_inf, txt_bans, fala_bans, out):
        """Você caiu fora da bot: avisa e troca as sugestões de ADC pelo que o time precisa."""
        rota = ROTAS.get(pos, pos)
        out["fase"] = f"Você caiu de {rota.upper()}" + (f" — {out['fase']}" if out["fase"].startswith("SUA VEZ") else "")
        out["falas"].append(("rota", f"Atenção, você caiu de {rota}", pos))
        linhas = []
        if not self.cfg.get("todas_as_rotas", True):
            linhas.append("Você não está de ADC nessa partida: as sugestões de pick de atirador ficam desligadas.")
        if pos == "utility":
            adc = next((i for i in ali_inf if i["chave"] in self.perfis), None)
            if adc:
                linhas.append(f"Seu ADC é {adc['nome']}: suportes que combinam: {self.perfis[adc['chave']]['suportes']}.")
        n = len(ali_inf)
        if ali["AP"] >= 3:
            linhas.append("Seu time já tem muito AP: pegue um campeão de dano físico.")
        elif ali["AD"] >= 3:
            linhas.append("Seu time tá muito AD: pegue um campeão de dano mágico.")
        if n >= 2 and ali["tanque"] == 0 and pos in ("top", "jungle", "utility"):
            linhas.append("Ninguém de frontline ainda: um tanque ajuda muito.")
        if n >= 2 and ali["engage"] == 0:
            linhas.append("Falta iniciação no time: um campeão de engage encaixa.")
        if ini["mergulho"] >= 2:
            linhas.append("Eles têm muito assassino: proteja o seu ADC.")
        out["secoes"].append((f"Você caiu de {rota}", linhas))
        if txt_bans:
            out["secoes"].append(("Leitura dos bans deles", txt_bans))
            out["falas"].append(("lbans", fala_bans[0]))
        if ini_inf:
            comp = []
            if ini["tanque"] >= 2:
                comp.append(f"Muito tanque ({', '.join(ini['nomes']['tanque'])}).")
            if ini["poke"] >= 2:
                comp.append(f"Comp de poke ({', '.join(ini['nomes']['poke'])}).")
            if ini["AP"] >= 3:
                comp.append("Time deles é bem AP.")
            elif ini["AD"] >= 4:
                comp.append("Time deles é quase todo AD.")
            if comp:
                out["secoes"].append(("Composição deles", comp))
        meu_id = e["eu"]["id"] if e["eu"] else 0
        if self.cfg.get("todas_as_rotas", True) and not e["travado"]:
            self.sugerir_outra_rota(e, pos, ali, ini, ali_inf, ini_inf, out)
        if meu_id and self.cfg.get("todas_as_rotas", True) and self.cfg.get("runas_auto", "clique") != "desligado":
            ops = opcoes_runas_client(self.fonte, meu_id, pos)
            if ops:
                linhas_r = [f"[{n}] {o['nome']} + {FEITICOS.get(o['feiticos'][0], o['feiticos'][0])}/"
                            f"{FEITICOS.get(o['feiticos'][1], o['feiticos'][1])} — {o['porque'][0].upper() + o['porque'][1:]}"
                            for n, o in enumerate(ops, 1)]
                nome_m = self.info(meu_id)["nome"]
                todos = all(m.get("championId") for m in (e.get("_sessao") or {}).get("myTeam", []) +
                            (e.get("_sessao") or {}).get("theirTeam", [])) and bool((e.get("_sessao") or {}).get("theirTeam"))
                out["secoes"].append((("⏰ Hora da runa! " if todos else "") + f"Runas pra {nome_m} — clique pra exportar",
                                      linhas_r))
                out["runas_opcoes"], out["runas_champ"] = ops, nome_m
        if meu_id:
            minha = self.info(meu_id)
            out["campeao"] = minha["chave"]
            if e["travado"] or e["fase"] == "FINALIZATION":
                tb, fb = self.dicas_build(minha, ini)
                if tb:
                    out["secoes"].append(("Ajuste de build", tb))
                if fb:
                    out["falas"].append(("build", ", ".join(f.rstrip(".") for f in fb[:2])))
        return out

    def sugerir_outra_rota(self, e, pos, ali, ini, ali_inf, ini_inf, out):
        """Fora da bot: 1-2 opções pela SUA mão naquela rota (histórico) e pelo que o time precisa."""
        rota = ROTAS.get(pos, pos)
        nomes_cfg = (self.cfg.get("pool_por_rota") or {}).get(pos) or POOL_ROTA_PADRAO.get(pos, [])
        # o que você já jogou nessa rota (histórico do coach)
        hist = {}
        try:
            with open(os.path.join(PASTA, "historico_partidas.json"), encoding="utf-8") as f:
                for h in json.load(f)[-150:]:
                    if h.get("rota") == rota and h.get("campeao"):
                        v, d = hist.get(h["campeao"], (0, 0))
                        hist[h["campeao"]] = (v + 1, d) if h.get("vitoria") else (v, d + 1)
        except Exception:
            pass
        por_nome = {norm(c.get("name", "")): cid for cid, c in self.fonte.campeoes().items()}
        cand = list(dict.fromkeys([k for k, (v, d) in sorted(hist.items(), key=lambda x: -sum(x[1])) if v + d >= 2]
                                  + [norm(n) for n in nomes_cfg]))
        indisp = {i["chave"] for i in ali_inf + ini_inf} | \
            {self.info(b)["chave"] for b in e["bans_inim"] + e["bans_aliados"]}
        adc = next((i for i in ali_inf if i["chave"] in self.perfis), None)
        res = []
        for chave in cand:
            cid = por_nome.get(chave)
            if not cid or chave in indisp:
                continue
            i = self.info(cid)
            pts, mot = 0.0, []
            v, d = hist.get(chave, (0, 0))
            if v + d:
                pts += max(-3.0, min(3.0, ((v + 5) / (v + d + 10) - 0.5) * 15)) + min(1.5, (v + d) / 20)
                if v + d >= 4 and v / (v + d) >= 0.55:
                    mot.append(f"você tem {round(100 * v / (v + d))}% de vitória de {i['nome']} nessa rota")
            if ali["AP"] >= 3 and i["dano"] == "AD":
                pts += 2
                mot.append("seu time precisa de dano físico")
            elif ali["AD"] >= 3 and i["dano"] in ("AP", "MISTO"):
                pts += 2
                mot.append("seu time precisa de dano mágico")
            if len(ali_inf) >= 2 and ali["tanque"] == 0 and "tanque" in i["grupos"] and pos != "middle":
                pts += 2
                mot.append("o time não tem frontline")
            if len(ali_inf) >= 2 and ali["engage"] == 0 and "engage" in i["grupos"]:
                pts += 1.5
                mot.append("falta iniciação")
            if pos == "utility" and adc and chave in {norm(x) for x in self.perfis[adc["chave"]].get("suportes", "").split(",")}:
                pts += 2.5
                mot.append(f"combina com {cm.art(adc['nome'], 'o')} {adc['nome']}")
            if ini["mergulho"] >= 2 and "encantador" in i["grupos"] and pos == "utility":
                pts += 1.5
                mot.append("protege contra os assassinos deles")
            res.append((pts, chave, mot or ["simples e forte pra essa rota"]))
        res.sort(key=lambda r: -r[0])
        if not res:
            return
        melhor, vice = res[0], (res[1] if len(res) > 1 else None)
        unica = not vice or melhor[0] - vice[0] >= 3
        opcoes = [melhor] if unica else [melhor, vice]
        linhas = [f"{self._nome_base(r[1])} — {' e '.join(r[2][:2])[0].upper() + ' e '.join(r[2][:2])[1:]}."
                  for r in opcoes]
        out["secoes"].append((("Sua escolha" if unica else "Suas opções") + f" de {rota} — clique pra escolher", linhas))
        out["sugerido"] = melhor[1]
        if self.escolha_tela in {r[1] for r in res}:   # clicou numa opção na tela: o hover automático usa ela
            out["sugerido"] = self.escolha_tela
        out["opcoes"] = [r[1] for r in opcoes]
        if e["fase"] in ("BAN_PICK", "PLANNING") and (ali_inf or ini_inf or e["minha_acao"] == "pick"):
            n1 = self._nome_base(melhor[1])
            frase = (fala_estilo(self.cfg, "pick_forte", n=n1) if unica else
                     fala_estilo(self.cfg, "duas", n1=n1, n2=self._nome_base(vice[1]))) + ": " + melhor[2][0]
            out["falas"].append(("pick", frase, "-".join(out["opcoes"])))

    def nome_item(self, iid):
        try:
            return (self.fonte.itens_detalhados().get(iid) or {}).get("nome") or str(iid)
        except Exception:
            return str(iid)

    def match_nome(self, chave):
        return self.perfis[chave]["nome"] if chave in self.perfis else chave


# ---------------------------------------------------------------- voz (Windows, sem instalar nada)
VOZ_FORMATO_CACHE = 2          # muda quando o jeito de gerar o áudio muda (invalida o cache antigo)
VOZ_CACHE_MAX_MB = 200          # passou disso, apaga os áudios mais antigos até 150 MB
VOZ_CACHE_MAX_DIAS = 60         # áudio sem uso há mais tempo que isso é apagado
VOZ_FAIXA_VEL = (8, 12)         # temperos seguros da voz animada (%)
VOZ_FAIXA_TOM = (10, 20)        # (Hz)
# estilo Evelynn: a MESMA voz autorizada (nunca outra), mais grave e mais lenta, com falas de predadora
VOZ_EVELYNN_VEL = (-12, 0)      # (%)
VOZ_EVELYNN_TOM = (-8, 0)       # (Hz) mexer muito no tom deixa a voz mecânica: no máximo um pouco mais grave

# frases da voz por estilo ("voz_estilo" no config.json: "evelynn" ou "animada")
FALAS_ESTILO = {
    "animada": {"pick": "Bora de {n}", "pick_forte": "Confia, esse jogo é de {n}", "ok": "Pode travar {a} {n}",
                "troca": "Opa, troca {a} {n}!", "vai_de": "Vai de {n}", "pronta": "Assistente pronta, bora jogar",
                "comeco": "Partida começando. Tô de olho, boa sorte!",
                "ban_para": "Já que você vai de {n}, o melhor ban é {ban}",
                "duas": "Duas boas: {n1} ou {n2}. Eu iria de {n1}",
                "runas_ok": "Runas prontas: {txt}",
                "aceitei": "Partida encontrada, aceitei pra você",
                "travei_ban": "Bani {n} pra você",
                "travei_pick": "Travei {n}",
                "hora_runa": "Todo mundo escolheu! Hora de escolher a runa. Eu iria de {n}",
                "runa_app": "A runa do {app} não encaixa tão bem: {o}",
                "runas_erro": "Não consegui exportar as runas. Olha a janela",
                "ban_cego": "Sugestão de ban: {ban}",
                "certo": "Isso! {N} é a melhor aqui",
                "duvida": "Tem certeza? {A} {n} dá, mas {alt} é melhor nesse jogo",
                "ruim": "Esse jogo não é bom pra {n}. Melhor ir de {alt}"},
    "evelynn": {"pick": "Hmm... hoje eu quero {n}", "pick_forte": "Esse jogo tem cheiro de presa fácil. Vai de {n}",
                "ok": "Pode travar {a} {n}, querido", "troca": "Ah, não... larga {a} {n}.", "vai_de": "Vem de {n}",
                "pronta": "Voltei. Vamos caçar?", "comeco": "Começou. Eles nem sabem o que vem aí.",
                "ban_para": "Bana {o_ban} {ban}, querido. Pegue {sua} {n} e me mostre do que você é capaz",
                "duas": "Hmm... {n1} ou {n2}? Eu iria de {n1}",
                "runas_ok": "Prontinho, querido. Runas de {txt}",
                "aceitei": "Achei sua partida, querido. Já aceitei",
                "travei_ban": "Bani {n} pra você",
                "travei_pick": "Travei {n}. Agora é com você",
                "hora_runa": "Todo mundo escolheu, querido. Hora da runa. Eu iria de {n}",
                "runa_app": "Hmm, a runa do {app} não encaixa tão bem: {o}",
                "runas_erro": "Hmm, não consegui exportar as runas. Olha a janela",
                "ban_cego": "Bana {o_ban} {ban}, querido",
                "certo": "Hmm, boa escolha, querido. {N} é a melhor aqui",
                "duvida": "Hmm... tem certeza? {A} {n} dá, mas {alt} é melhor nesse jogo",
                "ruim": "Hmm... esse jogo não é bom pra {n}. Era melhor ir de {alt}"},
}


# voz dinâmica: o MESMO timbre muda o jeito conforme o momento (velocidade %, tom Hz).
# coach = draft (direta); provocante = você embalado; calma = morrendo muito ou atrás (acolhedora, devagar)
HUMORES = {
    "evelynn": {"coach": (-5, -2), "provocante": (-7, -4), "calma": (-12, 0)},
    "animada": {"coach": (10, 15), "provocante": (12, 18), "calma": (0, 5)},
}
FALAS_HUMOR = {
    "evelynn": {"calma": ["Calma, respira fundo. Vamos com calma pra ver o que fazer.",
                          "Ei, tá tudo bem. Farma seguro perto da torre, o jogo ainda é longo.",
                          "Respira, querido. Uma luta de cada vez, joga com o time agora."],
                "provocante": ["Isso, querido. Eles já estão com medo de você.",
                               "Tá embalado. Agora não solta mais a presa.",
                               "Hmm, gostei. Continua assim que o jogo é seu."]},
    "animada": {"calma": ["Calma, respira fundo. Vamos com calma pra ver o que fazer.",
                          "Tá tudo bem. Farma seguro perto da torre, o jogo ainda é longo."],
                "provocante": ["Tá voando! Eles já estão com medo de você.",
                               "Embalou! Agora mantém a pressão."]},
}


def fala_estilo(cfg, tipo, **kw):
    est = FALAS_ESTILO.get(str((cfg or {}).get("voz_estilo", "animada")).lower(), FALAS_ESTILO["animada"])
    if "a" in kw and "n" in kw:   # "{A} {n}" / "{N}": começo de frase
        kw.setdefault("A", kw["a"][:1].upper() + kw["a"][1:])
        kw.setdefault("N", f"{kw['A']} {kw['n']}")
    return est[tipo].format(**kw)
# vozes que o usuário bloqueou: guardadas só como hash do nome da pessoa da voz, pra o nome não aparecer
# no código, na janela nem no log. Vale pra qualquer provedor (edge, Azure, Windows).
VOZES_PROIBIDAS = {"ba83a3b33a8d1118ab39c321e80675fafed230d561983c526a3324225810bc16"}


def voz_proibida(nome):
    """A voz é uma das bloqueadas? Olha cada palavra do nome sem os sufixos comuns
    ('pt-BR-XxxNeural', 'Microsoft Xxx Online (Natural)')."""
    s = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().lower()
    for lixo in ("multilingual", "neural", "online", "natural", "desktop", "microsoft"):
        s = s.replace(lixo, " ")
    import hashlib
    return any(hashlib.sha256(p.encode()).hexdigest() in VOZES_PROIBIDAS for p in re.split(r"[^a-z]+", s) if p)


def _tempero(valor, unidade, faixa, padrao):
    """'+10%' / '+15Hz' dentro da faixa segura. Devolve (texto no formato do provedor, ajuste ou None)."""
    m = re.match(r"^\s*([+-]?)\s*(\d+(?:[.,]\d+)?)\s*(%|hz)?\s*$", str(valor if valor is not None else padrao), re.I)
    n = float(m.group(2).replace(",", ".")) * (-1 if m.group(1) == "-" else 1) if m else float(padrao.strip("+%Hz"))
    final = int(round(min(max(n, faixa[0]), faixa[1])))
    txt = f"{'+' if final >= 0 else ''}{final}{unidade}"
    return txt, (None if txt == str(valor) else f"{valor!r} virou {txt}")


class _ProvedorEdge:
    """Voz neural da Microsoft pelo edge-tts (de graça, precisa de internet)."""
    nome = "edge"
    aviso_log = None

    def __init__(self, local):
        import edge_tts  # noqa: F401  (ImportError = não instalado)

    def vozes(self, timeout=10):
        import asyncio
        import edge_tts
        lista = asyncio.run(asyncio.wait_for(edge_tts.list_voices(), timeout))
        return {v.get("ShortName") for v in lista}

    def sintetizar(self, texto, voz, vel, tom, destino, timeout):
        import asyncio
        import edge_tts
        try:
            com = edge_tts.Communicate(texto, voz, rate=vel, pitch=tom, connect_timeout=5,
                                       receive_timeout=max(3, int(timeout)))
        except TypeError:   # edge-tts antigo, sem tom: fala sem o tom (a mesma voz), e o log avisa
            self.aviso_log = "edge-tts antigo não aceita tom; falando sem tom (rode: pip install --upgrade edge-tts)"
            com = edge_tts.Communicate(texto, voz, rate=vel)
        asyncio.run(asyncio.wait_for(com.save(destino), timeout))


class _ProvedorAzure:
    """Azure Speech (a mesma família de vozes, com chave própria; o nível gratuito dá 500 mil caracteres/mês).
    Chave e região: variáveis AZURE_SPEECH_KEY / AZURE_SPEECH_REGION ou config_voz_local.json
    (fica só no PC, fora do Git). A chave nunca vai pro log."""
    nome = "azure"

    def __init__(self, local):
        self.chave = os.environ.get("AZURE_SPEECH_KEY") or (local or {}).get("azure_chave") or ""
        self.regiao = os.environ.get("AZURE_SPEECH_REGION") or (local or {}).get("azure_regiao") or ""
        if not self.chave or not self.regiao:
            raise RuntimeError("Azure sem chave ou região (config_voz_local.json ou variáveis de ambiente)")

    def _pedir(self, caminho, dados=None, cab=None, timeout=10):
        req = urllib.request.Request(f"https://{self.regiao}.tts.speech.microsoft.com{caminho}", data=dados,
                                     headers=dict({"Ocp-Apim-Subscription-Key": self.chave,
                                                   "User-Agent": "assistente-draft"}, **(cab or {})))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:   # a mensagem nunca leva a chave
            motivo = {401: "chave inválida", 403: "chave sem permissão", 429: "cota ou limite de uso atingido"}
            raise RuntimeError(f"Azure respondeu {e.code} ({motivo.get(e.code, 'erro do serviço')})") from None
        except Exception as e:
            raise RuntimeError(f"Azure fora do ar ou sem rede ({type(e).__name__})") from None

    def vozes(self, timeout=10):
        lista = json.loads(self._pedir("/cognitiveservices/voices/list", timeout=timeout).decode("utf-8"))
        return {v.get("ShortName") for v in lista}

    def sintetizar(self, texto, voz, vel, tom, destino, timeout):
        from xml.sax.saxutils import escape
        lingua = "-".join(voz.split("-")[:2]) or "pt-BR"
        ssml = (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{lingua}'>"
                f"<voice name='{voz}'><prosody rate='{vel}' pitch='{tom}'>{escape(texto)}</prosody></voice></speak>")
        audio = self._pedir("/cognitiveservices/v1", ssml.encode("utf-8"),
                            {"Content-Type": "application/ssml+xml",
                             "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3"}, timeout)
        with open(destino, "wb") as f:
            f.write(audio)


class _ProvedorWindows:
    """Voz do próprio Windows (System.Speech), SÓ se autorizada pelo nome exato em voz_fallback_autorizado."""
    nome = "windows"
    LISTAR = ("Add-Type -AssemblyName System.Speech;"
              "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
              "ForEach-Object{$_.VoiceInfo.Name}")
    # para no primeiro erro e confere a voz antes de falar: sem isso, se SelectVoice falha o PowerShell
    # segue em frente e fala com a voz PADRÃO do Windows (que pode ser uma voz proibida)
    FALAR = ("$ErrorActionPreference='Stop';"
             "Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
             "$s.SelectVoice($env:VOZ_NOME);if($s.Voice.Name -ne $env:VOZ_NOME){exit 3};"
             "$s.Rate=[int]$env:VOZ_VEL;$s.Speak($env:VOZ_TEXTO)")

    def __init__(self, local):
        if os.name != "nt":
            raise RuntimeError("voz do Windows só existe no Windows")

    def vozes(self, timeout=10):
        r = subprocess.run(["powershell", "-NoProfile", "-Command", self.LISTAR], capture_output=True,
                           text=True, timeout=timeout, creationflags=0x08000000)
        return {l.strip() for l in r.stdout.splitlines() if l.strip()}


# ---------------------------------------------------------------- voz neural LOCAL (sem internet depois de baixar)
VOZ_LOCAL_PASTA = "voz_local"
# arquivo -> (link, tamanho mínimo em bytes pra considerar o download completo)
KOKORO_ARQS = {
    "kokoro-v1.0.onnx": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
                         "kokoro-v1.0.onnx", 300_000_000),
    "voices-v1.0.bin": ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
                        "voices-v1.0.bin", 25_000_000),
}
PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/"
# voz local estilo Evelynn (o Kokoro não tem controle de emoção): suave e confiante por velocidade, tom e pausa.
# humor -> (velocidade final, pausa entre frases s, pausa na vírgula s, tom em semitons)
# (pouco processamento soa mais humano: tom só um pouco mais grave, pausas curtas, entrada/saída suaves)
HUMORES_LOCAL = {"coach": (0.92, 0.35, 0.18, -1.0),
                 "provocante": (0.88, 0.40, 0.22, -1.5),
                 "calma": (0.84, 0.50, 0.25, -0.5)}
VOZ_LOCAL_VEL = (0.7, 1.1)     # "voz_local_velocidade" (multiplica a do humor)
VOZ_LOCAL_TOM = (-4.0, 0.0)    # "voz_local_tom" (semitons somados ao do humor; negativo = mais grave)


class _ProvedorLocal:
    """Base das vozes que rodam no próprio PC (Kokoro, Piper). Gera WAV frase por frase, com a pausa do humor,
    numa trava (o modelo roda um de cada vez: a fila e o pré-cache dividem ele)."""
    ext = ".wav"
    pacotes = []
    _trava = threading.Lock()

    @classmethod
    def faltando(cls, voz):
        """O que falta instalar/baixar: (pacotes pip, {arquivo: (link, mínimo)})."""
        return [], {}

    def __init__(self, local):
        raise NotImplementedError

    def trecho(self, texto, velocidade):
        raise NotImplementedError

    @staticmethod
    def _grave(amostras, semitons):
        """Abaixa o tom: estica o áudio (fica mais grave e mais lento; a velocidade já foi compensada)."""
        import numpy as np
        if not semitons:
            return amostras
        f = 2 ** (semitons / 12)
        n = int(len(amostras) / f)
        try:
            from scipy.signal import resample
            return resample(amostras, n).astype(np.float32)
        except Exception:
            return np.interp(np.arange(n) * f, np.arange(len(amostras)), amostras).astype(np.float32)

    def sintetizar(self, texto, voz, vel, tom, destino, timeout):
        """vel = 'x<velocidade final>'; tom = 'p<pausa frase>|v<pausa vírgula>|t<semitons>'."""
        import numpy as np
        import soundfile as sf
        velocidade = float(str(vel).lstrip("x"))
        par = {c[0]: float(c[1:]) for c in str(tom).split("|") if c[:1] in "pvt" and len(c) > 1}
        pausa, virgula, semitons = par.get("p", 0.3), par.get("v", 0.0), par.get("t", 0.0)
        f = 2 ** (semitons / 12)
        # frase por frase e, dentro dela, vírgula por vírgula (a vírgula fica no trecho: entonação de "continua")
        trechos = []
        for frase in [p for p in re.split(r"(?<=[.!?…])\s+", texto.strip()) if p.strip()] or [texto]:
            pedacos = [p for p in re.split(r"(?<=,)\s+", frase) if p.strip()] if virgula else [frase]
            for i, p in enumerate(pedacos):
                trechos.append((p, virgula if i < len(pedacos) - 1 else pausa))
        audio, sr = [], 24000
        with self._trava:
            for p, depois in trechos:
                amostras, sr = self.trecho(p, max(0.5, min(2.0, velocidade / f)))
                a = self._grave(np.asarray(amostras, dtype=np.float32), semitons)
                n = min(len(a) // 4, int(sr * 0.012))   # entrada e saída suaves: sem "corte" entre os pedaços
                if n:
                    rampa = np.linspace(0, 1, n, dtype=np.float32)
                    a[:n] *= rampa
                    a[-n:] *= rampa[::-1]
                audio += [a, np.zeros(int(sr * depois), dtype=np.float32)]
        sf.write(destino, np.concatenate(audio[:-1] or audio), sr, format="WAV")


class _ProvedorKokoro(_ProvedorLocal):
    """Kokoro-82M (Apache 2.0), roda na CPU, português do Brasil (pf_dora = feminina)."""
    nome = "kokoro"
    pacotes = ["kokoro-onnx", "soundfile"]

    @classmethod
    def faltando(cls, voz):
        pac = []
        for mod, pip in (("kokoro_onnx", "kokoro-onnx"), ("soundfile", "soundfile")):
            try:
                __import__(mod)
            except ImportError:
                pac.append(pip)
        pasta = os.path.join(PASTA, VOZ_LOCAL_PASTA)
        arqs = {a: v for a, v in KOKORO_ARQS.items()
                if not os.path.exists(os.path.join(pasta, a)) or os.path.getsize(os.path.join(pasta, a)) < v[1]}
        return pac, arqs

    def __init__(self, local):
        pac, arqs = self.faltando(None)
        if pac or arqs:
            raise RuntimeError("voz local ainda não instalada (falta " + ", ".join(pac + list(arqs)) + ")")
        from kokoro_onnx import Kokoro
        pasta = os.path.join(PASTA, VOZ_LOCAL_PASTA)
        self.k = Kokoro(os.path.join(pasta, "kokoro-v1.0.onnx"), os.path.join(pasta, "voices-v1.0.bin"))
        self.voz = None
        self.estilo_voz = None

    # mistura opcional com outra voz do Kokoro pra deixar mais calorosa ("voz_local_mistura": {"af_heart": 0.25});
    # a pronúncia continua em português (a mistura só muda o timbre)
    mistura = {}

    @property
    def assinatura(self):
        return "|".join(f"{k}:{v:.2f}" for k, v in sorted(self.mistura.items()))

    def _estilo(self, voz):
        if not self.mistura:
            return voz
        if self.estilo_voz is None:
            total = min(0.5, sum(self.mistura.values()))
            est = self.k.get_voice_style(voz) * (1 - total)
            for outra, peso in self.mistura.items():
                est = est + self.k.get_voice_style(outra) * (peso * total / sum(self.mistura.values()))
            self.estilo_voz = est
        return self.estilo_voz

    def vozes(self, timeout=10):
        return set(self.k.get_voices())

    def trecho(self, texto, velocidade):
        return self.k.create(texto, voice=self._estilo(self.voz), speed=velocidade, lang="pt-br")

    def sintetizar(self, texto, voz, vel, tom, destino, timeout):
        self.voz = voz
        super().sintetizar(texto, voz, vel, tom, destino, timeout)


class _ProvedorPiper(_ProvedorLocal):
    """Piper (mais leve que o Kokoro; vozes pt-BR masculinas: pt_BR-faber-medium, pt_BR-cadu-medium,
    pt_BR-jeff-medium). Só se você escolher ("voz_provedor": "piper"), nunca sozinho."""
    nome = "piper"
    pacotes = ["piper-tts", "soundfile"]

    @classmethod
    def faltando(cls, voz):
        pac = []
        for mods, pip in ((("piper_tts", "piper"), "piper-tts"), (("soundfile",), "soundfile")):
            for mod in mods:
                try:
                    __import__(mod)
                    break
                except ImportError:
                    continue
            else:
                pac.append(pip)
        pasta = os.path.join(PASTA, VOZ_LOCAL_PASTA)
        voz = voz or "pt_BR-faber-medium"
        partes = voz.split("-")   # pt_BR-faber-medium -> pt_BR/faber/medium
        base = PIPER_BASE + f"{partes[1]}/{partes[2]}/{voz}" if len(partes) == 3 else ""
        arqs = {}
        for a, minimo in ((voz + ".onnx", 5_000_000), (voz + ".onnx.json", 500)):
            c = os.path.join(pasta, a)
            if base and (not os.path.exists(c) or os.path.getsize(c) < minimo):
                arqs[a] = (base + a[len(voz):], minimo)
        return pac, arqs

    def __init__(self, local):
        self.voice, self.nome_voz = None, None

    def _carregar(self, voz):
        if self.nome_voz == voz:
            return
        pac, arqs = self.faltando(voz)
        if pac or arqs:
            raise RuntimeError("voz Piper ainda não instalada (falta " + ", ".join(pac + list(arqs)) + ")")
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        self.voice = PiperVoice.load(os.path.join(PASTA, VOZ_LOCAL_PASTA, voz + ".onnx"))
        self.nome_voz = voz

    def vozes(self, timeout=10):
        pasta = os.path.join(PASTA, VOZ_LOCAL_PASTA)
        return {a[:-5] for a in (os.listdir(pasta) if os.path.isdir(pasta) else []) if a.endswith(".onnx")}

    def trecho(self, texto, velocidade):
        import io
        import wave
        import numpy as np
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            try:                       # piper-tts 1.3+
                try:
                    from piper_tts import SynthesisConfig
                except ImportError:
                    from piper import SynthesisConfig
                self.voice.synthesize_wav(texto, w, syn_config=SynthesisConfig(length_scale=1 / velocidade))
            except ImportError:        # piper-tts antigo
                self.voice.synthesize(texto, w, length_scale=1 / velocidade)
        buf.seek(0)
        with wave.open(buf, "rb") as w:
            sr, dados = w.getframerate(), w.readframes(w.getnframes())
        return np.frombuffer(dados, dtype=np.int16).astype(np.float32) / 32768.0, sr

    def sintetizar(self, texto, voz, vel, tom, destino, timeout):
        self._carregar(voz)
        super().sintetizar(texto, voz, vel, tom, destino, timeout)


def preparar_voz_local(prov, voz, progresso=None):
    """Instala o pacote (pip) e baixa os arquivos da voz local, com progresso. True se ficou tudo pronto."""
    pac, arqs = prov.faltando(voz)
    if pac:
        if getattr(sys, "frozen", False):
            raise RuntimeError("no .exe não dá pra instalar pacote: rode pelo iniciar.bat")
        py = sys.executable
        if os.path.basename(py).lower() == "pythonw.exe":
            py = os.path.join(os.path.dirname(py), "python.exe")
        progresso and progresso("instalando " + ", ".join(pac))
        r = subprocess.run([py, "-m", "pip", "install", "--user", "--quiet", "--upgrade"] + pac,
                           capture_output=True, text=True, timeout=900,
                           creationflags=0x08000000 if os.name == "nt" else 0)
        if r.returncode != 0:
            raise RuntimeError("pip falhou: " + (r.stderr or r.stdout)[-200:])
        import importlib
        importlib.invalidate_caches()
    pasta = os.path.join(PASTA, VOZ_LOCAL_PASTA)
    os.makedirs(pasta, exist_ok=True)
    for nome, (link, minimo) in arqs.items():
        destino = os.path.join(pasta, nome)
        with urllib.request.urlopen(link, timeout=30) as r, open(destino + ".part", "wb") as f:
            total, feito, ultimo = int(r.headers.get("Content-Length") or 0), 0, 0
            while True:
                bloco = r.read(1 << 20)
                if not bloco:
                    break
                f.write(bloco)
                feito += len(bloco)
                if progresso and total and time.time() - ultimo > 1:
                    ultimo = time.time()
                    progresso(f"baixando {nome}: {100 * feito // total}%")
        if os.path.getsize(destino + ".part") < minimo:
            os.remove(destino + ".part")
            raise RuntimeError(f"download incompleto de {nome}")
        os.replace(destino + ".part", destino)
    return True


class Voz:
    """Fala com UMA voz autorizada, sem trocar sozinha.
    - Provedor ('voz_provedor'): edge (edge-tts, padrão) ou azure (chave só no PC). A voz é conferida pelo nome
      EXATO na lista do provedor antes de gerar áudio; se não estiver lá, não fala e avisa (janela + voz_log.txt).
    - Fallback só se 'voz_fallback_autorizado' no config.json disser qual ({"provedor", "voz"}); sem ele, fica
      sem voz. As vozes bloqueadas (VOZES_PROIBIDAS) são recusadas em qualquer caminho.
    - Temperos da voz animada: velocidade +8 a +12% e tom +10 a +20 Hz ('voz_animada': false volta à voz antiga).
    - Cache de MP3 (cache_voz/): frase repetida toca sem internet. Fila com prioridade: alerta urgente fura a fila
      e interrompe uma dica que esteja tocando; frase vencida (ou cuja síntese passou da validade) é descartada."""

    def __init__(self, ativa=True, cfg=None):
        cfg = cfg or {}
        self.ativa = ativa and os.name == "nt"
        self.vel = str(cfg.get("velocidade_voz", 1))           # velocidade da voz do Windows (-10 a 10)
        self.log = os.path.join(PASTA, "voz_log.txt")
        self.cache = os.path.join(PASTA, "cache_voz")
        self.usar_cache = cfg.get("voz_cache", True)
        self.aviso = None                                      # texto curto pra janela quando a voz não pode falar
        self.status = "conferindo a voz…"
        self.fila = queue.PriorityQueue()
        self._seq = 0
        self._trava = threading.Lock()
        self._interromper = False
        self.tocando_prio = None
        self.local = self._ler_local()
        animada = cfg.get("voz_animada", True)
        if str(cfg.get("voz_estilo", "")).lower() == "evelynn":
            self.vel_neural, aj_v = _tempero(cfg.get("voz_evelynn_velocidade", "-5%"), "%", VOZ_EVELYNN_VEL, "-5%")
            self.tom, aj_t = _tempero(cfg.get("voz_evelynn_tom", "-2Hz"), "Hz", VOZ_EVELYNN_TOM, "-2Hz")
            for aj in (aj_v, aj_t):
                if aj:
                    self._registrar(f"tempero Evelynn ajustado pra faixa segura: {aj}")
        elif animada:
            self.vel_neural, aj_v = _tempero(cfg.get("voz_neural_velocidade", "+10%"), "%", VOZ_FAIXA_VEL, "+10%")
            self.tom, aj_t = _tempero(cfg.get("voz_neural_tom", "+15Hz"), "Hz", VOZ_FAIXA_TOM, "+15Hz")
            for aj in (aj_v, aj_t):
                if aj:
                    self._registrar(f"tempero ajustado pra faixa segura: {aj}")
        else:  # a voz de antes (sem tom, um pouco mais rápida que o normal)
            self.vel_neural, self.tom = str(cfg.get("voz_neural_velocidade", "+5%")), "+0Hz"
        # a voz escolhida e, se houver, o reserva que VOCÊ autorizou
        self.opcoes = [(str(cfg.get("voz_provedor", "edge")).lower(),
                        cfg.get("voz_neural", "pt-BR-ThalitaMultilingualNeural"))]
        fb = cfg.get("voz_fallback_autorizado")
        if isinstance(fb, dict) and fb.get("provedor") and fb.get("voz"):
            self.opcoes.append((str(fb["provedor"]).lower(), fb["voz"]))
        # voz dinâmica: cada frase sai no humor do momento ("voz_dinamica": false = sempre o mesmo jeito)
        self.estilo = "evelynn" if str(cfg.get("voz_estilo", "")).lower() == "evelynn" else "animada"
        self.dinamica = cfg.get("voz_dinamica", True) and (animada or self.estilo == "evelynn")
        self.humor = "coach"
        # ajuste fino da voz local (Kokoro/Piper), dentro de faixas seguras
        try:
            self.local_vel = min(max(float(cfg.get("voz_local_velocidade", 1.0)), VOZ_LOCAL_VEL[0]), VOZ_LOCAL_VEL[1])
            self.local_tom = min(max(float(cfg.get("voz_local_tom", 0.0)), VOZ_LOCAL_TOM[0]), VOZ_LOCAL_TOM[1])
        except (TypeError, ValueError):
            self.local_vel, self.local_tom = 1.0, 0.0
        mist = cfg.get("voz_local_mistura") or {}
        _ProvedorKokoro.mistura = {k: float(v) for k, v in mist.items()
                                   if isinstance(v, (int, float)) and 0 < v <= 0.5 and not voz_proibida(k)} \
            if isinstance(mist, dict) else {}
        self.provedor = None
        self.neural = ""            # nome da voz em uso (vazio = sem voz)
        self.so_cache = False       # sem rede pra conferir/gerar: só toca o que já está salvo dessa voz
        self.validado_em = 0
        self._validada = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---------------------------------------------------------------- escolha e trava da voz
    def _ler_local(self):
        try:
            with open(os.path.join(PASTA, "config_voz_local.json"), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    PROVEDORES = {"edge": _ProvedorEdge, "azure": _ProvedorAzure, "windows": _ProvedorWindows,
                  "kokoro": _ProvedorKokoro, "piper": _ProvedorPiper}

    def validar(self):
        """Confere, na lista do provedor, que a voz configurada existe com o nome EXATO. Uma vez por sessão
        (e de novo depois de um erro). Nunca troca por voz parecida: só pelo reserva autorizado."""
        motivos, sem_rede = [], None
        self.validado_em = time.time()
        for prov_nome, voz in self.opcoes:
            if voz_proibida(voz):
                motivos.append(f"{prov_nome}: voz configurada é uma voz proibida, recusada")
                continue
            try:
                prov = self.PROVEDORES[prov_nome](self.local)
            except KeyError:
                motivos.append(f"provedor desconhecido: {prov_nome}")
                continue
            except Exception as e:
                motivos.append(f"{prov_nome}: indisponível ({e})")
                if prov_nome in ("kokoro", "piper") and "não instalada" in str(e):
                    self._preparar_local(prov_nome, voz)   # baixa/instala em segundo plano e valida de novo
                continue
            try:
                lista = prov.vozes()
            except Exception as e:
                motivos.append(f"{prov_nome}: não consegui listar as vozes ({type(e).__name__}: {str(e)[:120]})")
                sem_rede = sem_rede or (prov, voz)
                continue
            if voz not in lista:
                # A lista publicada do edge não traz algumas vozes que o serviço aceita (a Thalita Multilingual
                # é uma). Teste com o NOME EXATO: o serviço recusa nome que não existe, então áudio de volta
                # confirma essa voz. Não deu: só a mesma Thalita sem 'Multilingual', se estiver na lista.
                if prov_nome not in ("windows", "kokoro", "piper") and self._sondar(prov, voz):
                    self._registrar(f"{prov_nome}: {voz} não está na lista publicada, mas respondeu pelo nome exato")
                else:
                    irma = voz.replace("MultilingualNeural", "Neural")
                    lingua = "-".join(voz.split("-")[:2])
                    vistas = sorted(v for v in lista if v and v.startswith(lingua) and not voz_proibida(v))
                    motivos.append(f"{prov_nome}: a voz pedida ({voz}) não está na lista nem respondeu; "
                                   f"vozes {lingua} na lista (sem as proibidas): {', '.join(vistas) or 'nenhuma'}")
                    if irma != voz and irma in lista and not voz_proibida(irma):
                        self._registrar(f"usando {irma}, a mesma voz sem 'Multilingual' (a pedida não respondeu)")
                        voz = irma
                    else:
                        continue
            self.provedor, self.neural, self.so_cache = prov, voz, False
            self.aviso = None if (prov_nome, voz) == self.opcoes[0] else \
                f"Voz principal indisponível; usando o reserva autorizado ({prov_nome})."
            self.status = f"{voz} ({prov_nome}, {self.vel_neural}, {self.tom})"
            if prov_nome in ("kokoro", "piper"):
                self.status = f"{voz} ({prov_nome}, voz local, sem internet)"
            self._registrar(f"voz ok: provedor={prov_nome} voz={voz} "
                            + ("(voz local: velocidade e pausa pelo humor)" if prov_nome in ("kokoro", "piper")
                               else f"vel={self.vel_neural} tom={self.tom}")
                            + (f" | antes: {'; '.join(motivos)}" if motivos else ""))
            self._validada.set()
            if prov_nome in ("kokoro", "piper") and self.usar_cache and not getattr(self, "_precache_ok", False):
                self._precache_ok = True
                threading.Thread(target=self._precache, daemon=True).start()
            return True
        if sem_rede:   # a voz não sumiu, a rede é que falhou: frases já salvas dessa mesma voz continuam
            self.provedor, self.neural = sem_rede
            self.so_cache = True
            self.status = f"{self.neural}: sem rede, só frases já salvas"
            self.aviso = "Voz sem internet: só as frases já salvas tocam. Tento de novo em 2 minutos."
            self._registrar("sem rede pra conferir a voz; modo só cache: " + "; ".join(motivos))
            self._validada.set()
            return False
        self.provedor, self.neural, self.so_cache = None, "", False
        if getattr(self, "_preparando", False):   # a voz local está sendo instalada: o aviso de progresso fica
            self._registrar("voz local ainda não pronta: " + "; ".join(motivos))
            self._validada.set()
            return False
        self.status = "sem voz (a voz autorizada não está disponível, veja voz_log.txt)"
        self.aviso = "Voz desligada: a voz autorizada não está disponível agora. Veja voz_log.txt."
        self._registrar("voz recusada, nenhuma voz autorizada disponível: " + "; ".join(motivos))
        self._validada.set()
        return False

    def _preparar_local(self, prov_nome, voz):
        """Instala o pacote e baixa a voz local em segundo plano (uma vez). Enquanto isso: silêncio + texto na janela."""
        if getattr(self, "_preparando", False):
            return
        self._preparando = True

        def prog(msg):
            self.status = f"preparando a voz local: {msg}"
            self.aviso = f"Preparando a voz local ({msg}). Até lá, as dicas aparecem só aqui na janela."

        def rodar():
            try:
                preparar_voz_local(self.PROVEDORES[prov_nome], voz, prog)
                self._registrar(f"voz local pronta ({prov_nome}, {voz})")
                self.aviso = None
                self.validar()
            except Exception as e:
                self._registrar(f"não consegui preparar a voz local ({type(e).__name__}: {str(e)[:200]})")
                self.aviso = ("Não consegui instalar a voz local (veja voz_log.txt). Sem voz por enquanto: "
                              "as dicas aparecem só aqui na janela.")
            finally:
                self._preparando = False
        threading.Thread(target=rodar, daemon=True).start()

    def _medir(self, arq, levou):
        """Voz local lenta demais pro PC? Avisa (não troca sozinha: o Piper é voz masculina, a escolha é sua)."""
        if not self.provedor or self.provedor.nome != "kokoro":
            return
        try:
            import soundfile as sf
            dur = sf.info(arq).duration
        except Exception:
            return
        lentas = getattr(self, "_lentas", 0) + (1 if dur and levou > 2.5 * dur else 0)
        self._lentas = lentas
        if lentas >= 3 and not getattr(self, "_avisou_lenta", False):
            self._avisou_lenta = True
            self._registrar(f"Kokoro lento neste PC ({levou:.1f}s pra {dur:.1f}s de áudio)")
            self.aviso = ("A voz Kokoro está lenta neste PC. Se atrasar muito, troque no config.json pra "
                          "\"voz_provedor\": \"piper\" (mais leve, voz masculina).")

    # frases fixas (sempre iguais): geradas uma vez em segundo plano pra tocar na hora
    def _precache(self):
        time.sleep(5)
        frases = [(f, "coach") for f in FALAS_ESTILO.get(self.estilo, {}).values() if "{" not in f]
        for humor, lst in FALAS_HUMOR.get(self.estilo, {}).items():
            frases += [(f, humor) for f in lst]
        frases += [(f, "coach") for f in ("Vida baixa, recua!", "Nível 6! Ultimate liberada, procura a troca.",
                                          "Nível 11, sua ultimate ficou mais forte.", "Nível 16, ultimate no máximo.")]
        feitas = 0
        for texto, humor in frases:
            if not self.provedor or self.provedor.nome not in ("kokoro", "piper"):
                return
            try:
                txt = self.pronuncia(texto)
                vel, tom = self.prosodia(humor)
                arq = self._arquivo(txt, vel, tom)
                if self._mp3_ok(arq):
                    continue
                os.makedirs(self.cache, exist_ok=True)
                self.provedor.sintetizar(txt, self.neural, vel, tom, arq + ".tmp", 30)
                os.replace(arq + ".tmp", arq)
                feitas += 1
            except Exception as e:
                self._registrar(f"pré-cache falhou ({type(e).__name__}: {str(e)[:100]})")
                return
            time.sleep(0.3)
        if feitas:
            self._registrar(f"pré-cache: {feitas} frases fixas salvas")

    def _sondar(self, prov, voz):
        """Gera uma frase curtinha com o nome exato da voz. True = o serviço tem essa voz."""
        arq = os.path.join(self.cache, f"sonda_{os.getpid()}.mp3")
        try:
            os.makedirs(self.cache, exist_ok=True)
            prov.sintetizar("Oi.", voz, self.vel_neural, self.tom, arq, timeout=12)
            return self._mp3_ok(arq)
        except Exception as e:
            self._registrar(f"teste da voz {voz} pelo nome exato falhou ({type(e).__name__}: {str(e)[:100]})")
            return False
        finally:
            try:
                os.remove(arq)
            except OSError:
                pass

    # trocas que valem pra qualquer voz (siglas que ela soletraria esquisito)
    TROCAS = [(r"\bKDA\b", "K D A"), (r"(\d+)x\b", r"\1 vezes"), (r"\bCC\b", "controle"), (r"\bR\b", "ultimate"),
              # letras de habilidade: "o seu E", "gastar E" (a voz lia como a conjunção "e"); W = dáblio
              (r"(?<=[a-zà-ú,] )E\b(?![''-])", "É"), (r"\bW\b", "dáblio")]
    # só pras vozes que NÃO são multilíngues (elas leem inglês com sotaque de português)
    TROCAS_PT = [(r"\bADCs?\b", "atirador"), (r"\bCS\b", "farm"), (r"\bAP\b", "dano mágico"),
                 (r"\bAD\b", "dano físico")]
    # nomes do jeito que a gente fala no Brasil (o regras.json -> "pronuncia" pode completar ou corrigir)
    NOMES = {"Draven": "Dréiven", "Lucian": "Lúcian", "Caitlyn": "Kêitlin", "Jinx": "Djinx", "Kai'Sa": "Kaísa",
             "Kog'Maw": "Kóg Máu", "Ezreal": "Ézreal", "Jhin": "Djin", "Vayne": "Vêin", "Ashe": "Éch",
             "Aphelios": "Afélios", "Sivir": "Sivír", "Senna": "Séna", "Twitch": "Tuítch",
             "Xayah": "Zaiá", "Zeri": "Zéri", "Ziggs": "Zigs", "Nilah": "Naila", "Miss Fortune": "Miss Fórtiun",
             "Smolder": "Ismôlder",
             "Varus": "Várus", "Thresh": "Tréch", "Leona": "Leôna", "Nautilus": "Náutilus", "Blitzcrank": "Blítscrank",
             "Malphite": "Malfáite", "Sejuani": "Sejuâni", "Lux": "Lâks", "Braum": "Bráum", "Xerath": "Zérath",
             "Ornn": "Órn", "Aatrox": "Êitrox", "Pyke": "Páik", "Yuumi": "Iúmi", "Yasuo": "Iasuô", "Yone": "Iônê",
             "Kha'Zix": "Kazíks", "Rengar": "Rêngar", "Lord Dominik": "Lórd Dóminik", "Thornmail": "Tórnmeil"}
    extra = {}
    # ajustes pra voz local (o Kokoro/Piper leem com o espeak do português): conferidos pelos fonemas
    NOMES_LOCAL = {"flash": "fléch", "Miss Fortune": "Mis Fórtchun", "Kog'Maw": "Kóg Mau",
                   "Jhin": "Jin", "Caitlyn": "Keitlin", "Draven": "Dreiven"}

    extra_multi = {}
    # termos em inglês que a voz multilíngue lê errado no meio do português (ela leu "engage" como "angage").
    # Escritos do jeito que a gente fala. Dá pra corrigir no regras.json -> "pronuncia_multilingue".
    TERMOS_MULTI = {"engage": "enguêidji", "backline": "béklain", "frontline": "frântlain",
                    "teamfight": "tímfait", "hipercarry": "ráiper quéri", "hypercarry": "ráiper quéri",
                    "peel": "píl", "scaling": "squêilin", "burst": "bârst", "roam": "rôum", "gank": "guênk",
                    "kite": "cáit", "trinket": "trínket", "flash": "fléxi", "split": "split",
                    "Smolder": "Ismôlder"}
    # termos em inglês escritos como se fala, pras vozes NÃO multilíngues (a Thalita sem 'Multilingual')
    TERMOS_PT = {"lane": "lêin", "wave": "uêiv", "poke": "pôuk", "all-in": "ól ín", "tank": "tênk", "ult": "últ",
                 "farm": "fárm", "split push": "split púch", "carry": "quéri", "snowball": "isnôubol"}
    # frases de teste (testar_pronuncia.bat): cada termo dentro de uma frase como as que a assistente fala
    TESTE = ["Baniram engage, dá pra jogar agressivo", "A backline deles deve ser frágil",
             "Ninguém de frontline ainda", "Seu time tem engage pra você seguir", "Cuidado com o all-in deles",
             "Lucian ganha sua lane, jogue seguro no começo", "Empurra a wave e pressiona a torre",
             "Suporte de poke, fique atrás dos minions", "Lembrete de build, compre penetração cedo",
             "Seu suporte encantador protege hipercarry", "Bane o Draven", "Vai de Kai'Sa, combina muito com Nautilus",
             "Jogo perfeito pra Michelle", "Kog'Maw e Miss Fortune", "Já dá pra comprar Lembranças do Lorde Dominik",
             "Eles têm muito burst, guarde o flash", "Cuidado com gank, o jungle deles sumiu"]
    # o clima novo: uma animada, uma de item, uma de alerta
    # as 4 frases de aprovação da voz (draft, escolha, calma, provocante), cada uma no seu tom
    TESTE_HUMOR = [("Bana o Jhin, querido. Pegue sua Caitlyn e me mostre do que você é capaz.", "coach"),
                   ("Hmm... tem certeza? O Twitch dá, mas a Vayne é melhor nesse jogo: na sua mão rende contra o Jhin.",
                    "coach"),
                   ("Calma, respira fundo. Vamos com calma pra ver o que fazer.", "calma"),
                   ("Isso, querido. Eles já estão com medo de você.", "provocante")]
    TESTE_ANIMADA = [("Hmm... hoje eu quero Vayne: na sua mão rende contra o Jhin", 2),
                     ("Bora! Seleção começou e eu tô no gás, vamo subir esse elo!", 3),
                     ("Já pode fechar o Gume, partiu dano!", 2),
                     ("Vida baixa, recua!", 1)]

    def pronuncia(self, texto):
        """Ajusta o texto pra voz. A multilíngue já fala inglês direito: só troca siglas.
        As outras recebem os nomes escritos do jeito que se fala (Draven -> Dréiven)."""
        multi = "Multilingual" in (self.neural or self.opcoes[0][1])
        nomes = dict(self.TERMOS_MULTI, **self.extra_multi) if multi else \
            dict(self.TERMOS_MULTI, **self.TERMOS_PT, **self.NOMES, **self.extra)
        if self.provedor is not None and self.provedor.nome in ("kokoro", "piper"):
            nomes.update(self.NOMES_LOCAL)
        for nome in sorted(nomes, key=len, reverse=True):
            texto = re.sub(r"(?<![\w'])" + re.escape(nome) + r"(?![\w'])", nomes[nome], texto,
                           flags=re.IGNORECASE if nome.islower() else 0)
        for a, b in self.TROCAS + ([] if multi else self.TROCAS_PT):
            texto = re.sub(a, b, texto)
        return texto

    def _registrar(self, msg):
        try:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
        except Exception:
            pass

    def prosodia(self, humor):
        """(velocidade, tom) da frase: o humor muda o jeito, o tempero do config vale pro 'coach'.
        Na voz local (sem tom): ('x<velocidade>', 'p<pausa entre frases>')."""
        if self.provedor is not None and self.provedor.nome in ("kokoro", "piper"):
            v, p, vg, t = HUMORES_LOCAL.get(humor if self.dinamica else "coach", HUMORES_LOCAL["coach"])
            v, t = v * self.local_vel, t + self.local_tom
            return f"x{v:.2f}", f"p{p:.2f}|v{vg:.2f}|t{t:.1f}"
        if not self.dinamica or humor not in ("provocante", "calma"):
            return self.vel_neural, self.tom
        v, t = HUMORES[self.estilo][humor]
        return f"{'+' if v >= 0 else ''}{v}%", f"{'+' if t >= 0 else ''}{t}Hz"

    def falar(self, texto, prioridade=2, validade=None, humor=None):
        if not texto:
            return
        if not self.ativa:
            print("[voz]", texto)
            return
        with self._trava:
            self._seq += 1
            seq = self._seq
        prazo = validade if validade is not None else (25 if prioridade <= 1 else 12)
        self.fila.put((prioridade, seq, time.time() + prazo, texto, humor or self.humor))
        if prioridade <= 1 and (self.tocando_prio or 0) > 1:
            self._interromper = True   # alerta urgente corta a dica/frase normal que está saindo

    def ler(self, titulo, secoes, so=None):
        """Lê um relatório em voz alta, seção por seção, item por item (na ordem).
        so: só as seções cujo título contém um desses textos (ex.: o veredito)."""
        partes = [titulo] if titulo else []
        for t, linhas in secoes:
            if so and not any(x in t for x in so):
                continue
            partes.append(t.strip(" .") + ".")
            partes += list(linhas)
        for parte in partes:
            self.falar(cm.para_fala(parte), 3, validade=1800)

    def parar(self):
        """Esvazia a fila e corta a frase que está saindo."""
        try:
            while True:
                self.fila.get_nowait()
        except queue.Empty:
            pass
        if self.tocando_prio:
            self._interromper = True

    # ---------------------------------------------------------------- laço, cache e reprodução
    def _loop(self):
        self.validar()
        self._limpar_cache()
        while True:
            prio, _, prazo, texto, humor = self.fila.get()
            if not self.ativa:
                continue
            if time.time() > prazo:
                self._registrar(f"descartada (venceu na fila, prioridade {prio}): {texto[:60]}")
                continue
            if not self.provedor:
                self._registrar(f"não falada (sem voz autorizada): {texto[:60]}")
                # fica em silêncio, mas o texto aparece na janela (nunca troca de voz sozinha)
                base = (self.aviso or "Sem voz agora.").split(" Ela diria:")[0]
                self.aviso = f"{base} Ela diria: “{texto[:120]}”"
                continue
            try:
                self._falar_agora(prio, prazo, self.pronuncia(texto), humor)
            except Exception as e:  # nada aqui pode derrubar a fila
                self._registrar(f"erro ao falar ({type(e).__name__}: {str(e)[:120]})")

    def _arquivo(self, texto, vel=None, tom=None):
        import hashlib
        chave = (f"v{VOZ_FORMATO_CACHE}|{self.provedor.nome}|{self.neural}{getattr(self.provedor, 'assinatura', '')}"
                 f"|{vel or self.vel_neural}|{tom or self.tom}|{texto}")
        return os.path.join(self.cache, hashlib.sha256(chave.encode("utf-8")).hexdigest()[:40]
                            + getattr(self.provedor, "ext", ".mp3"))

    @staticmethod
    def _mp3_ok(arq):
        try:
            if os.path.getsize(arq) < 512:
                return False
            with open(arq, "rb") as f:
                ini = f.read(12)
            return ini[:3] == b"ID3" or (ini[0] == 0xFF and ini[1] & 0xE0 == 0xE0) \
                or (ini[:4] == b"RIFF" and ini[8:12] == b"WAVE")
        except Exception:
            return False

    def _falar_agora(self, prio, prazo, texto, humor=None):
        vel, tom = self.prosodia(humor)
        if voz_proibida(self.neural):   # última trava: nenhum caminho (reserva, cache, irmã) fala com ela
            self._registrar(f"recusada na hora de falar (voz proibida): {texto[:60]}")
            self.provedor, self.neural = None, ""
            return
        if self.provedor.nome == "windows":
            return self._tocar_windows(prio, texto)
        os.makedirs(self.cache, exist_ok=True)
        arq = self._arquivo(texto, vel, tom) if self.usar_cache else \
            os.path.join(self.cache, f"tmp_{os.getpid()}_{threading.get_ident()}{getattr(self.provedor, 'ext', '.mp3')}")
        hit = self.usar_cache and self._mp3_ok(arq)
        if not hit and self.so_cache and time.time() - self.validado_em > 120:
            self.validar()          # de 2 em 2 minutos tenta voltar ao normal
            if not self.provedor:
                return
            if self.provedor.nome == "windows":   # reserva autorizado
                return self._tocar_windows(prio, texto)
            if self.usar_cache:
                arq = self._arquivo(texto, vel, tom)
                hit = self._mp3_ok(arq)
        if not hit and self.so_cache:
            self._registrar(f"não falada (sem rede e fora do cache): {texto[:60]}")
            return
        if not hit:
            for tentativa in (1, 2):   # arquivo vazio ou corrompido: regenera uma vez
                falta = prazo - time.time()
                if falta <= 0.5:
                    self._registrar(f"descartada (a síntese passaria da validade): {texto[:60]}")
                    return
                t0 = time.time()
                try:
                    self.provedor.sintetizar(texto, self.neural, vel, tom, arq + ".tmp",
                                             timeout=min(falta, 15))
                    os.replace(arq + ".tmp", arq)
                except Exception as e:
                    self._registrar(f"síntese falhou ({self.provedor.nome}, {self.neural}): "
                                    f"{type(e).__name__}: {str(e)[:120]}")
                    for x in (arq + ".tmp", arq):
                        try:
                            os.remove(x)
                        except OSError:
                            pass
                    if tentativa == 2:
                        self.validar()   # revalida: a voz pode ter sumido da lista ou a rede caiu
                        return
                    continue
                if getattr(self.provedor, "aviso_log", None):
                    self._registrar(self.provedor.aviso_log)
                    self.provedor.aviso_log = None
                if self._mp3_ok(arq):
                    self._medir(arq, time.time() - t0)
                    break
                self._registrar("áudio gerado veio vazio ou corrompido" + (", gerando de novo" if tentativa == 1 else
                                                                          ", frase descartada"))
            else:
                return
            if time.time() > prazo:
                self._registrar(f"descartada (síntese demorou {time.time() - t0:.1f}s, passou da validade): "
                                f"{texto[:60]}")
                return
        else:
            try:
                os.utime(arq)   # marca como usado (a limpeza apaga os mais antigos primeiro)
            except OSError:
                pass
        self._registrar(f"falou [{self.provedor.nome} {self.neural} cache {'hit' if hit else 'miss'}]: {texto[:80]}")
        self._tocar(arq, prio)
        if not self.usar_cache:
            try:
                os.remove(arq)
            except OSError:
                pass

    def _tocar(self, arq, prio):
        """Toca o MP3 sem travar a fila: confere a cada 50 ms se chegou alerta urgente pra cortar."""
        import ctypes
        mci = ctypes.windll.winmm.mciSendStringW
        buf = ctypes.create_unicode_buffer(32)
        mci("close voz", None, 0, None)
        tipo = "waveaudio" if arq.lower().endswith(".wav") else "mpegvideo"
        if mci(f'open "{arq}" type {tipo} alias voz', None, 0, None) != 0:
            raise OSError("não consegui abrir o áudio")
        self._interromper, self.tocando_prio = False, prio
        try:
            mci("play voz", None, 0, None)
            while True:
                time.sleep(0.05)
                mci("status voz mode", buf, 32, None)
                if buf.value != "playing" or self._interromper:
                    break
        finally:
            mci("close voz", None, 0, None)
            self.tocando_prio = None
            if self._interromper:
                self._registrar("frase cortada por alerta urgente")
            self._interromper = False

    def _tocar_windows(self, prio, texto):
        env = dict(os.environ, VOZ_TEXTO=texto, VOZ_VEL=self.vel, VOZ_NOME=self.neural)
        self._registrar(f"falou [windows {self.neural}]: {texto[:80]}")
        self._interromper, self.tocando_prio = False, prio
        try:
            p = subprocess.Popen(["powershell", "-NoProfile", "-Command", _ProvedorWindows.FALAR], env=env,
                                 creationflags=0x08000000)
            while p.poll() is None:
                time.sleep(0.05)
                if self._interromper:
                    p.kill()
                    break
        finally:
            self.tocando_prio = None
            self._interromper = False

    def _limpar_cache(self):
        """Apaga áudios sem uso há mais de VOZ_CACHE_MAX_DIAS e, se passar de VOZ_CACHE_MAX_MB, os mais
        antigos até 150 MB. Roda ao abrir, antes de qualquer frase (nada está tocando)."""
        try:
            arqs = [os.path.join(self.cache, n) for n in os.listdir(self.cache)]
        except OSError:
            return
        agora, info = time.time(), []
        for a in arqs:
            try:
                st = os.stat(a)
            except OSError:
                continue
            if agora - st.st_mtime > VOZ_CACHE_MAX_DIAS * 86400 or a.endswith(".tmp") or "tmp_" in os.path.basename(a):
                try:
                    os.remove(a)
                except OSError:
                    pass
            else:
                info.append((st.st_mtime, st.st_size, a))
        total = sum(s for _, s, _ in info)
        if total > VOZ_CACHE_MAX_MB * 2 ** 20:
            for _, s, a in sorted(info):
                if total <= 150 * 2 ** 20:
                    break
                try:
                    os.remove(a)
                    total -= s
                except OSError:
                    pass


# ---------------------------------------------------------------- simulador (pra testar sem o client)
class Simulador:
    CAMPEOES = {
        1: ("Caitlyn", ["marksman"], "kPhysical", 1), 2: ("Jinx", ["marksman"], "kPhysical", 1),
        3: ("Tristana", ["marksman"], "kPhysical", 1), 4: ("Ezreal", ["marksman"], "kPhysical", 1),
        5: ("Draven", ["marksman"], "kPhysical", 1), 6: ("Lulu", ["support", "mage"], "kMagic", 2),
        7: ("Leona", ["tank", "support"], "kMagic", 3), 8: ("Syndra", ["mage"], "kMagic", 2),
        9: ("Lillia", ["fighter", "mage"], "kMagic", 2), 10: ("Gragas", ["fighter", "mage"], "kMagic", 2),
        11: ("Zed", ["assassin"], "kPhysical", 1), 12: ("Ornn", ["tank"], "kMagic", 3),
        13: ("Sejuani", ["tank"], "kMagic", 3), 14: ("Soraka", ["support"], "kMagic", 1),
        15: ("Xerath", ["mage"], "kMagic", 1), 16: ("Kha'Zix", ["assassin"], "kPhysical", 1),
        17: ("Nautilus", ["tank", "support"], "kMagic", 3), 18: ("Kog'Maw", ["marksman"], "kMixed", 1),
        19: ("Aatrox", ["fighter"], "kPhysical", 2), 20: ("Varus", ["marksman"], "kPhysical", 2),
        21: ("Vayne", ["marksman"], "kPhysical", 1), 22: ("Ziggs", ["mage"], "kMagic", 1),
        23: ("Aphelios", ["marksman"], "kPhysical", 1), 24: ("Lucian", ["marksman"], "kPhysical", 1),
        25: ("Malphite", ["tank"], "kMixed", 3), 26: ("Ahri", ["mage", "assassin"], "kMagic", 2),
    }

    ouro_sim = 1500
    aram = False   # --simular --aram: seleção e partida de ARAM

    def e_aram(self):
        return Simulador.aram

    # runas na simulação: finge o client (não mexe em nada de verdade)
    def get(self, caminho):
        return {"/lol-perks/v1/pages": [], "/lol-perks/v1/inventory": {"ownedPageCount": 2}}.get(caminho)

    def enviar(self, metodo, caminho, dados=None):
        print("[simulação] exportaria:", metodo, caminho, json.dumps(dados, ensure_ascii=False) if dados else "")

    def __init__(self):
        self.t0 = time.time()

    def campeoes(self):
        return {i: {"id": i, "name": n, "roles": r} for i, (n, r, d, c) in self.CAMPEOES.items()}

    def detalhe(self, cid):
        n, r, d, c = self.CAMPEOES[cid]
        return {"roles": r, "tacticalInfo": {"damageType": d},
                "playstyleInfo": {"durability": 3 if "tank" in r else 1, "crowdControl": c}}

    # linha do tempo da simulação: 0–30 s seleção, 30–40 s partida, depois fim de jogo
    def _t(self):
        return time.time() - self.t0

    def fase(self):
        t = self._t()
        return "ChampSelect" if t < 30 else "InProgress" if t < 40 else "EndOfGame"

    def sessao(self):
        if self._t() >= 30:
            return None
        if Simulador.aram:   # ARAM: campeão aleatório e banco pra trocar (time deles escondido)
            n = int(self._t() // 5)
            return {"localPlayerCellId": 4, "benchEnabled": True,
                    "benchChampions": [{"championId": c} for c in ([25, 22] if n < 2 else [25, 22, 15])],
                    "myTeam": [{"cellId": i, "championId": c, "assignedPosition": ""}
                               for i, c in enumerate([8, 11, 26, 14, 4])],
                    "theirTeam": [], "actions": [], "timer": {"phase": "BAN_PICK"}}
        return Simulador.passo(int(self._t() // 5))

    def id_partida(self):
        return 999

    def puuid(self):
        return "eu"

    def fim_de_jogo(self):
        return None

    ITENS = {1001: ("Botas", [], 300), 3031: ("Gume do Infinito", ["CriticalStrike"], 3400, [1038]),
             3094: ("Canhão Fumegante", ["CriticalStrike"], 2800), 3046: ("Dançarina Fantasma", ["CriticalStrike"], 2800),
             3035: ("Último Sussurro", ["ArmorPenetration"], 1450),
             3036: ("Lembranças do Lorde Dominik", ["ArmorPenetration"], 3000, [3035, 1038]),
             1038: ("Espada Longa B.F.", [], 1300), 3123: ("Chamado do Carrasco", [], 800),
             3033: ("Lembrete Mortal", ["ArmorPenetration"], 3000, [3123, 3035]), 3075: ("Armadura de Espinhos", ["Armor"], 2450),
             3143: ("Presságio de Randuin", ["Armor", "Health"], 2700), 3068: ("Égide Solar", ["Armor", "Health"], 2700),
             6610: ("Céu Partido", ["Health"], 3100), 3072: ("Sedenta por Sangue", ["LifeSteal"], 3400),
             3032: ("Yun Tal Flechas Selvagens", ["CriticalStrike"], 3000, [1038]), 6672: ("Mata-Cráquens", ["AttackSpeed"], 3000),
             3153: ("Lâmina do Rei Destruído", ["LifeSteal"], 3200), 3124: ("Lâmina da Fúria de Guinsoo", ["AttackSpeed"], 3000)}

    def itens(self):
        return {i: v[0] for i, v in self.ITENS.items()}

    def itens_detalhados(self):
        return {i: {"nome": v[0], "categorias": v[1], "preco": v[2], "de": v[3] if len(v) > 3 else []}
                for i, v in self.ITENS.items()}

    def fila(self):
        return "ARAM (simulação)" if Simulador.aram else "Ranqueada Solo/Duo (simulação)"

    @staticmethod
    def ao_vivo_falso():
        def j(nome, time, pos, runa_id, runa, f1, f2, itens, k=0, d=0):
            return {"championName": nome, "rawChampionName": "game_character_displayname_" + nome.replace("'", ""),
                    "team": time, "position": "" if Simulador.aram else pos, "riotId": "eu#br1" if nome == "Jinx" else nome + "#x",
                    "runes": {"keystone": {"id": runa_id, "displayName": runa}},
                    "summonerSpells": {"summonerSpellOne": {"rawDisplayName": f"Generated_{f1}_DisplayName"},
                                       "summonerSpellTwo": {"rawDisplayName": f"Generated_{f2}_DisplayName"}},
                    "items": [{"itemID": i} for i in itens], "scores": {"kills": k, "deaths": d}}
        return {"activePlayer": {"riotId": "eu#br1", "currentGold": Simulador.ouro_sim},
                "gameData": {"gameTime": 60, "gameMode": "ARAM" if Simulador.aram else "CLASSIC",
                             "mapNumber": 12 if Simulador.aram else 11}, "allPlayers": [
            j("Jinx", "ORDER", "BOTTOM", 8008, "Ritmo Fatal", "SummonerFlash", "SummonerHeal", [3031, 3094]),
            j("Lulu", "ORDER", "UTILITY", 8214, "Invocar Aery", "SummonerFlash", "SummonerExhaust", []),
            j("Lucian", "CHAOS", "BOTTOM", 8005, "Pressione o Ataque", "SummonerFlash", "SummonerHeal", [3072]),
            j("Leona", "CHAOS", "UTILITY", 8439, "Pós-choque", "SummonerFlash", "SummonerDot", [3075, 3068]),
            j("Ornn", "CHAOS", "TOP", 8437, "Aperto dos Mortos-Vivos", "SummonerFlash", "SummonerTeleport", [3143]),
            j("Zed", "CHAOS", "MIDDLE", 8112, "Eletrocutar", "SummonerFlash", "SummonerDot", [], k=7, d=1),
            j("Aatrox", "CHAOS", "JUNGLE", 8010, "Conquistador", "SummonerFlash", "SummonerSmite", [6610])]}

    def partida(self, gid):
        return Simulador.partida_falsa()

    def lista_partidas(self, n=20):
        return [{"id": 999, "fila": 420, "criada": int(time.time() * 1000)}]

    def linha_do_tempo(self, gid):
        return Simulador.linha_falsa()

    @staticmethod
    def partida_falsa():
        times = [(1, 100, 8, "MIDDLE", "SOLO"), (2, 100, 9, "JUNGLE", "NONE"), (3, 100, 10, "TOP", "SOLO"),
                 (4, 100, 6, "BOTTOM", "DUO_SUPPORT"), (5, 100, 2, "BOTTOM", "DUO_CARRY"),
                 (6, 200, 11, "MIDDLE", "SOLO"), (7, 200, 12, "TOP", "SOLO"), (8, 200, 24, "BOTTOM", "DUO_CARRY"),
                 (9, 200, 7, "BOTTOM", "DUO_SUPPORT"), (10, 200, 19, "JUNGLE", "NONE")]
        stats = {5: dict(kills=7, deaths=6, assists=9, totalMinionsKilled=205, neutralMinionsKilled=10,
                         goldEarned=13200, totalDamageDealtToChampions=21000, visionScore=14,
                         visionWardsBoughtInGame=0, damageDealtToTurrets=5200,
                         item0=1001, item1=3031, item2=3094, item3=3046, item4=3036, item5=0, item6=3340)}
        parts = []
        for pid, team, cid, lane, role in times:
            st = stats.get(pid, dict(kills=4, deaths=5, assists=6, totalMinionsKilled=150,
                                     goldEarned=11000, totalDamageDealtToChampions=12000, visionScore=25))
            st["win"] = team == 100
            parts.append({"participantId": pid, "teamId": team, "championId": cid, "spell1Id": 4,
                          "spell2Id": 7, "stats": st, "timeline": {"lane": lane, "role": role}})
        idents = [{"participantId": i, "player": {"puuid": "eu" if i == 5 else f"x{i}"}} for i in range(1, 11)]
        return {"gameId": 999, "gameDuration": 1920, "queueId": 450 if Simulador.aram else 420, "participants": parts,
                "participantIdentities": idents}

    @staticmethod
    def linha_falsa():
        frames = []
        for m in range(33):
            pf = {str(i): {"participantId": i, "minionsKilled": int(m * 6.5), "jungleMinionsKilled": 0,
                           "totalGold": 500 + m * 380} for i in range(1, 11)}
            pf["5"] = {"participantId": 5, "minionsKilled": int(m * 6.2), "jungleMinionsKilled": 0,
                       "totalGold": 500 + m * 320}
            pf["8"] = {"participantId": 8, "minionsKilled": int(m * 7.8), "jungleMinionsKilled": 0,
                       "totalGold": 500 + m * 400}
            ev = []
            if m in (4, 8, 13):
                ev.append({"type": "CHAMPION_KILL", "victimId": 5, "killerId": 8, "timestamp": m * 60000 + 5000,
                           "assistingParticipantIds": [9] if m != 4 else []})
            frames.append({"timestamp": m * 60000, "participantFrames": pf, "events": ev})
        return {"frames": frames}

    @staticmethod
    def passo(n):
        def a(cell, tipo, cid, done, prog=False, aliado=True):
            return {"actorCellId": cell, "type": tipo, "championId": cid, "completed": done,
                    "isInProgress": prog, "isAllyAction": aliado}
        n = min(n, 5)
        bans_ini = [14, 25, 13] if n >= 1 else []
        acoes = [[a(4, "ban", 0 if n == 0 else 5, n >= 1, n == 0)] +
                 [a(9, "ban", c, True, aliado=False) for c in bans_ini]]
        my = [{"cellId": 0, "championId": 8 if n >= 2 else 0, "assignedPosition": "middle"},
              {"cellId": 1, "championId": 9 if n >= 2 else 0, "assignedPosition": "jungle"},
              {"cellId": 2, "championId": 10 if n >= 3 else 0, "assignedPosition": "top"},
              {"cellId": 3, "championId": 6 if n >= 3 else 0, "assignedPosition": "utility"},
              {"cellId": 4, "championId": 2 if n >= 5 else 0, "championPickIntent": 1 if n == 4 else 0,
               "assignedPosition": "bottom"}]
        their = [{"cellId": 5 + i, "championId": c} for i, c in enumerate(
            [x for x, k in ((11, 2), (12, 2), (24, 3), (7, 3), (19, 4)) if n >= k])]
        acoes.append([a(4, "pick", my[4]["championId"], n >= 5, n == 4)])
        return {"localPlayerCellId": 4, "myTeam": my, "theirTeam": their, "actions": acoes,
                "timer": {"phase": "FINALIZATION" if n >= 5 else "BAN_PICK"}}


# ---------------------------------------------------------------- janelinha flutuante
class Janela:
    def __init__(self, voz):
        import tkinter as tk
        self.tk = tk
        self.voz = voz
        self.root = tk.Tk()
        self.root.title("Assistente de Draft")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-alpha", 0.93)
        except Exception:
            pass
        self.root.geometry("390x470+40+120")
        self.root.configure(bg="#11151c")
        topo = tk.Frame(self.root, bg="#1c2430")
        topo.pack(fill="x")
        self.titulo = tk.Label(topo, text="🎯 Assistente de Draft", fg="#e8c96b", bg="#1c2430",
                               font=("Segoe UI", 10, "bold"))
        self.titulo.pack(side="left", padx=8, pady=4)
        tk.Button(topo, text="✕", command=self.root.destroy, bg="#1c2430", fg="#bbb", bd=0,
                  activebackground="#a33").pack(side="right", padx=4)
        self.btn_voz = tk.Button(topo, text="🔊" if voz.ativa else "🔇", command=self.alternar_voz,
                                 bg="#1c2430", fg="#bbb", bd=0)
        self.btn_voz.pack(side="right")
        self.btn_min = tk.Button(topo, text="—", command=self.minimizar, bg="#1c2430", fg="#bbb", bd=0)
        self.btn_min.pack(side="right")
        for w in (topo, self.titulo):
            w.bind("<ButtonPress-1>", self._inicio)
            w.bind("<B1-Motion>", self._arrastar)
        # abas: Agora (draft e partida ao vivo), Histórico (análise das últimas partidas), Partidas (resumos e logs)
        abas = tk.Frame(self.root, bg="#161c25")
        abas.pack(fill="x")
        self.botoes_aba = {}
        for nome in ("Agora", "Histórico", "Partidas", "Configurações"):
            b = tk.Button(abas, text=nome, command=lambda n=nome: self.trocar_aba(n), bd=0, padx=8, pady=2,
                          font=("Segoe UI", 9), bg="#161c25", fg="#8a96a6", activebackground="#222b38",
                          activeforeground="#e8c96b")
            b.pack(side="left")
            self.botoes_aba[nome] = b
        self.fase = tk.Label(self.root, text="Esperando o client do LoL…", fg="#7fd1ff", bg="#11151c",
                             font=("Segoe UI", 9, "bold"), anchor="w")
        self.fase.pack(fill="x", padx=8, pady=(6, 0))
        # barra de ações (só nas abas Histórico e Partidas)
        self.acoes = tk.Frame(self.root, bg="#11151c")
        self.btn_analisar = tk.Button(self.acoes, text="Analisar agora", command=self.pedir_analise, bd=0,
                                      padx=8, bg="#2a3546", fg="#e8c96b", activebackground="#34425a",
                                      font=("Segoe UI", 8, "bold"))
        self.btn_ler = tk.Button(self.acoes, text="🔊 Ler", command=self.ler_em_voz, bd=0, padx=8,
                                 bg="#2a3546", fg="#dfe6ee", activebackground="#34425a", font=("Segoe UI", 8))
        self.btn_parar = tk.Button(self.acoes, text="⏹", command=lambda: self.voz.parar(), bd=0, padx=6,
                                   bg="#2a3546", fg="#dfe6ee", activebackground="#34425a", font=("Segoe UI", 8))
        self.btn_pasta = tk.Button(self.acoes, text="Abrir pasta", command=self.abrir_pasta, bd=0, padx=8,
                                   bg="#2a3546", fg="#dfe6ee", activebackground="#34425a", font=("Segoe UI", 8))
        self.btn_detalhada = tk.Button(self.acoes, text="Análise detalhada", command=self.pedir_detalhada, bd=0,
                                       padx=8, bg="#2a3546", fg="#e8c96b", activebackground="#34425a",
                                       font=("Segoe UI", 8, "bold"))
        self.lista = tk.Listbox(self.root, height=7, bg="#161c25", fg="#dfe6ee", bd=0, highlightthickness=0,
                                selectbackground="#2a3546", selectforeground="#e8c96b", font=("Segoe UI", 9),
                                activestyle="none")
        self.lista.bind("<<ListboxSelect>>", self._abrir_item)
        self.arquivos_lista = []
        self.arquivo_aberto = None   # análise detalhada na tela: o botão abre ela grande no Bloco de Notas
        self.txt = tk.Text(self.root, bg="#11151c", fg="#dfe6ee", bd=0, wrap="word",
                           font=("Segoe UI", 9), padx=8, pady=6)
        self.txt.pack(fill="both", expand=True)
        self.txt.tag_configure("h", foreground="#e8c96b", font=("Segoe UI", 9, "bold"), spacing1=6)
        self.txt.config(state="disabled")
        self.minimizada = False
        self.aba = "Agora"
        self.agora = ("Esperando o client do LoL…", [])  # o que a aba Agora mostra (vem do trabalhador)
        self.pedido_historico = threading.Event()        # botão "Analisar agora" -> trabalhador
        self.pedido_det = queue.Queue()                   # botão "Análise detalhada" -> trabalhador (id da partida)
        self.nome_campeao = lambda chave: chave           # 'kogmaw' -> "Kog'Maw" (o main troca)
        self.cfg = {}                                     # o mesmo config do trabalhador (o main liga)
        self.clicado = None                               # opção de pick clicada na tela
        self.pedido_escolha = queue.Queue()               # clique numa opção -> trabalhador
        self.runa_clicada = None                          # página de runa clicada (exportada)
        self.pedido_runa = queue.Queue()                  # clique numa página de runa -> trabalhador
        self.trocar_aba("Agora")

    # --- abas
    def trocar_aba(self, nome):
        self.aba = nome
        for n, b in self.botoes_aba.items():
            b.config(fg="#e8c96b" if n == nome else "#8a96a6", bg="#222b38" if n == nome else "#161c25")
        self.acoes.pack_forget()
        self.lista.pack_forget()
        self.btn_analisar.pack_forget()
        self.btn_pasta.pack_forget()
        self.btn_detalhada.pack_forget()
        self.btn_ler.pack_forget()
        self.btn_parar.pack_forget()
        self.arquivo_aberto = None
        self.btn_pasta.config(text="Abrir pasta")
        if nome == "Agora":
            self._desenhar(*self.agora)
            return
        if nome == "Configurações":
            self._desenhar_config()
            return
        self.acoes.pack(fill="x", padx=8, pady=(4, 0), before=self.txt)
        if nome == "Histórico":
            self.btn_analisar.pack(side="left")
            self.btn_pasta.pack(side="left", padx=6)
            self.btn_ler.pack(side="left")
            self.btn_parar.pack(side="left", padx=(4, 0))
            arq = self._arquivos("relatorios", lambda f: f.endswith("_historico.txt"))
            if arq:
                self._desenhar("Análise do histórico — " + self._data_arquivo(arq[0]), self._ler_relatorio(arq[0]))
            else:
                self._desenhar("Análise do histórico", [("Ainda não tem análise", [
                    "Clique em \"Analisar agora\" (com o client do LoL aberto e fora de partida).",
                    "Ela também roda sozinha uma vez por dia, quando você abre o programa."])])
        else:
            self.btn_detalhada.pack(side="left")
            self.btn_pasta.pack(side="left", padx=6)
            self.btn_ler.pack(side="left")
            self.btn_parar.pack(side="left", padx=(4, 0))
            self.lista.pack(fill="x", padx=8, pady=(4, 0), before=self.txt)
            self._preencher_partidas()

    def _arquivos(self, pasta, filtro):
        caminho = os.path.join(PASTA, pasta)
        try:
            nomes = [f for f in os.listdir(caminho) if f.endswith(".txt") and filtro(f)]
        except OSError:
            return []
        return sorted((os.path.join(caminho, f) for f in nomes), key=os.path.getmtime, reverse=True)

    @staticmethod
    def _data_arquivo(caminho):
        return time.strftime("%d/%m %H:%M", time.localtime(os.path.getmtime(caminho)))

    @staticmethod
    def _ler_relatorio(caminho):
        """Relatório salvo (título de seção sem recuo, itens com '  - ') -> seções pra mostrar."""
        secoes, atual = [], None
        try:
            linhas = open(caminho, encoding="utf-8").read().splitlines()
        except OSError:
            return [("Erro", ["Não consegui abrir o arquivo."])]
        for l in linhas:
            if l.startswith("  - ") and atual is not None:
                atual[1].append(l[4:])
            elif l.strip():
                atual = (l.strip(), [])
                secoes.append(atual)
        return secoes

    def _preencher_partidas(self, manter=None):
        """Lista suas partidas (do histórico do coach, com o id pra análise detalhada) e os logs da voz."""
        itens = []
        try:
            with open(os.path.join(PASTA, "historico_partidas.json"), encoding="utf-8") as f:
                hist = json.load(f)
        except Exception:
            hist = []
        for h in hist:
            try:
                quando = time.mktime(time.strptime(h.get("data", ""), "%Y-%m-%d %H:%M"))
            except Exception:
                quando = 0
            det = os.path.exists(self._caminho_det(h.get("id")))
            rotulo = (f"{'⭐' if det else '🎮'} {time.strftime('%d/%m %H:%M', time.localtime(quando)) if quando else '?'}  "
                      f"{'Vitória' if h.get('vitoria') else 'Derrota'} de {self.nome_campeao(h.get('campeao', '?'))} "
                      f"{h.get('k', 0)}/{h.get('d', 0)}/{h.get('a', 0)}")
            itens.append((quando, rotulo, ("partida", h)))
        for arq in self._arquivos("logs", lambda f: f.startswith("partida_")):
            itens.append((os.path.getmtime(arq) - 30, f"🗒 {self._data_arquivo(arq)}  o que a voz falou", ("log", arq)))
        itens.sort(key=lambda x: -x[0])
        self.lista.delete(0, "end")
        self.arquivos_lista = [x for _, _, x in itens[:80]]
        for _, rotulo, _ in itens[:80]:
            self.lista.insert("end", rotulo)
        self.btn_detalhada.config(state="disabled")
        if manter is not None:
            for n, x in enumerate(self.arquivos_lista):
                if x[0] == "partida" and x[1].get("id") == manter:
                    self.lista.selection_set(n)
                    self.lista.see(n)
                    self.btn_detalhada.config(state="normal")
            return
        if self.arquivos_lista:
            self._desenhar("Partidas", [("Escolha uma partida", [
                "🎮 partida: clique e depois em \"Análise detalhada\" (⭐ = já tem análise detalhada).",
                "🗒 log do que a voz falou naquela partida.",
                "O client guarda só as ~20 partidas mais recentes: as mais antigas não dá pra analisar de novo."])])
        else:
            self._desenhar("Partidas", [("Nada ainda", ["Suas partidas aparecem aqui depois da primeira análise "
                                                         "(ela roda sozinha uma vez por dia) ou da primeira partida."])])

    @staticmethod
    def _caminho_det(gid):
        return os.path.join(PASTA, "relatorios", f"detalhada_{gid}.txt")

    def _abrir_item(self, _e=None):
        sel = self.lista.curselection()
        if not sel or sel[0] >= len(self.arquivos_lista):
            return
        tipo, x = self.arquivos_lista[sel[0]]
        if tipo == "log":
            self.btn_detalhada.config(state="disabled")
            self._marcar_aberto(x)
            try:
                linhas = [l for l in open(x, encoding="utf-8").read().splitlines() if " falou" in l]
            except OSError:
                linhas = []
            self._desenhar("Log da voz — " + self._data_arquivo(x),
                           [("O que ela falou", linhas or ["Nenhuma fala registrada nessa partida."])])
            return
        self.btn_detalhada.config(state="normal")
        det = self._caminho_det(x.get("id"))
        if os.path.exists(det):
            self._desenhar("Análise detalhada", self._ler_relatorio(det))
            self._marcar_aberto(det)
            return
        self._marcar_aberto(None)
        cs10 = f", {x['cs10']} CS aos 10 min" if x.get("cs10") is not None else ""
        self._desenhar("Partida de " + x.get("data", "?"), [("Resumo rápido", [
            f"{'Vitória' if x.get('vitoria') else 'Derrota'} de {self.nome_campeao(x.get('campeao', '?'))} — "
            f"{x.get('k', 0)}/{x.get('d', 0)}/{x.get('a', 0)} em {int(x.get('minutos') or 0)} min.",
            cm.numeros_br(f"{x.get('cs_min', 0):.1f} CS/min{cs10}; {x.get('dano_time', 0):.0%} do dano do time; "
                          f"{x.get('kp', 0):.0%} dos abates.")]),
            ("Quer cada detalhe?", ["Clique em \"Análise detalhada\": cada morte (onde, pra quem, com quanto ouro), "
                                    "cada luta, sua lane minuto a minuto, tempo de cada item, ouro parado, farm por fase, "
                                    "objetivos, e no fim o que PARAR, MANTER e MELHORAR. Precisa do client do LoL aberto."])])

    def pedir_detalhada(self):
        sel = self.lista.curselection()
        if not sel or self.arquivos_lista[sel[0]][0] != "partida":
            return
        h = self.arquivos_lista[sel[0]][1]
        self.pedido_det.put(h.get("id"))
        self._desenhar("Análise detalhada", [("Analisando…", [
            "Lendo a partida e a linha do tempo no client. Leva poucos segundos com o client aberto e fora de partida.",
            "Se você estiver em partida ou na seleção, ela roda assim que você sair."])])

    def mostrar_detalhada(self, caminho, gid):
        """Chegou uma análise detalhada pronta: mostra na aba Partidas."""
        if self.aba != "Partidas":
            self.trocar_aba("Partidas")
        self._preencher_partidas(manter=gid)
        self._desenhar("Análise detalhada", self._ler_relatorio(caminho))
        self._marcar_aberto(caminho)
        self.trazer_pra_frente()

    def pedir_analise(self):
        self.pedido_historico.set()
        self.trocar_aba("Agora")

    def _marcar_aberto(self, caminho):
        self.arquivo_aberto = caminho
        if self.aba == "Partidas":
            self.btn_pasta.config(text="Abrir em tela grande" if caminho else "Abrir pasta")

    def abrir_pasta(self):
        if self.aba == "Partidas" and self.arquivo_aberto and os.path.exists(self.arquivo_aberto):
            try:
                os.startfile(self.arquivo_aberto)
            except Exception:
                pass
            return
        pasta = os.path.join(PASTA, "relatorios" if self.aba == "Histórico" else "logs")
        os.makedirs(pasta, exist_ok=True)
        try:
            os.startfile(pasta)
        except Exception:
            pass

    def _inicio(self, e):
        self._x, self._y = e.x, e.y

    def _arrastar(self, e):
        self.root.geometry(f"+{e.x_root - self._x}+{e.y_root - self._y}")

    def trazer_pra_frente(self):
        """Quando o jogo fecha, o client do LoL volta por cima e a janelinha (que não tem
        ícone na barra de tarefas) fica escondida atrás dele. Liga e desliga o 'sempre no
        topo' pra ela voltar pra frente, sem roubar o foco do teclado."""
        try:
            self.root.attributes("-topmost", False)
            self.root.attributes("-topmost", True)
            self.root.lift()
        except Exception:
            pass

    def minimizar(self):
        self.minimizada = not self.minimizada
        self.root.geometry("390x30" if self.minimizada else "390x470")

    def alternar_voz(self):
        self.voz.ativa = not self.voz.ativa and os.name == "nt"
        self.btn_voz.config(text="🔊" if self.voz.ativa else "🔇")

    def mostrar(self, fase, secoes):
        """Conteúdo novo da aba Agora (vem do trabalhador). Nas outras abas só guarda."""
        self.agora = (fase, secoes)
        if not any(" — clique pra escolher" in t for t, _ in secoes):
            self.clicado = None   # saiu da escolha (travou ou a seleção acabou)
        if not any(" — clique pra exportar" in t for t, _ in secoes):
            self.runa_clicada = None
        if self.aba == "Agora":
            self._desenhar(fase, secoes)

    def ler_em_voz(self):
        """Lê em voz alta tudo o que está na tela (análise, histórico ou log)."""
        fase, secoes = self.exibido
        self.voz.parar()
        if not getattr(self.voz, "ativa", False):
            return
        self.voz.ler(fase, secoes)

    def _desenhar(self, fase, secoes):
        self.exibido = (fase, secoes)
        self.fase.config(text=fase)
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        for b in getattr(self, "botoes_opcao", []):   # botões do desenho anterior
            try:
                b.destroy()
            except Exception:
                pass
        self.botoes_opcao = []
        for titulo, linhas in secoes:
            self.txt.insert("end", titulo + "\n", "h")
            if " — clique pra exportar" in titulo and self.aba == "Agora":
                for l in linhas:   # páginas de runa viram botões: clicar = exportar pro client
                    m_ = re.match(r"\[(\d+)\]", str(l))
                    if not m_:   # recado (exportei / não exportei): texto normal
                        self.txt.insert("end", "• " + str(l) + "\n")
                        continue
                    idx = int(m_.group(1))
                    marcado = idx == self.runa_clicada
                    b = self.tk.Button(self.txt, text=str(l)[len(m_.group(0)) + 1 if m_ else 0:],
                                       command=lambda i=idx: self.exportar_runa(i), bd=0, anchor="w", justify="left",
                                       wraplength=340, padx=6, pady=3, cursor="hand2",
                                       font=("Segoe UI", 9, "bold" if marcado else "normal"),
                                       bg="#123a2a" if marcado else "#1f2836", fg="#7fe0b0" if marcado else "#dfe6ee",
                                       activebackground="#34425a", activeforeground="#7fe0b0")
                    self.botoes_opcao.append(b)
                    self.txt.window_create("end", window=b, padx=2, pady=2)
                    self.txt.insert("end", "\n")
                continue
            if " — clique pra escolher" in titulo and self.aba == "Agora":
                for l in linhas:   # opções de pick viram botões: clicar = escolher (a voz reage)
                    nome = str(l).split(" — ")[0].split(" (")[0]
                    chave = norm(nome)
                    marcado = chave == self.clicado
                    b = self.tk.Button(self.txt, text=str(l), command=lambda c=chave: self.escolher(c), bd=0,
                                       anchor="w", justify="left", wraplength=340, padx=6, pady=3,
                                       font=("Segoe UI", 9, "bold" if marcado else "normal"), cursor="hand2",
                                       bg="#3a2f12" if marcado else "#1f2836", fg="#e8c96b" if marcado else "#dfe6ee",
                                       activebackground="#34425a", activeforeground="#e8c96b")
                    self.botoes_opcao.append(b)
                    self.txt.window_create("end", window=b, padx=2, pady=2)
                    self.txt.insert("end", "\n")
                continue
            for l in linhas:
                self.txt.insert("end", "• " + str(l) + "\n")
        self.txt.config(state="disabled")

    # ---------------------------------------------------------------- aba Configurações
    # (texto, chave do config.json, valores: bool = caixinha; lista de (valor, rótulo) = opções; padrão)
    CONFIGS = [
        ("Seleção de campeões", None, None, None),
        ("Aceitar a partida sozinho", "auto_aceitar", True, False),
        ("Banir sozinho (deixa o ban sugerido em hover)", "auto_ban", ("hover", "desligado"), "desligado"),
        ("Escolher o campeão sozinho (deixa em hover)", "auto_escolher", ("hover", "desligado"), "desligado"),
        ("Confirmar o ban e o pick sozinho", "auto_travar",
         [("nunca", "Não, eu confirmo"), ("fim_do_tempo", "Nos últimos 4 segundos (sem dodge)"),
          ("na_hora", "Na hora (pra deixar o PC sozinho)")], "nunca"),
        ("Sugestões em todas as rotas (não só ADC)", "todas_as_rotas", True, True),
        ("Runas e feitiços", None, None, None),
        ("Exportar as runas", "runas_auto",
         [("clique", "Só quando eu clicar"), ("todos", "Sozinho quando todos escolherem"),
          ("travar", "Sozinho quando eu travar"), ("desligado", "Desligado (não mostra)")], "clique"),
        ("Trocar os feitiços junto com as runas", "feiticos_auto", True, True),
        ("Revisar a runa do Porofessor/Blitz pra esse jogo", "revisar_runas_de_app", True, True),
        ("Feitiço padrão (quando o jogo não pede outro)", "feitico_padrao",
         [("curar", "Curar"), ("barreira", "Barreira")], "curar"),
        ("Voz", None, None, None),
        ("Falar durante a partida", "voz_em_jogo", True, True),
        ("Voz muda de tom com o jogo (calma / provocante)", "voz_dinamica", True, True),
        ("Avisos de ouro (\"já pode fechar...\")", "avisos_ouro", True, True),
    ]

    def _desenhar_config(self):
        tk = self.tk
        self.exibido = ("Configurações", [])
        self.fase.config(text="Configurações — marque o que ele faz sozinho")
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        for b in getattr(self, "botoes_opcao", []):
            try:
                b.destroy()
            except Exception:
                pass
        self.botoes_opcao = []
        cfg = self.cfg
        estilo = dict(bg="#11151c", fg="#dfe6ee", activebackground="#11151c", activeforeground="#e8c96b",
                      selectcolor="#1f2836", anchor="w", font=("Segoe UI", 9), bd=0, highlightthickness=0)
        for texto, chave, valores, padrao in self.CONFIGS:
            if chave is None:
                self.txt.insert("end", texto + "\n", "h")
                continue
            if isinstance(valores, list):      # opções
                self.txt.insert("end", "  " + texto + ":\n")
                var = tk.StringVar(value=str(cfg.get(chave, padrao)))
                for val, rot in valores:
                    w = tk.Radiobutton(self.txt, text=rot, value=val, variable=var,
                                       command=lambda c=chave, v=var: self._mudar(c, v.get()), **estilo)
                    self.botoes_opcao.append(w)
                    self.txt.insert("end", "    ")
                    self.txt.window_create("end", window=w)
                    self.txt.insert("end", "\n")
            else:                              # caixinha (bool ou par ligado/desligado)
                if valores is True:
                    ligado = bool(cfg.get(chave, padrao))
                else:
                    ligado = cfg.get(chave, padrao) == valores[0]
                var = tk.BooleanVar(value=ligado)
                w = tk.Checkbutton(self.txt, text=texto, variable=var, **estilo,
                                   command=lambda c=chave, v=var, vs=valores:
                                   self._mudar(c, v.get() if vs is True else (vs[0] if v.get() else vs[1])))
                self.botoes_opcao.append(w)
                self.txt.insert("end", "  ")
                self.txt.window_create("end", window=w)
                self.txt.insert("end", "\n")
        self.txt.insert("end", "\nSalvo no config.json na hora. Confirmar ban/pick sozinho age por você na seleção: "
                               "se você não estiver no PC quando a partida começar, conta como AFK.\n")
        self.txt.config(state="disabled")

    def _mudar(self, chave, valor):
        """Mudou uma configuração: vale na hora (o trabalhador lê o mesmo config) e salva no config.json."""
        self.cfg[chave] = valor
        if chave == "voz_dinamica":
            self.voz.dinamica = bool(valor)
        try:
            caminho = os.path.join(PASTA, "config.json")
            with open(caminho + ".novo", "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=1)
            os.replace(caminho + ".novo", caminho)
        except Exception as e:
            print("Não consegui salvar o config.json:", e)

    def exportar_runa(self, idx):
        """Clique numa página de runa: o trabalhador exporta pro client (runas + feitiços)."""
        self.runa_clicada = idx
        self.pedido_runa.put(idx)
        self._desenhar(*self.exibido)

    def escolher(self, chave):
        """Clique numa opção da tela: vale como escolha até você deixar um campeão em hover no client."""
        self.clicado = chave
        self.pedido_escolha.put(chave)
        self._desenhar(*self.exibido)


# ---------------------------------------------------------------- laço principal
FILAS_SR = {400, 420, 430, 440, 480, 490}  # normais, solo/duo, flex, rápida/swiftplay


def resumo_aram(fonte, jg):
    """Resumo curto de ARAM (o coach completo é do Summoner's Rift: farm, visão e objetivos não valem aqui).
    Olha o que importa no ARAM: dano, mortes e participação nas lutas, comparado com o seu time.
    Não entra no histórico do coach."""
    eu = next((j for j in jg["jogadores"] if j["pid"] == jg.get("meu_pid")), None)
    if not eu:
        return None
    try:
        nome = (fonte.campeoes().get(eu["champ"]) or {}).get("name") or "?"
    except Exception:
        nome = "?"
    time_eu = [j for j in jg["jogadores"] if j["time"] == eu["time"]]
    dano_t = sum(j["dano"] for j in time_eu) or 1
    pct = round(100 * eu["dano"] / dano_t)
    pos_dano = sorted(time_eu, key=lambda j: -j["dano"]).index(eu) + 1
    pos_tank = sorted(time_eu, key=lambda j: -j["dano_recebido"]).index(eu) + 1
    abates_t = sum(j["k"] for j in time_eu) or 1
    part = round(100 * (eu["k"] + eu["a"]) / abates_t)
    media_mortes = sum(j["d"] for j in time_eu) / len(time_eu)
    res = "Vitória" if eu["vitoria"] else "Derrota"
    linhas = [f"{nome}: {eu['k']}/{eu['d']}/{eu['a']}",
              f"Dano em campeões: {eu['dano']:,}".replace(",", ".") + f" ({pct}% do time, {pos_dano}º do time)",
              f"Participação em abates: {part}%",
              f"Dano recebido: {pos_tank}º do time",
              f"Mortes: {eu['d']} (média do time {media_mortes:.1f})"]
    obs = []
    if eu["d"] >= media_mortes + 3:
        obs.append("Você morreu bem mais que o time: no ARAM, pegue os pacotes de vida e espere o engage do time.")
    if part < 45:
        obs.append("Pouca participação nas lutas: fique mais perto do time, a luta é o tempo todo.")
    if pct >= 28 or pos_dano == 1:
        obs.append("Você carregou no dano: continue assim.")
    elif pct < 15 and pos_tank > 2:
        obs.append("Pouco dano e pouco dano recebido: você ficou longe demais das lutas.")
    secoes = [("Resumo", linhas)] + ([("O que observar", obs)] if obs else [])
    fala = f"{res}! {eu['k']}, {eu['d']} e {eu['a']}, com {pct}% do dano do time."
    return {"titulo": f"ARAM — {res} de {nome}", "secoes": secoes, "fala": fala, "registro": None}


def montar_coach(fonte, coach, gid, draft):
    """Tenta montar o resumo da partida. Devolve None se os dados ainda não chegaram."""
    jg, tl = None, None
    try:
        bruto = fonte.partida(gid) if gid else None
        if bruto and bruto.get("participants"):
            jg = cm.normalizar_historico(bruto, fonte.puuid())
            tl = fonte.linha_do_tempo(gid)
    except Exception:
        jg = None
    if not jg or not jg.get("meu_pid"):
        eog = fonte.fim_de_jogo()
        if not eog:
            return None
        jg = cm.normalizar_eog(eog)
    if jg.get("fila") in FILAS_ARAM:
        return resumo_aram(fonte, jg)
    if jg.get("fila") and jg["fila"] not in FILAS_SR:
        return {"titulo": "Modo de jogo sem análise", "secoes": [("Resumo", [
            "O coach analisa partidas normais e ranqueadas no Summoner's Rift."])], "fala": None, "registro": None}
    try:
        nomes = fonte.itens()
    except Exception:
        nomes = {}
    return coach.analisar(jg, tl, draft, nomes)


def trabalhador(args, cfg, regras, saida, voz):
    fonte = Simulador() if args.simular else ClientLoL(cfg)
    analise = Analise(cfg, regras, fonte)
    coach = cm.Coach(regras, PASTA, analise)
    falados = {}
    conectado = args.simular
    draft = {}                 # o que o draft viu (condições, sugestão, seu campeão)
    ultimo_draft = []          # seções do draft, mostradas durante a partida
    pendente = None            # id da partida que precisa de resumo
    espera_desde = None
    relatorio = None
    aovivo = av.AoVivo(regras, analise)
    aovivo.cfg = cfg
    av.FALAS_HUMOR_PADRAO = FALAS_HUMOR[voz.estilo]
    narrar = cfg.get("assistente_ao_vivo", False)          # narração da partida inteira (desligada)
    dicas_tempo = cfg.get("dicas_inicio_segundos", 180)     # runas/itens só são faladas no começo
    itens_meio = cfg.get("alertas_itens_meio_jogo", False)  # alertas de build depois do começo
    inicio_falado = False
    runas_feitas, runa_msg = None, None   # runas exportadas nesta seleção (pra não repetir) e o recado da janela
    exportada = {"id": None, "reposicoes": 0}   # página que exportamos (se outro app trocar, volta ela)
    auto = Automacao(cfg, analise, fonte, voz)
    recado_auto = None
    obj_secoes = []
    if args.simular:
        aovivo.ler = Simulador.ao_vivo_falso
    ultimo_vivo, vivo_secoes, fila_nome = 0, [], ""
    voz_em_jogo = cfg.get("voz_em_jogo", True)
    avisos_ouro = cfg.get("avisos_ouro", True)   # "já dá pra comprar X" (independe da narração)
    ouro_secoes = []
    hist_feito, hist_rel = False, None   # análise do histórico de partidas (coach.analisar_historico)
    while True:
        try:
            # o que a aba Configurações muda vale na hora
            voz_em_jogo = cfg.get("voz_em_jogo", True)
            avisos_ouro = cfg.get("avisos_ouro", True)
            if not conectado:
                conectado = fonte.conectar()
                if not conectado:
                    saida.put(("Esperando o client do LoL abrir…", []))
                    time.sleep(3)
                    continue
                fonte.campeoes()
            fase = fonte.fase()
            if fase == "ReadyCheck":
                auto.fila()           # "auto_aceitar": aceita a partida
            if fase != "ChampSelect":
                analise.aram = None   # a próxima seleção confere o modo de novo
                analise.escolha_tela = None
                runas_feitas, runa_msg, recado_auto = None, None, None
                exportada = {"id": None, "reposicoes": 0}
                auto.nova_selecao()
            if fase == "ChampSelect":
                voz.humor = "coach"   # draft: coach direta
                fila_esc = getattr(args, "escolha", None)
                while fila_esc is not None and not fila_esc.empty():
                    analise.escolha_tela = fila_esc.get_nowait()
                relatorio, pendente = None, None
                s = fonte.sessao()
                if s:
                    if analise.aram is None:   # uma vez por seleção (o modo não muda no meio)
                        try:
                            analise.aram = bool(fonte.e_aram()) or bool(s.get("benchEnabled"))
                        except Exception:
                            analise.aram = bool(s.get("benchEnabled"))
                    out = analise.analisar(s)
                    # runas: exporta a página que você clicou (ou, com "runas_auto": "travar", a 1ª ao travar)
                    ops = out.get("runas_opcoes") or []
                    pedido = None
                    fila_r = getattr(args, "runa", None)
                    while fila_r is not None and not fila_r.empty():
                        pedido = fila_r.get_nowait()
                    trav = analise.ler_sessao(s)["travado"]
                    todos = all(m.get("championId") for m in (s.get("myTeam") or []) + (s.get("theirTeam") or [])) \
                        and bool(s.get("theirTeam"))
                    modo_r = cfg.get("runas_auto", "clique")
                    if pedido is None and ops and trav and runas_feitas != out.get("runas_champ") and (
                            modo_r == "travar" or (modo_r == "todos" and todos)):
                        pedido = 1
                    if pedido and ops and 1 <= pedido <= len(ops):
                        ok, msg = exportar_runas(fonte, ops[pedido - 1], out["runas_champ"], cfg)
                        runas_feitas = out.get("runas_champ") if ok else runas_feitas
                        if ok:
                            exportada = {"id": ops[pedido - 1].get("id_exportada"), "reposicoes": 0}
                        runa_msg = ("✓ Exportei: " if ok else "✗ Não exportei: ") + msg + "."
                        voz.falar(fala_estilo(cfg, "runas_ok" if ok else "runas_erro", txt=msg), 2)
                    # outro app (Porofessor, Blitz...) trocou a página depois da nossa: volta a nossa (até 2 vezes)
                    if exportada["id"]:
                        try:
                            atual = (fonte.get("/lol-perks/v1/currentpage") or {}).get("id")
                            if atual and atual != exportada["id"]:
                                if exportada["reposicoes"] < 2:
                                    fonte.enviar("PUT", "/lol-perks/v1/currentpage", exportada["id"])
                                    exportada["reposicoes"] += 1
                                else:
                                    exportada["id"] = None
                                    runa_msg = ("⚠ Outro app (Porofessor?) está trocando as suas runas. Desligue a "
                                                "importação automática de runas dele pra usar as do assistente.")
                        except Exception:
                            pass
                    recado_auto = auto.selecao(s, out) or recado_auto
                    if recado_auto:
                        out["secoes"].insert(0, ("Automático", [recado_auto]))
                    if runa_msg and ops:
                        out["secoes"] = [(t, (ls + [runa_msg]) if " — clique pra exportar" in t else ls)
                                         for t, ls in out["secoes"]]
                    fala_build = next((f[1] for f in out["falas"] if f[0] == "build"), None)
                    draft = {"conds": out["conds"], "sugerido": out["sugerido"] or draft.get("sugerido"),
                             "campeao": out["campeao"], "fala_build": fala_build or draft.get("fala_build")}
                    ultimo_draft = out["secoes"]
                    saida.put((out["fase"], out["secoes"]))
                    for item in out["falas"]:
                        chave, frase = item[0], item[1]
                        ident = item[2] if len(item) > 2 else frase
                        if frase and falados.get(chave) != ident:
                            falados[chave] = ident
                            voz.falar(frase)
            elif fase in ("InProgress", "Reconnect", "GameStart"):
                if not pendente:
                    pendente = fonte.id_partida() or "?"
                    espera_desde, vivo_secoes, obj_secoes, ouro_secoes = None, [], [], []
                    aovivo.nova_partida()
                    ultimo_vivo, inicio_falado = 0, False
                    if voz_em_jogo and narrar:
                        voz.falar(fala_estilo(cfg, "comeco"), 2)
                    try:
                        aram_agora = bool(fonte.e_aram())
                    except Exception:
                        aram_agora = False
                    # o foco vem da análise do Summoner's Rift (farm, mortes antes dos 15...): no ARAM não serve
                    foco = coach.ler_foco() if cfg.get("foco_inicio", True) and not aram_agora else None
                    if voz_em_jogo and foco:  # um hábito por vez: o ponto nº 1 da última análise
                        voz.falar(cm.para_fala(f"Foco de hoje: {foco[0].lower() + foco[1:]}."), 2, validade=120)
                    try:
                        fila_nome = fonte.fila()
                    except Exception:
                        fila_nome = ""
                falados.clear()
                dados = aovivo.ler()  # API local do jogo: leve, dá pra ler a cada ~2 s
                if dados:
                    if narrar:
                        n = aovivo.acompanhar(dados, draft.get("campeao"))
                        obj_secoes = n["secoes"]
                        if voz_em_jogo:
                            for prio, frase in n["falas"]:
                                voz.falar(frase, prio)
                    if time.time() - ultimo_vivo >= 10:  # runas/itens deles: a cada 10 s basta
                        ultimo_vivo = time.time()
                        try:
                            itens_c = fonte.itens_detalhados()
                        except Exception:
                            itens_c = {}
                        r = aovivo.analisar(dados, draft.get("campeao"), itens_c)
                        vivo_secoes = r["secoes"]
                        t_jogo = (dados.get("gameData") or {}).get("gameTime", 0) or 0
                        if voz_em_jogo and (t_jogo <= dicas_tempo or itens_meio):
                            for f in r["falas"]:
                                voz.falar(f, 2)
                        # build ao vivo (o que eles compraram muda a sua build): o jogo todo, cada coisa uma vez
                        if voz_em_jogo and cfg.get("build_ao_vivo", True):
                            for f in r.get("falas_build", []):
                                voz.falar(f, 2)
                    if avisos_ouro:
                        try:
                            itens_c = fonte.itens_detalhados()
                        except Exception:
                            itens_c = {}
                        f_ouro, linha_ouro = aovivo.ouro(dados, draft.get("campeao"), itens_c,
                                                         draft.get("conds"), cfg)
                        ouro_secoes = [("Ouro", [linha_ouro])] if linha_ouro else []
                        if voz_em_jogo:
                            for prio, frase in f_ouro:
                                voz.falar(frase, prio)
                    # voz dinâmica: o clima da partida muda o jeito da voz (calma / provocante); fala só na virada
                    if voz.dinamica:
                        humor, frase_h = aovivo.humor_do_jogo(dados, draft.get("campeao"))
                        voz.humor = humor
                        if voz_em_jogo and frase_h and not aram_agora:
                            voz.falar(frase_h, 2, humor=humor)
                    if not inicio_falado:  # começo do jogo: lembra o ajuste de build do draft, uma vez
                        inicio_falado = True
                        if voz_em_jogo and draft.get("fala_build"):
                            voz.falar("Lembrete: " + draft["fala_build"], 2)
                manter = [x for x in ultimo_draft if x[0] == "Ajuste de build" or x[0].startswith("Sua lane")]
                titulo = "Partida em andamento" + (f" — {fila_nome}" if fila_nome else "") + " — boa sorte!"
                saida.put((titulo, ouro_secoes + obj_secoes + vivo_secoes + manter))
                time.sleep(0.5)
            elif pendente:
                espera_desde = espera_desde or time.time()
                rel = montar_coach(fonte, coach, pendente if pendente != "?" else None, draft)
                if rel is None and time.time() - espera_desde < 120:
                    saida.put(("Preparando o resumo da partida…", []))
                else:
                    relatorio = rel or {"titulo": "", "secoes": [("Resumo", [
                        "Não consegui ler as estatísticas dessa partida."])], "fala": None, "registro": None}
                    pendente, draft, ultimo_draft = None, {}, []
                    if relatorio.get("registro"):
                        coach.salvar_relatorio(relatorio)
                        analise.atualizar_recorde()
                    if cfg.get("coach_fala_completa", False) and relatorio.get("secoes"):
                        # lê o relatório inteiro, seção por seção (pode levar uns minutos)
                        for titulo_s, linhas in relatorio["secoes"]:
                            texto = cm.para_fala(titulo_s + ". " + " ".join(linhas))
                            voz.falar(texto, 3, validade=900)
                    elif relatorio.get("fala"):
                        voz.falar(cm.para_fala(relatorio["fala"]))
            else:
                # fora de partida (com ou sem o resumo da última na tela): atende os pedidos da janela.
                # Análise detalhada (aba Partidas) e histórico (uma vez por dia, ou "Analisar agora")
                pdet = getattr(args, "pedido_det", None)
                if pdet is not None and not pdet.empty():
                    gid = pdet.get_nowait()
                    saida.put(("Análise detalhada…", [("Aguarde", ["Lendo a partida e a linha do tempo no client…"])]))
                    try:
                        jogo = fonte.partida(gid)
                        rel = cm.analise_detalhada(coach, jogo, fonte.linha_do_tempo(gid), fonte.puuid(),
                                                   fonte.itens_detalhados(), regras) if jogo else None
                    except Exception as e:
                        rel = {"titulo": "Análise detalhada", "fala": None,
                               "secoes": [("Erro", [f"Não consegui analisar essa partida ({e!r})."])]}
                    if not rel:
                        rel = {"titulo": "Análise detalhada", "fala": None, "secoes": [("Partida antiga", [
                            "O client não tem mais essa partida (ele guarda só as ~20 mais recentes)."])]}
                    caminho = coach.salvar_txt(rel, f"detalhada_{gid}.txt")
                    args.det_prontos.put((caminho, gid))
                    if cfg.get("detalhada_ler_tudo", False):
                        voz.ler(rel["titulo"], rel["secoes"])
                    else:  # o veredito inteiro: PARE, MANTENHA e MELHORE, item por item
                        voz.ler(rel["titulo"], rel["secoes"], so=("PARE", "MANTENHA", "MELHORE"))
                marca_hist = os.path.join(PASTA, "historico_analisado_em.txt")
                pedido = getattr(args, "pedido_hist", None)
                agora_pedido = bool(pedido and pedido.is_set())   # botão "Analisar agora" da aba Histórico
                if not hist_feito or agora_pedido:
                    hist_feito = True
                    if pedido:
                        pedido.clear()
                    try:
                        ultimo = open(marca_hist, encoding="utf-8").read().strip()
                    except Exception:
                        ultimo = ""
                    if agora_pedido or args.historico or (cfg.get("historico_diario", True)
                                                          and ultimo != time.strftime("%Y-%m-%d")):
                        saida.put(("Analisando seu histórico de partidas…", []))
                        hist_rel = coach.analisar_historico(
                            fonte, 20, progresso=lambda i, n: saida.put((f"Analisando seu histórico… partida {i} de {n}", [])))
                        try:
                            coach.salvar_historico_txt(hist_rel)
                            with open(marca_hist, "w", encoding="utf-8") as f:
                                f.write(time.strftime("%Y-%m-%d"))
                        except Exception:
                            pass
                        analise.atualizar_recorde()
                        if hist_rel.get("fala"):
                            voz.falar(cm.para_fala(hist_rel["fala"]), 3, validade=900)
                if agora_pedido:
                    relatorio = None   # pediu o histórico: ele toma a tela no lugar do resumo da última partida
                if relatorio:
                    saida.put(("Coach — resumo da última partida", relatorio["secoes"]))
                    falados.clear()
                    time.sleep(cfg.get("intervalo_segundos", 1.5))
                    continue
                if hist_rel:
                    saida.put(("Coach — " + hist_rel["titulo"], hist_rel["secoes"]))
                    falados.clear()
                    time.sleep(cfg.get("intervalo_segundos", 1.5))
                    continue
                saida.put(("Fora da seleção de campeões", [("Tudo pronto", [
                    "Assim que a seleção começar, eu analiso e te falo o melhor pick.",
                    "Quando a partida acabar, eu te passo o resumo do coach.",
                    f"Voz em uso: {voz.status}."])]))
                falados.clear()
        except (urllib.error.URLError, ConnectionError, OSError):
            conectado = False
            if not args.simular:
                fonte.resumo = None
            saida.put(("Perdi a conexão com o client, tentando de novo…", []))
            time.sleep(3)
            continue
        except Exception as e:
            saida.put(("Erro na análise", [("Detalhe", [repr(e)])]))
        time.sleep(cfg.get("intervalo_segundos", 1.5))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simular", action="store_true", help="seleção de mentira, pra testar")
    ap.add_argument("--aram", action="store_true", help="com --simular: simula uma partida de ARAM")
    ap.add_argument("--historico", action="store_true", help="analisa suas últimas partidas assim que abrir")
    ap.add_argument("--sem-janela", action="store_true", help="só texto no terminal")
    ap.add_argument("--testar-voz", action="store_true", help="fala os termos do jogo pra conferir a pronúncia")
    args = ap.parse_args()
    Simulador.aram = bool(getattr(args, "aram", False))
    try:
        if atualizar_codigo(carregar_json("config.json")):
            # reabre com a versão nova (uma vez só: a variável evita laço)
            subprocess.Popen([sys.executable, os.path.abspath(__file__)] + sys.argv[1:],
                             env=dict(os.environ, ASSISTENTE_ATUALIZADO="1"), cwd=PASTA)
            return
    except Exception as e:
        print("Atualização do programa falhou, seguindo com a versão atual:", e)
    cfg, regras = carregar_config()
    if args.testar_voz:
        Voz.extra = {k: v for k, v in (regras.get("pronuncia") or {}).items() if not k.startswith("_")}
        Voz.extra_multi = {k: v for k, v in (regras.get("pronuncia_multilingue") or {}).items() if not k.startswith("_")}
        v = Voz(True, cfg)
        prov, nome = v.opcoes[0]
        print("Teste de voz")
        print(f"  provedor: {prov} | voz: {nome} | velocidade: {v.vel_neural} | tom: {v.tom}"
              f" | cache: {'ligado' if v.usar_cache else 'desligado'}")
        v._validada.wait(30)
        if not v.provedor or v.so_cache:
            print(f"\nA voz autorizada NÃO está disponível agora: {v.status}.")
            print("Nenhuma voz substituta foi usada. O motivo está no voz_log.txt (pasta do programa).")
            print("Confira a internet; no Azure, a chave e a região no config_voz_local.json.")
            return
        print(f"  disponível: sim ({v.status})" + ("" if v.ativa else "  [fora do Windows: só texto]"))
        apelidos = {int(k): t for k, t in (regras.get("apelidos_itens") or {}).items() if str(k).isdigit()}
        apelidos = {**av.APELIDOS_ITENS, **apelidos}
        # primeiro as 4 frases de aprovação da voz, cada uma no seu tom; depois a lista de pronúncia
        frases = [(f, 2, h) for f, h in Voz.TESTE_HUMOR] + [(f, 2, None) for f in Voz.TESTE] + \
            [(f, p, None) for f, p in Voz.TESTE_ANIMADA] + \
            [(f"Já pode fechar {t}", 2, None) for t in list(dict.fromkeys(apelidos.values()))[:12]]
        print("\nAnote o número das frases que soarem erradas (1 a 4: o jeito da voz; o resto: pronúncia).\n")
        for n, (frase, prio, humor) in enumerate(frases, 1):
            print(f"{n:2}. {frase}" + (f"  [tom: {humor}]" if humor else "") + f"\n    (falado como: {v.pronuncia(frase)})")
            v.falar(frase, prio, validade=600, humor=humor)
            while not v.fila.empty() or v.tocando_prio:
                time.sleep(0.2)
            time.sleep(1.5 if v.ativa else 0)
        print("\nPra corrigir: no regras.json, em \"pronuncia_multilingue\", escreva o termo e como ele deve soar,")
        print('ex.: "engage": "enguêidji". Ou me mande os números que eu ajusto.')
        return
    voz = Voz(cfg.get("voz", True), cfg)
    Voz.extra = {k: v for k, v in (regras.get("pronuncia") or {}).items() if not k.startswith("_")}
    Voz.extra_multi = {k: v for k, v in (regras.get("pronuncia_multilingue") or {}).items() if not k.startswith("_")}
    if os.environ.get("ASSISTENTE_ATUALIZADO"):
        voz.falar("Atualizei o programa pra versão nova", 2, validade=60)
    voz.falar(fala_estilo(cfg, "pronta"), 2, validade=60)
    class SaidaComAviso(queue.Queue):
        """Tudo que vai pra janela leva junto, no topo, o aviso curto da voz (quando a voz não pode falar)."""
        def put(self, item, *a, **k):
            if voz.aviso and isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], list):
                item = (item[0], [("Voz", [voz.aviso])] + item[1])
            return super().put(item, *a, **k)

    saida = SaidaComAviso()
    args.pedido_hist = threading.Event()  # aba Histórico -> "Analisar agora"
    args.pedido_det = queue.Queue()       # aba Partidas -> "Análise detalhada" (id da partida)
    args.det_prontos = queue.Queue()      # trabalhador -> janela (arquivo pronto)
    args.escolha = queue.Queue()          # aba Agora -> clique numa opção de pick
    args.runa = queue.Queue()             # aba Agora -> clique numa página de runa
    threading.Thread(target=trabalhador, args=(args, cfg, regras, saida, voz), daemon=True).start()

    if args.sem_janela:
        ultimo = None
        while True:
            fase, secoes = saida.get()
            atual = (fase, json.dumps(secoes, ensure_ascii=False))
            if atual != ultimo:
                ultimo = atual
                print("\n=== " + fase)
                for t, ls in secoes:
                    print("-- " + t)
                    for l in ls:
                        print("   • " + l)
    else:
        jan = Janela(voz)
        jan.pedido_historico = args.pedido_hist
        jan.pedido_det = args.pedido_det
        jan.pedido_escolha = args.escolha
        jan.pedido_runa = args.runa
        jan.cfg = cfg
        nomes_champ = {norm(k): k for k in (regras.get("perfis") or {})}
        jan.nome_campeao = lambda chave: nomes_champ.get(chave, str(chave).title())
        ultimo = [None]
        ultimo_topo = [0.0]

        def atualizar():
            try:
                while True:
                    fase, secoes = saida.get_nowait()
                    if (fase, secoes) != ultimo[0]:
                        mudou_fase = not ultimo[0] or ultimo[0][0] != fase
                        ultimo[0] = (fase, secoes)
                        jan.mostrar(fase, secoes)
                        # partida acabou / resumo chegou: garante que a janela apareça
                        if mudou_fase and not fase.startswith("Partida em andamento"):
                            jan.trazer_pra_frente()
            except queue.Empty:
                pass
            except Exception as e:
                # um erro ao desenhar não pode congelar a janela pra sempre
                print("Erro ao atualizar a janela:", e)
            try:
                while True:
                    caminho, gid = args.det_prontos.get_nowait()
                    jan.mostrar_detalhada(caminho, gid)
            except queue.Empty:
                pass
            except Exception as e:
                print("Erro ao mostrar a análise detalhada:", e)
            # fora da partida, a cada 3 s reafirma o 'sempre no topo' (dentro do jogo não,
            # pra não atrapalhar a tela cheia)
            fase_atual = ultimo[0][0] if ultimo[0] else ""
            if not fase_atual.startswith("Partida em andamento") and time.time() - ultimo_topo[0] >= 3:
                ultimo_topo[0] = time.time()
                jan.trazer_pra_frente()
            jan.root.after(300, atualizar)

        atualizar()
        jan.root.mainloop()


if __name__ == "__main__":
    main()
