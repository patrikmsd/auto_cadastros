"""Carregador de regras por empresa: lê os CSV, trava dado errado e monta o texto do prompt.

Uso:
  python -I padrao/carregador.py <pasta empresas> <slug>              confere a empresa e mostra o relatório
  python -I padrao/carregador.py <pasta empresas> <slug> --prompt     imprime o texto que vai no prompt da IA
  python -I padrao/carregador.py <pasta empresas> <slug> --db <arq>   grava o banco em arquivo (depuração)

Sai com código 1 quando a empresa NÃO pode subir: bloco obrigatório faltando, linha recusada pelas
travas ou calendário de vencimento vencido. É de propósito: melhor o robô não subir do que subir
conferindo card com regra pela metade.

O CSV é a fonte da verdade; o banco é cópia de trabalho, montado em memória a cada carga (<1 s) e
jogado fora no fim. Nada aqui grava de volta no CSV.

Cada empresa tem os dados dela: nenhum bloco é lido da pasta de outra empresa. `partir_de:` no
config.yaml só diz de qual empresa o formulário sai pré-preenchido e com quem comparar no relatório.
"""
import csv
import json
import re
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

SEGMENTOS = ("LEVES_PICKUPS", "MOTOS", "CAMINHOES", "IMPLEMENTOS")
REGIONAIS = ("DENTRO", "FORA", "PERNAMBUCO", "SP FORA", "SP2 FORA", "RIBEIRÃO PRETO", "CAMINHÕES")

# bloco -> (arquivo, obrigatório, CREATE TABLE com as travas, colunas numéricas, colunas inteiras)
ESQUEMA = {
    "aceitacao": ("regras/aceitacao.csv", True, f"""
        CREATE TABLE aceitacao (
          empresa_slug TEXT NOT NULL,
          segmento TEXT NOT NULL CHECK (segmento IN {SEGMENTOS}),
          fabricante TEXT NOT NULL CHECK (fabricante <> ''),
          modelo TEXT NOT NULL CHECK (modelo <> ''),
          ano_de INTEGER, ano_ate INTEGER,
          tabela_aceitacao TEXT NOT NULL CHECK (tabela_aceitacao <> ''),
          cota_tipo TEXT NOT NULL CHECK (cota_tipo IN ('PCT','FIXO_RS','VERIFICAR_TABELA_PRECO')),
          cota_valor REAL CHECK (cota_valor IS NULL OR cota_valor > 0),
          taxa_risco_mes REAL, observacoes TEXT, atualizado_em TEXT, fonte TEXT, pagina_origem TEXT,
          CHECK (ano_de IS NULL OR ano_ate IS NULL OR ano_de <= ano_ate),
          CHECK (ano_de IS NULL OR (ano_de BETWEEN 1950 AND 2100)),
          CHECK (cota_tipo <> 'PCT' OR cota_valor IS NULL OR cota_valor < 1),
          UNIQUE (empresa_slug, segmento, fabricante, modelo, ano_de)
        )""", ("cota_valor", "taxa_risco_mes"), ("ano_de", "ano_ate")),

    "precos": ("regras/precos.csv", True, """
        CREATE TABLE precos (
          empresa_slug TEXT NOT NULL, regional TEXT NOT NULL CHECK (regional <> ''),
          categoria TEXT NOT NULL CHECK (categoria <> ''), tabela TEXT,
          base_faixa TEXT NOT NULL CHECK (base_faixa IN ('VALOR','CILINDRADA')),
          faixa_de REAL, faixa_ate REAL,
          ouro REAL CHECK (ouro IS NULL OR ouro > 0),
          prata REAL CHECK (prata IS NULL OR prata > 0),
          bronze REAL CHECK (bronze IS NULL OR bronze > 0),
          entrada_minima_rs REAL, entrada_minima_com_rastreador_rs REAL,
          atualizado_em TEXT, fonte TEXT, aba_origem TEXT,
          CHECK (faixa_de IS NULL OR faixa_ate IS NULL OR faixa_de <= faixa_ate),
          CHECK (ouro IS NULL OR prata IS NULL OR ouro >= prata),
          CHECK (prata IS NULL OR bronze IS NULL OR prata >= bronze)
        )""", ("faixa_de", "faixa_ate", "ouro", "prata", "bronze",
               "entrada_minima_rs", "entrada_minima_com_rastreador_rs"), ()),

    "cotas": ("regras/cotas.csv", True, """
        CREATE TABLE cotas (
          empresa_slug TEXT NOT NULL, regional TEXT NOT NULL, categoria TEXT NOT NULL, tabela TEXT,
          base_faixa TEXT NOT NULL CHECK (base_faixa IN ('VALOR','CILINDRADA')),
          faixa_de REAL, faixa_ate REAL, grupo TEXT, coluna TEXT,
          cota_tipo TEXT NOT NULL CHECK (cota_tipo IN ('PCT','FIXO_RS')),
          cota_valor REAL NOT NULL CHECK (cota_valor > 0),
          atualizado_em TEXT, fonte TEXT, aba_origem TEXT,
          CHECK (faixa_de IS NULL OR faixa_ate IS NULL OR faixa_de <= faixa_ate),
          CHECK (cota_tipo <> 'PCT' OR cota_valor < 1)
        )""", ("faixa_de", "faixa_ate", "cota_valor"), ()),

    "tabelas_crm": ("regras/tabelas_crm.csv", True, """
        CREATE TABLE tabelas_crm (
          empresa_slug TEXT NOT NULL,
          regional TEXT NOT NULL CHECK (regional <> ''),
          -- código de 2 dígitos ("01 - LEVES (4%)") quando a empresa numera as tabelas no CRM; a VALLE não
          -- numera ("LEVES (4%)"): vazio, e o robô compara pelo nome + % (robo/decidir_tabela.py)
          codigo TEXT NOT NULL CHECK (codigo = '' OR (length(codigo) = 2 AND codigo GLOB '[0-9][0-9]')),
          nome TEXT NOT NULL CHECK (nome <> ''),
          cota_pct REAL CHECK (cota_pct IS NULL OR (cota_pct > 0 AND cota_pct < 1)),
          cota_obs TEXT, variacao TEXT, situacao TEXT,
          UNIQUE (empresa_slug, regional, codigo, nome, cota_pct, variacao)
        )""", ("cota_pct",), ()),

    "regional": ("regras/regional.csv", True, """
        CREATE TABLE regional (
          empresa_slug TEXT NOT NULL,
          nivel TEXT NOT NULL CHECK (nivel IN ('CIDADE','ESTADO')),
          uf TEXT NOT NULL CHECK (length(uf) = 2),
          cidade TEXT, regra TEXT NOT NULL CHECK (regra <> ''),
          acrescimo_cota_pct REAL, observacao TEXT,
          CHECK (nivel <> 'CIDADE' OR cidade <> ''),
          UNIQUE (empresa_slug, nivel, uf, cidade)
        )""", ("acrescimo_cota_pct",), ()),

    "vencimentos": ("regras/vencimentos.csv", True, """
        CREATE TABLE vencimentos (
          empresa_slug TEXT NOT NULL,
          liberado_desde TEXT NOT NULL CHECK (liberado_desde GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
          vencimento TEXT NOT NULL CHECK (vencimento GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
          dia TEXT NOT NULL CHECK (dia IN ('10','25')),
          excecao TEXT NOT NULL CHECK (excecao IN ('','ANTECIPACAO')),
          observacao TEXT, fonte TEXT,
          CHECK (vencimento > liberado_desde),
          UNIQUE (empresa_slug, liberado_desde, dia, excecao)
        )""", (), ()),

    # Opcional desde 16/12/2026: a ordem aceitação → regional → tabela/cota está escrita uma vez só nas
    # instruções do prompt (robo/decidir_tabela.py) e os dados saem dos outros blocos. Este arquivo fica
    # para o que for regra própria de uma empresa e não couber em nenhum outro (a ANCORE mantém o dela).
    "escolha_tabela": ("regras/escolha_tabela.csv", False, """
        CREATE TABLE escolha_tabela (
          empresa_slug TEXT NOT NULL, ordem INTEGER NOT NULL CHECK (ordem > 0),
          criterio TEXT NOT NULL CHECK (criterio <> ''), condicao TEXT NOT NULL CHECK (condicao <> ''),
          tabela_ou_acao TEXT NOT NULL CHECK (tabela_ou_acao <> ''), fonte TEXT,
          UNIQUE (empresa_slug, ordem, condicao)
        )""", (), ("ordem",)),

    "ajustes": ("regras/ajustes.csv", True, """
        CREATE TABLE ajustes (
          empresa_slug TEXT NOT NULL, id TEXT NOT NULL, fonte TEXT,
          a_quem_vale TEXT NOT NULL CHECK (a_quem_vale <> ''),
          campo TEXT NOT NULL CHECK (campo <> ''),
          operacao TEXT NOT NULL CHECK (operacao IN
            ('somar','subtrair','substituir','minimo','maximo','incluir','exigir','percentual')),
          valor TEXT, inicio TEXT, fim TEXT, status TEXT NOT NULL CHECK (status <> ''), observacao TEXT,
          UNIQUE (empresa_slug, id)
        )""", (), ()),

    "excecoes": ("regras/excecoes.csv", True, """
        CREATE TABLE excecoes (
          empresa_slug TEXT NOT NULL, caso TEXT NOT NULL CHECK (caso <> ''), conflito TEXT,
          decisao TEXT NOT NULL CHECK (decisao <> ''), fonte TEXT, decidido_em TEXT,
          UNIQUE (empresa_slug, caso)
        )""", (), ()),

    "coberturas": ("regras/coberturas.csv", False, """
        CREATE TABLE coberturas (
          empresa_slug TEXT NOT NULL, plano TEXT NOT NULL CHECK (plano <> ''),
          cobertura TEXT NOT NULL CHECK (cobertura <> ''),
          incluida TEXT NOT NULL CHECK (incluida IN ('SIM','NAO','SIM','NÃO')),
          limite TEXT, observacao TEXT,
          UNIQUE (empresa_slug, plano, cobertura)
        )""", (), ()),
}


# Blocos que a IA precisa LER para escolher a tabela. Preço e cota ficam de fora de propósito:
# o robô confere mensalidade e cota em código, comparando número com número, e mandar as 1.108 linhas
# no prompt custaria 21 mil tokens por card sem a IA precisar delas para decidir nada.
NO_PROMPT = ("aceitacao", "tabelas_crm", "regional", "escolha_tabela", "excecoes", "ajustes", "vencimentos")

# NENHUM bloco é herdado de outra empresa: cada empresa tem os dados dela, mesmo quando as tabelas
# "parecem iguais". Até 14/12/2026 a Valle apontava para os CSV da ANCORE (mesmas_regras_de +
# herdar_blocos); em 15/12/2026 ficou confirmado que os dados não são exatamente os mesmos. Dado
# emprestado faz o robô conferir o card de uma empresa com a tabela da outra sem ninguém ver, e o erro
# só aparece no cadastro errado. Agora `partir_de:` no config.yaml é só PONTO DE PARTIDA: o formulário
# já vem preenchido com as linhas da outra empresa para o gestor corrigir o que difere, e o que ele
# devolver vira arquivo próprio da empresa dele.

# Colunas que dizem de ONDE o dado veio, não o que ele vale: ficam fora do prompt e fora da comparação
# entre duas empresas (trocar a fonte não muda a regra).
COLUNAS_DE_CONTROLE = ("empresa_slug", "fonte", "aba_origem", "pagina_origem", "atualizado_em")


class Carga:
    """Resultado de uma carga: o banco pronto, os erros que impedem subir e os avisos."""

    def __init__(self, slug):
        self.slug, self.erros, self.avisos, self.contagem = slug, [], [], {}
        # Erros de completude: a empresa está incompleta (falta calendário novo, regional sem tabela),
        # mas o texto das regras sai inteiro assim mesmo. Continuam em erros (quem cadastra tem de
        # resolver), e ficam marcados aqui porque a planilha antiga tem os mesmos furos sem avisar:
        # recusar o CSV por causa deles deixaria o robô lendo a mesma falha de uma cópia mais velha.
        self.completude = []
        # partir_de: empresa que serviu de ponto de partida (só para comparar e pré-preencher formulário).
        # diferencas: bloco -> (linhas só desta empresa, linhas só da outra, total daqui).
        self.config, self.partir_de, self.diferencas = {}, None, {}
        # sem_dados: blocos que a empresa declarou VAZIOS DE PROPÓSITO no config.yaml. Sem isso, "arquivo
        # vazio" e "ninguém preencheu" são a mesma coisa para o carregador, e uma empresa que de fato não
        # tem nenhum ajuste combinado nunca conseguiria subir. Declarado, vira aviso em vez de erro e
        # entra no prompt como "nenhuma regra deste tipo", para a IA não achar que o dado sumiu.
        self.sem_dados = ()
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")

    def ok(self):
        return not self.erros


def numero(t):
    t = (t or "").strip().replace("R$", "").replace("%", "").strip()
    if not t:
        return None
    t = t.replace(".", "").replace(",", ".") if re.search(r",\d{1,2}$", t) else t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return t  # deixa o CHECK recusar, com o valor original no aviso


def inteiro(t):
    t = (t or "").strip()
    return int(t) if re.match(r"^-?\d+$", t) else (None if not t else t)


def carregar_bloco(carga, pasta, bloco):
    arquivo, obrigatorio, sql, reais, inteiros = ESQUEMA[bloco]
    caminho = pasta / arquivo
    carga.con.execute(sql)
    declarado_vazio = bloco in carga.sem_dados
    if not caminho.exists():
        if declarado_vazio:
            carga.avisos.append(f"{bloco}: sem nenhuma linha, declarado em sem_dados no config.yaml. "
                                f"A IA recebe isso escrito: ela não vai inventar regra nem achar que faltou.")
            return
        if not obrigatorio:
            carga.avisos.append(f"{bloco}: sem o arquivo {arquivo} (bloco opcional)")
            return
        dica = (f" (partir_de: {carga.partir_de} não empresta dado nenhum: o arquivo tem de existir "
                f"dentro de empresas/{carga.slug})" if carga.partir_de else "")
        carga.erros.append(f"{bloco}: falta o arquivo {arquivo}{dica}")
        return
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        linhas = list(csv.DictReader(f))
    if not linhas:
        if declarado_vazio:
            carga.avisos.append(f"{bloco}: sem nenhuma linha, declarado em sem_dados no config.yaml. "
                                f"A IA recebe isso escrito: ela não vai inventar regra nem achar que faltou.")
            return
        (carga.erros if obrigatorio else carga.avisos).append(f"{bloco}: {arquivo} está vazio")
        return
    if declarado_vazio:  # arquivo com linha contraria o que o config.yaml jura: um dos dois está errado
        carga.erros.append(f"{bloco}: o config.yaml declara este bloco em sem_dados, mas {arquivo} tem "
                           f"{len(linhas)} linha(s). Tire o bloco de sem_dados ou esvazie o arquivo.")
        return

    colunas = [c.strip() for c in linhas[0]]
    esperadas = [d[1] for d in carga.con.execute(f"PRAGMA table_info({bloco})")]
    if faltam := [c for c in esperadas if c not in colunas]:
        carga.erros.append(f"{bloco}: faltam as colunas {', '.join(faltam)} em {arquivo}")
        return
    if sobram := [c for c in colunas if c and c not in esperadas]:
        carga.avisos.append(f"{bloco}: colunas que o robô não usa e serão ignoradas: {', '.join(sobram)}")

    aceitas = 0
    sql_ins = f"INSERT INTO {bloco} ({','.join(esperadas)}) VALUES ({','.join('?' * len(esperadas))})"
    for i, linha in enumerate(linhas, 2):  # 2 = número da linha no arquivo, contando o cabeçalho
        valores = []
        for c in esperadas:
            v = (linha.get(c) or "").strip()
            valores.append(numero(v) if c in reais else inteiro(v) if c in inteiros else v)
        try:
            carga.con.execute(sql_ins, valores)
            aceitas += 1
        except (sqlite3.IntegrityError, sqlite3.InterfaceError) as e:
            ident = " · ".join(str(linha.get(c, "")) for c in list(linha)[1:4])
            carga.erros.append(f"{arquivo} linha {i} recusada ({e}): {ident}")
    carga.contagem[bloco] = aceitas


def falta_dado(carga, texto):
    """Erro de empresa incompleta: entra em erros (não pode subir empresa nova assim) e fica marcado
    como completude, para o robô poder distinguir isto de linha torta que estraga o texto das regras."""
    carga.erros.append(texto)
    carga.completude.append(texto)


def conferir_entre_blocos(carga, hoje):
    """As travas pegam linha errada. Estas conferências pegam empresa incompleta: o furo de verdade."""
    con = carga.con

    venc = con.execute("SELECT max(liberado_desde) a, min(liberado_desde) b FROM vencimentos").fetchone()
    if venc["a"]:
        if venc["a"] < hoje.isoformat():
            falta_dado(carga, f"vencimentos: o calendário terminou em {venc['a']} e hoje é {hoje}. "
                              "Cadastro novo cai na dedução automática do robô, sem conferência real.")
        elif (date.fromisoformat(venc["a"]) - hoje).days < 45:
            carga.avisos.append(f"vencimentos: o calendário termina em {venc['a']}, "
                                f"faltam {(date.fromisoformat(venc['a']) - hoje).days} dias. Peça o próximo.")

    sem_cota = con.execute("""SELECT regional, codigo, nome FROM tabelas_crm
                              WHERE cota_pct IS NULL AND (cota_obs IS NULL OR cota_obs = '')""").fetchall()
    if sem_cota:
        quais = ", ".join(sorted({f"{r['codigo']} {r['nome']}" for r in sem_cota}))
        carga.avisos.append(f"tabelas_crm: {len(sem_cota)} linha(s) sem cota nenhuma ({quais}). "
                            "Ou a cota vem da tabela de preço e isso precisa estar escrito em cota_obs, "
                            "ou ninguém preencheu. Hoje a IA recebe esse campo em branco igual.")

    parciais = con.execute("SELECT count(*) n FROM tabelas_crm WHERE situacao LIKE '%PARCIAL%'"
                           " OR situacao LIKE '%confirmar%'").fetchone()["n"]
    if parciais:
        carga.avisos.append(f"tabelas_crm: {parciais} linhas marcadas como lista parcial ou a confirmar. "
                            "A IA escolhe uma tabela que ninguém conferiu até alguém fechar a lista.")

    if not con.execute("SELECT 1 FROM regional WHERE regra = 'DENTRO' LIMIT 1").fetchone():
        falta_dado(carga, "regional: nenhuma cidade marcada como DENTRO. Toda cotação cai como FORA.")

    com_tabela = {r["regional"] for r in con.execute("SELECT DISTINCT regional FROM tabelas_crm")}
    for reg in com_tabela:
        if reg not in REGIONAIS:
            carga.avisos.append(f"tabelas_crm: regional '{reg}' não é uma das conhecidas pelo robô")
    # Regional que aparece na lista de cidades mas não tem nenhuma tabela: card dessa cidade cai sem
    # tabela para escolher. É o furo mais caro, porque o robô não reclama, só erra.
    regras = [r["regra"] for r in con.execute("SELECT DISTINCT regra FROM regional")]
    for reg in REGIONAIS:
        if reg in com_tabela:
            continue
        cidades = con.execute("SELECT count(*) n FROM regional WHERE regra LIKE ?", (f"%{reg}%",)).fetchone()["n"]
        if cidades and any(reg in r for r in regras):
            falta_dado(carga, f"tabelas_crm: a regional '{reg}' vale para {cidades} cidade(s) em "
                              "regional.csv e não tem NENHUMA tabela do CRM cadastrada.")

    sem_preco = con.execute("""SELECT count(DISTINCT a.segmento) n FROM aceitacao a
                               WHERE NOT EXISTS (SELECT 1 FROM precos p WHERE p.categoria LIKE
                               '%' || replace(a.segmento,'_','%') || '%')""").fetchone()["n"]
    if sem_preco:
        carga.avisos.append(f"{sem_preco} segmento(s) da aceitação sem nenhuma faixa de preço correspondente")

    pendentes = con.execute("SELECT count(*) n FROM ajustes WHERE status LIKE 'A CONFIRMAR%'").fetchone()["n"]
    if pendentes:
        carga.avisos.append(f"ajustes: {pendentes} ajustes ainda 'a confirmar'. O robô aplica assim mesmo.")


def ler_config(carga, pasta):
    """Lê o config.yaml e devolve a pasta da empresa usada como ponto de partida (`partir_de`), se houver.

    Ponto de partida NÃO é herança: nenhum dado é lido da outra empresa na hora de carregar. Serve para
    o formulário já vir preenchido com as linhas dela e para o relatório mostrar o que difere.
    """
    arquivo = pasta / "config.yaml"
    if not arquivo.exists():
        carga.erros.append(f"{carga.slug}: falta o config.yaml (nome exato no CRM, funil, tags, analistas)")
        return None
    try:
        import yaml
        carga.config = yaml.safe_load(arquivo.read_text(encoding="utf-8")) or {}
    except Exception as e:  # arquivo torto é erro de subida, não exceção solta na cara do usuário
        carga.erros.append(f"config.yaml não pôde ser lido: {e}")
        return None

    empresa = carga.config.get("empresa") or {}
    if not str(empresa.get("nome", "")).strip():
        carga.erros.append("config.yaml: empresa.nome vazio. É o texto exato clicado na tela "
                           "'selecione a empresa' do CRM; sem ele o robô não entra na empresa certa.")
    elif any("A CONFIRMAR" in l.upper() for l in arquivo.read_text(encoding="utf-8").splitlines()
             if re.match(r"\s*nome\s*:", l)):
        carga.avisos.append(f"config.yaml: empresa.nome ainda está marcado como a confirmar "
                            f"({empresa.get('nome')}). Precisa ser copiado letra por letra da tela do CRM.")
    if str(empresa.get("slug", "")) != carga.slug:
        carga.erros.append(f"config.yaml: empresa.slug é '{empresa.get('slug')}' e a pasta é '{carga.slug}'")

    regras = carga.config.get("regras") or {}
    # Blocos que a empresa diz não ter, de propósito. É declaração, não esquecimento: fica escrito no
    # config.yaml, sai no relatório e vai no prompt. Nome errado aqui seria silêncio perigoso, então é erro.
    pedidos = regras.get("sem_dados") or carga.config.get("sem_dados") or []
    pedidos = [pedidos] if isinstance(pedidos, str) else list(pedidos)
    if desconhecidos := [b for b in pedidos if b not in ESQUEMA]:
        carga.erros.append(f"config.yaml: sem_dados cita bloco que não existe: {', '.join(desconhecidos)}. "
                           f"Os blocos são: {', '.join(ESQUEMA)}")
    carga.sem_dados = tuple(b for b in pedidos if b in ESQUEMA)

    # `partir_de` vale na raiz ou dentro de regras. As chaves antigas de herança continuam sendo lidas
    # para um config.yaml velho não passar em silêncio, mas viram ponto de partida e um aviso.
    legado = [k for k in ("mesmas_regras_de", "herdar_blocos")
              if regras.get(k) is not None or carga.config.get(k) is not None]
    partir = (regras.get("partir_de") or carga.config.get("partir_de")
              or regras.get("mesmas_regras_de") or carga.config.get("mesmas_regras_de"))
    if legado:
        carga.avisos.append(
            f"config.yaml: {' e '.join(legado)} não valem mais — cada empresa tem os dados dela. "
            f"Está sendo lido como 'partir_de: {partir}', que só pré-preenche o formulário e mostra a "
            "diferença; nenhum dado é lido da outra empresa. Troque a chave no arquivo.")
    if partir:
        carga.partir_de = str(partir)
        origem = pasta.parent / carga.partir_de
        if not origem.is_dir():
            carga.erros.append(f"config.yaml: partir_de aponta para '{partir}', que não existe")
            return None
        return origem
    return None


def _cabecalho(caminho):
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        return [c.strip() for c in next(csv.reader(f), [])]


def comparar_com(carga, pasta, origem):
    """Conta, bloco a bloco, o que difere da empresa usada como ponto de partida.

    É o que mantém a diferença à vista: bloco igual linha por linha ou é confirmação de que é mesmo
    igual, ou é sinal de que ninguém revisou a cópia — e cópia não revisada é o jeito mais fácil de
    conferir o card de uma empresa com a tabela da outra.
    """
    for bloco, (arquivo, *_) in ESQUEMA.items():
        meu, dela = pasta / arquivo, origem / arquivo
        if not (meu.exists() and dela.exists()):
            continue
        try:
            la = _cabecalho(dela)
            colunas = [c for c in _cabecalho(meu) if c and c not in COLUNAS_DE_CONTROLE and c in la]
            linhas = {}
            for nome, caminho in (("meu", meu), ("dela", dela)):
                with caminho.open(encoding="utf-8-sig", newline="") as f:
                    linhas[nome] = {tuple((l.get(c) or "").strip() for c in colunas) for l in csv.DictReader(f)}
        except Exception as e:  # arquivo torto já é erro em outro lugar; aqui só não dá para comparar
            carga.avisos.append(f"{bloco}: não deu para comparar com {carga.partir_de}: {e}")
            continue
        so_meu, so_dela = linhas["meu"] - linhas["dela"], linhas["dela"] - linhas["meu"]
        carga.diferencas[bloco] = (len(so_meu), len(so_dela), len(linhas["meu"]))
        if not so_meu and not so_dela:
            carga.avisos.append(
                f"{bloco}: as {len(linhas['meu'])} linhas são iguais às de {carga.partir_de}, linha por "
                "linha. Confirme com o gestor que é mesmo igual, e não cópia que ninguém revisou.")


def carregar(pasta_empresas, slug, hoje=None):
    pasta = Path(pasta_empresas) / slug
    carga = Carga(slug)
    if not pasta.is_dir():
        carga.erros.append(f"não existe a pasta empresas/{slug}")
        return carga
    origem = ler_config(carga, pasta)
    for bloco in ESQUEMA:
        carregar_bloco(carga, pasta, bloco)
    if origem:
        comparar_com(carga, pasta, origem)
    if carga.contagem.get("vencimentos") and carga.contagem.get("tabelas_crm"):
        conferir_entre_blocos(carga, hoje or date.today())
    carga.con.commit()
    return carga


def texto_do_prompt(carga, blocos=None):
    """Formato compacto, o mesmo custo do TXT que a produção manda hoje: sem Markdown e sem alinhar."""
    cabecalho = (f"# REGRAS DA EMPRESA {carga.slug.upper()} · carregado de CSV em {date.today():%d/%m/%Y}"
                 f"\n# Só valem para esta empresa: cada empresa tem os dados dela.")
    partes = [cabecalho]
    for bloco in (blocos if blocos is not None else carga.contagem):
        if bloco in carga.sem_dados and bloco not in carga.contagem:
            # Escrito em vez de omitido: bloco que some do prompt faz a IA completar com o que ela acha
            # que costuma existir. Dizer "não tem" é mais barato e mais seguro do que deixar o buraco.
            partes.append(f"\n## {bloco.upper()} (0 linhas)\n"
                          f"# Esta empresa não tem nenhuma regra deste tipo. Não é dado faltando: foi "
                          f"declarado assim. Não suponha regra nenhuma aqui.")
            continue
        if bloco not in carga.contagem:
            continue
        colunas = [d[1] for d in carga.con.execute(f"PRAGMA table_info({bloco})")
                   if d[1] not in COLUNAS_DE_CONTROLE]
        partes.append(f"\n## {bloco.upper()} ({carga.contagem[bloco]} linhas)\n{';'.join(colunas)}")
        for linha in carga.con.execute(f"SELECT {','.join(colunas)} FROM {bloco}"):
            partes.append(";".join("" if v is None else str(v) for v in linha))
    return "\n".join(partes)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    pasta_empresas, slug = sys.argv[1], sys.argv[2]
    opcoes = sys.argv[3:]

    t0 = time.time()
    carga = carregar(pasta_empresas, slug)
    ms = (time.time() - t0) * 1000

    if "--prompt" in opcoes:
        if not carga.ok():
            raise SystemExit(f"{slug} não pode subir; rode sem --prompt para ver o motivo.")
        print(texto_do_prompt(carga, NO_PROMPT))
        return
    if "--db" in opcoes:
        destino = opcoes[opcoes.index("--db") + 1]
        with sqlite3.connect(destino) as fora:
            carga.con.backup(fora)
        print(f"banco gravado em {destino}")

    nome_crm = (carga.config.get("empresa") or {}).get("nome", "?")
    print(f"EMPRESA {slug} · \"{nome_crm}\" no CRM · carregada em {ms:.0f} ms")
    if carga.partir_de:
        print(f"  ponto de partida: {carga.partir_de} (só para comparar; os dados abaixo são próprios "
              f"de {slug})")
    for bloco, (arquivo, obrigatorio, *_) in ESQUEMA.items():
        n = carga.contagem.get(bloco)
        marca = "ok  " if n else ("vazio" if bloco in carga.sem_dados
                                  else ("FALTA" if obrigatorio else "-   "))
        if not n and bloco in carga.sem_dados:
            arquivo = "nenhuma regra deste tipo (declarado em sem_dados)"
        dif = ""
        if bloco in carga.diferencas:
            so_meu, so_dela, _ = carga.diferencas[bloco]
            dif = (f"  · igual a {carga.partir_de}" if not so_meu and not so_dela else
                   f"  · difere de {carga.partir_de}: {so_meu} só aqui, {so_dela} só lá")
        print(f"  [{marca}] {bloco:<16} {('%d linhas' % n) if n else arquivo}{dif}")
    print(f"\nTotal de linhas de regra: {sum(carga.contagem.values())}")
    if carga.contagem:
        no_prompt = texto_do_prompt(carga, NO_PROMPT)
        tudo = texto_do_prompt(carga)
        print(f"Texto que vai no prompt: {len(no_prompt)} caracteres (~{len(no_prompt) // 4} tokens por card)")
        print(f"  (mandar TUDO, inclusive preço e cota, seria {len(tudo)} caracteres "
              f"/ ~{len(tudo) // 4} tokens: {len(tudo) / max(len(no_prompt), 1):.1f}x)")
    for a in carga.avisos:
        print(f"AVISO: {a}")
    for e in carga.erros[:20]:
        print(f"ERRO: {e}")
    if len(carga.erros) > 20:
        print(f"... e mais {len(carga.erros) - 20} erros")
    print(f"\n{'PODE SUBIR' if carga.ok() else 'NAO PODE SUBIR'}: "
          f"{len(carga.erros)} erro(s), {len(carga.avisos)} aviso(s)")
    sys.exit(0 if carga.ok() else 1)


if __name__ == "__main__":
    main()
