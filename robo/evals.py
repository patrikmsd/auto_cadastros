"""Evals: em horário marcado, o robô confere sozinho se acertou. Sem IA: não custa nada. No CRM, só lê.

Cada rodada faz duas coisas:
  1. Casos fixos (robo/testar_arbitro.py): as reclamações das analistas, com dados inventados. Leva segundos e avisa se uma
     mudança no código trouxe um erro antigo de volta.
  2. Cards terminados: abre no CRM os cards que já saíram do filtro das analistas e compara o que o robô tinha dito com o que
     ficou salvo. A resposta certa é a da analista (ou a marca dela na mesa de revisão, se houver).

  certo            ela salvou o que o robô disse
  aceito sem prova ela salvou o que o robô disse, mas nada confirmava: ela pode ter aceitado sem olhar. Fica fora da conta
  inventou         o robô deu um valor e ela salvou outro
  acusou à toa     o robô apontou erro e ela manteve o card
  deixou passar    o robô disse "certo" e ela mudou
  não achou        o robô não achou o valor e ela preencheu. Mostra o que falta ler; não é erro, fica fora da conta
  difere do documento  o robô tinha prova (duas leituras iguais) e ficou salvo outro valor. Nos cards reais de 28/12/2026 quem
                   estava errado era o card; mas pode ser a prova que falhou, então alguém olha o documento. Fora da conta

Acerto = certo ÷ (certo + inventou + acusou à toa + deixou passar). O número sai separado por versão das regras
(`arbitro.VERSAO`): dá para ver se uma mudança melhorou ou piorou o robô.

No servidor roda nos horários de `evals_horarios` (robo/config.py; padrão 12:30 e 19:00), usando uma vaga que sobrar: analista
esperando passa na frente. Resultado na administração, em /admin#evals (tabelas evals e evals_campos do assistente.db).
Uso:  python -m robo.evals [--limite 30] [--dias 15] [--cards COD1,COD2] [--so-fixos]
"""
import argparse
import json
import re
import threading
import time
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import arbitro, config, regras, revisao

CERTO, SEM_PROVA, INVENTOU, A_TOA, PASSOU, NAO_ACHOU, DIFERE = CLASSES = (
    "certo", "aceito sem prova", "inventou", "acusou à toa", "deixou passar", "não achou", "difere do documento")
ERROS = (INVENTOU, A_TOA, PASSOU)
POR_RODADA, DIAS = 30, 15  # cards por rodada (uns 20 s cada) · só os analisados nos últimos dias
ATRASO_MAXIMO = 4  # horas: servidor desligado na hora marcada ainda roda ao voltar, até aqui
CARD = "_card"  # linha que marca o card como conferido, mesmo sem nenhum campo para julgar
ANTIGA = "antes de 28/12/2026"  # resultado gravado sem a versão das regras

# ---------------- o que o robô disse × o que ficou salvo (não usa CRM nem banco) ----------------

VAZIO = re.compile(r"^\s*(?:[.\-_/0\s]*|S\s*/?\s*N[º°o]?|Selecione.*|Não Informado)\s*$", re.I)
# valor de enfeite que as analistas põem de propósito: não diz se o robô leu certo. Km = "1" em 9 de 9 cards reais (28/12/2026)
ENFEITE = {"vhclKmtr": re.compile(r"^0*1$")}
MUDAM_SOZINHOS = {"vhclFipeVl", "vhclFipeProtectedVl"}  # o CRM atualiza a FIPE todo mês
SO_FORMATO = {"clntEmail", "clntPhoneMobile1", "clntPhoneMobile2", "vhclExprtnDay"}  # "certo" aqui é só o formato: mudar não é erro do robô
# campos em que o robô só compara, nunca dá um valor para preencher: o texto dele mistura as fontes
SO_COMPARA = {"vhclBrand", "vhclModel", "vhclFbrctnYrMdl", "vhclFipeCode", "qttnClientState", "qttnClientCity", "qttnPlansTableSelect", "clntEmail"}
# o que só pode ser igual ao documento. O endereço pode ser outro (comprovante antigo, no nome dos pais) e o RG pode ser o CPF
DO_DOCUMENTO = {*arbitro.CAMPOS.values(), "clntExpdtDate", "clntfrstQual", "clntCNHExpir", "clntBirthdate", "vhclFbrctnYr"}
ABREVIADO = {"R": "RUA", "AV": "AVENIDA", "TV": "TRAVESSA", "ROD": "RODOVIA", "PC": "PRACA", "AL": "ALAMEDA", "EST": "ESTRADA",
             "JD": "JARDIM", "RES": "RESIDENCIAL", "ST": "SETOR", "PQ": "PARQUE", "VL": "VILA", "CJ": "CONJUNTO", "LOT": "LOTEAMENTO"}


def _so(t):
    return re.sub(r"[^A-Z0-9]", "", regras.sem_acento(str(t or "")))


def vazio(campo, valor):
    return bool(VAZIO.match(str(valor)) or campo in ENFEITE and ENFEITE[campo].match(str(valor).strip()))


def bate(campo, a, b):
    """É o mesmo valor? Não olha acento, maiúscula, pontuação nem zero à esquerda."""
    x, y = _so(a), _so(b)
    if x == y:
        return True
    if not x or not y:
        return False
    if x.isdigit() and y.isdigit():
        return x.lstrip("0") == y.lstrip("0")
    if campo == "clntCNHCategory":
        return sorted(x) == sorted(y)  # "A, B" × "AB"
    if campo == "vhclClr":
        return x[:4] == y[:4]  # Branca × BRANCO
    if campo == "clntExpdt":
        return x.startswith(y) or y.startswith(x)  # "SP" × "SP SP", "SSP" × "SSP GO"
    if campo in ("clntAddress", "clntAddressNeighborhood"):  # "R DO CAMPO II" × "Rua do Campo II, casa 3"
        p, q = ({ABREVIADO.get(w, w) for w in re.findall(r"[A-Z0-9]+", regras.sem_acento(t))} for t in (a, b))
        return p <= q or q <= p
    return False


def _impossivel(campo, valor):
    """O valor do card é errado com certeza (o dígito não fecha, e-mail sem @): a analista manter não quer dizer que o robô errou."""
    chave = next((k for k, n in arbitro.CAMPOS.items() if n == campo and k != "nome"), None)
    if campo == "clntEmail":
        return bool(revisao._a().problema_email(valor)[1] or "@" not in valor)
    return bool(chave) and not arbitro.possivel(chave, arbitro.normal(chave, valor)) and not arbitro.cnpj_valido(arbitro.digitos(valor))


def classificar(x, agora, marca=None):
    """Um campo do resultado × o valor salvo hoje. Devolve (classe, valor do robô, valor certo, quem disse) ou None quando não
    dá para julgar: campo vazio, ela não usou a sugestão, o robô só pediu para olhar e estava certo...
    agora = None: o campo não foi lido no CRM · marca = linha da tabela `revisoes` (mesa de revisão)."""
    campo, status, juiz = x["nome"], x["status"], "CRM"
    antes, robo = str(x.get("atual") or ""), str(x.get("encontrado") or "")
    if campo in SO_COMPARA or robo.startswith(arbitro.SEM_VALOR) or VAZIO.match(robo):  # 2º celular "00000000000": regra, não leitura
        robo = ""
    if marca:
        if marca["acao"] not in ("certo", "corrigido"):
            return None
        agora, juiz = marca["valor_certo"] if marca["acao"] == "corrigido" else robo or antes, "mesa de revisão"
    if campo in MUDAM_SOZINHOS or agora is None or vazio(campo, agora):
        return None
    tinha = not vazio(campo, antes)
    manteve = tinha and bate(campo, antes, agora)
    so_formato = tinha and bate(campo, robo, antes)  # "José" → "JOSE", ou um aviso sobre outra coisa (placa física antiga)
    diz = lambda classe, valor=robo: (classe, valor, str(agora), juiz)

    if status == "ok" or x.get("substitui") and so_formato:
        # RG: o do documento e o CPF valem os dois; ela trocou para o que o robô mostrava
        return diz(CERTO, robo or antes) if manteve or robo and bate(campo, robo, agora) else None if campo in SO_FORMATO else diz(PASSOU, robo or antes)
    if so_formato:
        return None
    if robo and bate(campo, robo, agora):
        return diz(SEM_PROVA if x.get("prova") is False else CERTO)
    provado = x.get("prova") is True and bool(robo)
    if status == "diverge":  # acusou: ela manteve ou trocou?
        if manteve:
            return None if _impossivel(campo, antes) else diz(DIFERE if provado else A_TOA)
        return diz(DIFERE if provado else INVENTOU if robo else CERTO)
    if manteve:
        return diz(DIFERE) if provado and campo in DO_DOCUMENTO else None
    return diz(DIFERE if provado else INVENTOU) if robo else None if tinha else diz(NAO_ACHOU)


def julgar_card(res, agora, marcas=()):
    """Todos os campos de um resultado.json. agora = {campo: valor salvo hoje} · marcas = linhas de `revisoes` deste card."""
    por_campo, linhas = {m["campo"]: m for m in marcas}, []
    for x in res.get("campos") or []:
        dito = classificar(x, agora.get(x["nome"]), por_campo.get(x["nome"]))
        if dito:
            classe, robo, certo, juiz = dito
            linhas.append({"campo": x["nome"], "rotulo": x.get("rotulo") or x["nome"], "classe": classe, "status": x["status"],
                           "antes": str(x.get("atual") or ""), "robo": robo, "certo": certo, "fonte": x.get("fonte") or "",
                           "nota": (x.get("nota") or "")[:300], "prova": x.get("prova"), "no_botao": bool(x.get("pode_preencher")), "juiz": juiz})
    return linhas


def acerto(contas):
    """Em %, ou None sem nada para contar."""
    total = contas.get(CERTO, 0) + sum(contas.get(e, 0) for e in ERROS)
    return round(100 * contas.get(CERTO, 0) / total, 1) if total else None


# ---------------- leitura do card no CRM (só leitura) ----------------

JS_LER = r"""(modal, nomes) => Object.fromEntries(nomes.map(n => {
  const e = modal.querySelector(`[id="${n}"], [name="${n}"]`);
  if (!e) return [n, null];
  return [n, e.tagName === 'SELECT' ? [...e.selectedOptions].map(o => o.text.trim()).join(', ') : String(e.value ?? '').trim()];
}))"""


def _ler_card(page, codigo, campos):
    """{campo: valor salvo hoje}. Marca, modelo e ano vêm do título do card, como no resultado."""
    from .explorar import JS_BUSCA
    from .gravar_crm import _abrir_card, _ir_para_aba

    modal = _abrir_card(page, codigo)
    agora = {}
    for aba, campo in (("Contato", "clntFullName"), ("Cotações", "vhclPlates")):
        nomes = [c["nome"] for c in campos if c.get("aba") == aba]
        if nomes and _ir_para_aba(page, modal, aba, campo, lambda: None):
            agora.update(modal.evaluate(JS_LER, nomes))
    titulo = next((c["veiculo"] for c in page.evaluate(JS_BUSCA, []) if c["codigo"] == codigo), "")
    marca, _, resto = titulo.partition(",")
    ano = arbitro.ano_modelo(titulo)
    if resto and ano:
        agora.update(vhclBrand=marca.strip(), vhclFbrctnYrMdl=str(ano), vhclModel=resto.strip()[:-4].strip())
    return agora


# ---------------- banco e escolha dos cards ----------------

def preparar():
    with revisao._a()._banco() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS evals (id INTEGER PRIMARY KEY AUTOINCREMENT, inicio TEXT, fim TEXT, origem TEXT,
            regras TEXT, fixos_certos INT, fixos_total INT, fixos_erros TEXT, cards INT DEFAULT 0, nao_abriram TEXT, erro TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS evals_campos (id INTEGER PRIMARY KEY AUTOINCREMENT, rodada INT, codigo TEXT, placa TEXT,
            pasta TEXT, regras TEXT, analisado TEXT, campo TEXT, rotulo TEXT, classe TEXT, status TEXT, antes TEXT, robo TEXT, certo TEXT,
            fonte TEXT, nota TEXT, prova INT, no_botao INT, juiz TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS evals_card ON evals_campos (codigo, pasta)")


def _consultar(sql, *valores):
    with revisao._a()._banco() as db:
        cur = db.execute(sql, valores)
        nomes = [d[0] for d in cur.description]
        return [dict(zip(nomes, linha)) for linha in cur.fetchall()]


FALHAS = Counter()  # card que não abriu 2 vezes não é tentado de novo até o servidor reiniciar


def candidatos(dias=DIAS, so=()):
    """Cards prontos e ainda não conferidos nesta análise, o mais recente primeiro (é a versão das regras que interessa)."""
    a, desde = revisao._a(), time.time() - dias * 86400
    feitos = {(x["codigo"], x["pasta"]) for x in _consultar("SELECT DISTINCT codigo, pasta FROM evals_campos")}
    with a._trava:
        prontos = [{"codigo": v.get("codigo") or k, "placa": v.get("placa") or "", "pasta": v.get("pasta") or "", "fim": v.get("fim") or 0}
                   for k, v in a.TRABALHOS.items() if v.get("estado") == "pronto"]
    if so:
        return [t for t in prontos if t["codigo"] in so or t["placa"] in so]
    prontos = [t for t in prontos if t["fim"] >= desde and (t["codigo"], t["pasta"]) not in feitos and FALHAS[t["codigo"]] < 2]
    return sorted(prontos, key=lambda t: -t["fim"])


# ---------------- a rodada ----------------

ANDAMENTO = {"rodando": False, "etapa": "", "feitos": 0, "total": 0}
_UMA = threading.Lock()  # uma rodada por vez
VAGA = "\0evals"


@contextmanager
def _vaga():
    """Uma vaga do servidor, quando sobrar: nenhuma analista esperando e a análise automática parada (ela dá a vez aos evals)."""
    a = revisao._a()
    a.AUTO["dar_a_vez"] = True
    try:
        with a._vez:
            while len(a.RODANDO) >= config.SIMULTANEOS or a.FAIXA_AUTO in a.RODANDO.values() or a.FILA.livre() is not None:
                a._vez.wait(3)
            a.RODANDO[VAGA] = a.FAIXA_AUTO
    finally:
        a.AUTO["dar_a_vez"] = False
    try:
        yield
    finally:
        with a._vez:
            a.RODANDO.pop(VAGA, None)
            a._vez.notify_all()


def _falta_vaga():
    """Tem analista que só não começou por falta de vaga: os evals fecham o navegador e devolvem a deles."""
    a = revisao._a()
    with a._vez:
        ocupadas = set(a.RODANDO.values())
        return len(a.RODANDO) >= config.SIMULTANEOS and any(faixa not in ocupadas for _, faixa in a.FILA.pedidos)


def _conferir(rodada, fila, limite, dizer):
    """Abre o CRM uma vez e confere os cards da fila até o limite, ou até uma analista precisar da vaga.
    Devolve (quantos conferiu, o que sobrou da fila, [cards que não abriram])."""
    from playwright.sync_api import sync_playwright

    from .lote import listar
    from .sessao import abrir, proteger

    feitos, nao_abriram = 0, []
    with sync_playwright() as p:
        browser, ctx, page = abrir(p, login_automatico=True)
        try:
            proteger(ctx)  # só leitura: a trava cancela qualquer gravação
            ANDAMENTO["etapa"] = "lendo o filtro das analistas"
            itens, total, _ = listar(page, None, None)
            if total is None:
                raise RuntimeError("não deu para ler o filtro (sessão do CRM vencida ou CRM fora do ar)")
            no_filtro = {i["code"] for i in itens}
            fila = [t for t in fila if t["codigo"] not in no_filtro]  # ainda na mão da analista: fica para depois
            ANDAMENTO["total"] = ANDAMENTO["feitos"] + min(len(fila), limite)
            while fila and feitos < limite:
                t = fila.pop(0)
                ANDAMENTO["etapa"] = f"conferindo {t['placa'] or t['codigo']}"
                try:
                    res = json.loads((Path(t["pasta"]) / "resultado.json").read_text(encoding="utf-8"))
                    linhas = _guardar(rodada, t, res, _ler_card(page, t["codigo"], res.get("campos") or []))
                    contas = Counter(x["classe"] for x in linhas)
                    dizer(f"   {t['placa'] or t['codigo']}: " + (", ".join(f"{q} {c}" for c, q in contas.items()) or "nada para julgar"))
                    feitos += 1
                    ANDAMENTO["feitos"] += 1
                except Exception as e:  # um card que não abre não para a rodada
                    FALHAS[t["codigo"]] += 1
                    nao_abriram.append(f"{t['placa'] or t['codigo']}: {str(e).splitlines()[0][:120] if str(e) else type(e).__name__}")
                    dizer(f"   {nao_abriram[-1]}")
                if _falta_vaga():  # só depois de um card: cada abertura do navegador avança ao menos um
                    break
        finally:
            browser.close()
    return feitos, fila, nao_abriram


def _guardar(rodada, t, res, agora):
    regra = res.get("regras") or ANTIGA
    analisado = f"{datetime.fromtimestamp(t['fim']):%d/%m/%Y %H:%M}" if t["fim"] else ""
    # o que ficou salvo no card, ao lado do resultado: dá para julgar de novo sem abrir o CRM (ex.: outra versão das regras)
    (Path(t["pasta"]) / "salvo_no_crm.json").write_text(json.dumps(agora, ensure_ascii=False, indent=1), encoding="utf-8")
    with revisao._a()._banco() as db:
        linhas = julgar_card(res, agora, revisao._marcas(db, t["codigo"], t["pasta"]))
        db.execute("DELETE FROM evals_campos WHERE codigo = ? AND pasta = ?", (t["codigo"], t["pasta"]))  # --cards: confere de novo
        for x in [{"campo": CARD}] + linhas:
            x = {**x, "rodada": rodada, "codigo": t["codigo"], "placa": t["placa"], "pasta": t["pasta"], "regras": regra, "analisado": analisado}
            db.execute(f"INSERT INTO evals_campos ({', '.join(x)}) VALUES ({', '.join('?' * len(x))})", tuple(x.values()))
    return linhas


def rodada(origem, limite=POR_RODADA, dias=DIAS, so=(), so_fixos=False, dizer=print):
    """Casos fixos + cards terminados. Devolve o número da rodada, ou None se já há uma em andamento."""
    from . import testar_arbitro

    if not _UMA.acquire(blocking=False):
        return None
    agora = lambda: f"{datetime.now():%Y-%m-%d %H:%M:%S}"
    try:
        ANDAMENTO.update(rodando=True, etapa="casos fixos", feitos=0, total=0)
        fixos = testar_arbitro.rodar()
        quebrados = [f"{nome}: {detalhe}" for nome, certo, detalhe in fixos if not certo]
        with revisao._a()._banco() as db:
            rodada_n = db.execute("INSERT INTO evals (inicio, origem, regras, fixos_certos, fixos_total, fixos_erros) VALUES (?,?,?,?,?,?)",
                                  (agora(), origem, arbitro.VERSAO, len(fixos) - len(quebrados), len(fixos),
                                   json.dumps(quebrados, ensure_ascii=False))).lastrowid
        dizer(f"evals {rodada_n} ({origem}): casos fixos {len(fixos) - len(quebrados)}/{len(fixos)}")
        feitos, nao_abriram, erro = 0, [], ""
        fila = [] if so_fixos else candidatos(dias, so)
        try:
            while fila and feitos < limite:
                ANDAMENTO["etapa"] = "esperando uma vaga"
                with _vaga():
                    n, fila, ruins = _conferir(rodada_n, fila, limite - feitos, dizer)
                feitos, nao_abriram = feitos + n, nao_abriram + ruins
        except (Exception, SystemExit) as e:  # CRM fora do ar, login: o que já foi conferido fica
            erro = (str(e).splitlines() or [type(e).__name__])[0][:300]
            dizer(f"   evals: {erro}")
        with revisao._a()._banco() as db:
            db.execute("UPDATE evals SET fim = ?, cards = ?, nao_abriram = ?, erro = ? WHERE id = ?",
                       (agora(), feitos, json.dumps(nao_abriram, ensure_ascii=False), erro, rodada_n))
        x = painel(rodada_n)["ultima"]
        dizer(f"evals {rodada_n}: {feitos} card(s) conferido(s), acerto {x['acerto'] if x['acerto'] is not None else '-'}% · "
              + ", ".join(f"{q} {c}" for c, q in x["contas"].items()))
        return rodada_n
    finally:
        ANDAMENTO.update(rodando=False, etapa="")
        _UMA.release()


# ---------------- horário marcado ----------------

def horarios(texto=None):
    """["12:30", "19:00"]. Vem do config.yaml (texto ou lista; sem aspas o YAML lê 12:30 como 750 minutos) ou do .env.
    "não", "0" ou vazio = desligado."""
    texto = config.EVALS_HORARIOS if texto is None else texto
    partes = [f"{int(x) // 60:02d}:{int(x) % 60:02d}" if isinstance(x, int) and not isinstance(x, bool) and x else str(x)
              for x in (texto if isinstance(texto, list) else [texto])]
    lidos = re.findall(r"(?<!\d)([01]?\d|2[0-3])[:hH]([0-5]\d)(?!\d)", " ".join(partes))
    return sorted({f"{int(h):02d}:{m}" for h, m in lidos})


def _no_dia(marcado, dia):
    return datetime.combine(dia, datetime.strptime(marcado, "%H:%M").time())


def proxima(marcados, agora=None):
    agora = agora or datetime.now()
    return min((d for m in marcados for dias in (0, 1) if (d := _no_dia(m, agora.date() + timedelta(days=dias))) > agora), default=None)


def perdida(marcados, ultima, agora=None):
    """O horário que passou com o servidor desligado (nas últimas horas), ou None. ultima = início da última rodada."""
    agora = agora or datetime.now()
    passou = max((d for m in marcados for dias in (0, 1) if (d := _no_dia(m, agora.date() - timedelta(days=dias))) <= agora), default=None)
    return passou if passou and agora - passou <= timedelta(hours=ATRASO_MAXIMO) and (not ultima or ultima < passou) else None


_AGENDA, _CHAMADO = [], threading.Event()


def ligar_automatico(agendar=True):
    """Chamado pelo assistente ao ligar. Devolve os horários marcados ([] = só no botão "conferir agora" da administração)."""
    preparar()
    with revisao._a()._banco() as db:
        db.execute("UPDATE evals SET fim = inicio, erro = 'parou no meio: o servidor foi desligado' WHERE fim IS NULL")
    _AGENDA[:] = horarios() if agendar else []
    threading.Thread(target=_ciclo, daemon=True, name="evals").start()
    return list(_AGENDA)


def rodar_agora():
    """Botão da administração. False = já há uma rodada em andamento."""
    if ANDAMENTO["rodando"] or _CHAMADO.is_set():
        return False
    _CHAMADO.set()
    return True


def _ciclo():
    def rodar(origem):
        try:
            rodada(origem, dizer=lambda t: print(f"{datetime.now():%H:%M:%S} · {t.strip()}"))
        except BaseException as e:  # os evals nunca derrubam o servidor
            print(f"{datetime.now():%H:%M:%S} · evals falharam: {str(e)[:200] or type(e).__name__}")

    ultima = _consultar("SELECT MAX(inicio) i FROM evals WHERE origem LIKE 'horário%'")[0]["i"]
    atrasada = perdida(_AGENDA, datetime.strptime(ultima, "%Y-%m-%d %H:%M:%S") if ultima else None)
    if atrasada and not _CHAMADO.wait(120):  # deixa o servidor subir primeiro
        rodar(f"horário {atrasada:%H:%M}, atrasado")
    while True:
        marcada = proxima(_AGENDA)
        falta = (marcada - datetime.now()).total_seconds() if marcada else 3600
        if _CHAMADO.wait(max(1, min(falta, 600))):
            rodar("pedido na administração")
            _CHAMADO.clear()
        elif marcada and datetime.now() >= marcada:
            rodar(f"horário {marcada:%H:%M}")


# ---------------- resultado para a administração ----------------

def painel(rodada=None, limite=300):
    """Tudo da tela /admin#evals. rodada = número → campos e erros só dela; None → da versão atual das regras (todas as rodadas)."""
    contas = {}
    for x in _consultar("SELECT rodada, regras, campo, MAX(rotulo) rotulo, classe, COUNT(*) q FROM evals_campos WHERE campo <> ? "
                        "GROUP BY rodada, regras, campo, classe", CARD):
        contas.setdefault(x["rodada"], []).append(x)
    soma = lambda linhas: dict(sum((Counter({x["classe"]: x["q"]}) for x in linhas), Counter()))
    placar = lambda linhas: {"contas": (c := soma(linhas)), "acerto": acerto(c)}
    rodadas = [{**r, "fixos_erros": json.loads(r["fixos_erros"] or "[]"), "nao_abriram": json.loads(r["nao_abriram"] or "[]"),
                **placar(contas.get(r["id"], []))} for r in _consultar("SELECT * FROM evals ORDER BY id DESC LIMIT 60")]
    todas = [x for linhas in contas.values() for x in linhas]
    cards = {(x["regras"]): x["q"] for x in _consultar("SELECT regras, COUNT(*) q FROM evals_campos WHERE campo = ? GROUP BY regras", CARD)}
    versoes = sorted(cards, key=lambda v: (v == arbitro.VERSAO, v != ANTIGA, v[6:] + v[3:5] + v[:2]), reverse=True)  # a de hoje, depois da mais nova para a mais velha
    por_versao = [{"regras": v, "atual": v == arbitro.VERSAO, "cards": cards[v], **placar([x for x in todas if x["regras"] == v])} for v in versoes]

    escolhidas = contas.get(rodada, []) if rodada else [x for x in todas if x["regras"] == (versoes[0] if versoes else "")]
    campos = {}
    for x in escolhidas:
        campos.setdefault(x["campo"], []).append(x)
    por_campo = [{"campo": c, "rotulo": linhas[0]["rotulo"], **placar(linhas)} for c, linhas in campos.items()]
    por_campo.sort(key=lambda c: (c["acerto"] is None, c["acerto"] or 0, -sum(c["contas"].get(e, 0) for e in ERROS), c["rotulo"]))
    onde, valor = ("rodada = ?", rodada) if rodada else ("regras = ?", versoes[0] if versoes else "")
    erros = _consultar(f"SELECT rodada, codigo, placa, analisado, campo, rotulo, classe, status, antes, robo, certo, fonte, nota, no_botao, juiz, regras "
                       f"FROM evals_campos WHERE {onde} AND classe IN (?,?,?,?,?) ORDER BY classe = ?, no_botao DESC, id DESC LIMIT ?",
                       valor, *ERROS, DIFERE, NAO_ACHOU, NAO_ACHOU, limite)
    ultima = next((r for r in rodadas if r["id"] == rodada), None) if rodada else next((r for r in rodadas if r["cards"]), rodadas[0] if rodadas else None)
    marcada = proxima(_AGENDA)
    return {"horarios": list(_AGENDA), "proxima": f"{marcada:%d/%m %H:%M}" if marcada else None, "andamento": dict(ANDAMENTO),
            "regras": arbitro.VERSAO, "rodadas": rodadas, "ultima": ultima, "versoes": por_versao, "campos": por_campo, "erros": erros,
            "faltam": len(candidatos()), "alertas": alertas(rodadas)}


def alertas(rodadas=None):
    """O que precisa de gente agora: caso fixo quebrado, ou valor inventado que estava no "Preencher tudo" (na última rodada)."""
    ultima = (rodadas or _consultar("SELECT * FROM evals ORDER BY id DESC LIMIT 1") or [None])[0]
    if not ultima:
        return []
    quebrados = ultima["fixos_erros"] if isinstance(ultima["fixos_erros"], list) else json.loads(ultima["fixos_erros"] or "[]")
    inventou = _consultar("SELECT placa, codigo, rotulo, robo, certo FROM evals_campos WHERE rodada = ? AND classe = ? AND no_botao = 1",
                          ultima["id"], INVENTOU)
    return [f"Um erro antigo voltou: {q}" for q in quebrados] + [
        f"{x['placa'] or x['codigo']}: o robô inventou {x['rotulo']} no \"Preencher tudo\" (pôs {x['robo']}, o certo é {x['certo']})" for x in inventou]


def main():
    ap = argparse.ArgumentParser(description="Confere agora se o robô acertou. Só leitura no CRM, sem IA.")
    ap.add_argument("--empresa", help="empresa (padrao/empresas/SLUG); sem ela, a do .env")
    ap.add_argument("--limite", type=int, default=POR_RODADA, help=f"máximo de cards (padrão {POR_RODADA})")
    ap.add_argument("--dias", type=int, default=DIAS, help=f"só cards analisados nos últimos N dias (padrão {DIAS})")
    ap.add_argument("--cards", default="", help="só estes códigos ou placas, separados por vírgula (confere de novo)")
    ap.add_argument("--so-fixos", action="store_true", help="só os casos fixos, sem abrir o CRM")
    args = ap.parse_args()
    a = revisao._a()
    a.carregar_indice()
    a.preparar_banco()
    revisao.preparar()
    preparar()
    n = rodada("terminal", args.limite, args.dias, tuple(filter(None, args.cards.split(","))), args.so_fixos)
    x = painel(n)
    print(f"\n{'campo':28}{'acerto':>8}" + "".join(f"{c:>21}" for c in CLASSES))
    for c in x["campos"]:
        print(f"{c['rotulo'][:27]:28}{'-' if c['acerto'] is None else str(c['acerto']) + '%':>8}" + "".join(f"{c['contas'].get(k, 0) or '':>21}" for k in CLASSES))
    for e in x["erros"]:
        print(f"  {e['classe']}: {e['placa'] or e['codigo']} · {e['rotulo']}: antes '{e['antes']}', robô '{e['robo']}', certo '{e['certo']}'"
              + (" · estava no Preencher tudo" if e["no_botao"] and e["classe"] == INVENTOU else ""))
    for t in x["alertas"]:
        print("ATENÇÃO:", t)


if __name__ == "__main__":
    main()
