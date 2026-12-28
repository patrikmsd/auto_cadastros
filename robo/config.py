"""Configuração do robô: lê o .env da raiz e monta URLs e pastas.

UM SERVIDOR POR EMPRESA (16/12/2026): `python -m robo.assistente --empresa valle` (ou `ROBO_EMPRESA=valle`) faz
este processo inteiro ser da Valle: nome clicado no CRM, funil, tags, analistas, porta, cor/rótulo do visual e a
pasta de saída vêm de `padrao/empresas/<slug>/config.yaml`, e as regras só podem vir dos CSV dela
(regras_fonte=padrao). O `.env` continua dando login, senha e chaves de API, iguais para todas.
Sem --empresa, nada muda: vale o `.env` e os valores fixos abaixo (é como a produção roda hoje).
"""
import os
import sys
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTA_EMPRESAS = RAIZ / "padrao" / "empresas"


def _empresa_pedida():
    """--empresa SLUG na linha de comando (lido aqui porque todo módulo lê config na importação) ou ROBO_EMPRESA."""
    for i, arg in enumerate(sys.argv):
        if arg == "--empresa" and i + 1 < len(sys.argv):
            return sys.argv[i + 1].strip().lower()
        if arg.startswith("--empresa="):
            return arg.split("=", 1)[1].strip().lower()
    return os.environ.get("ROBO_EMPRESA", "").strip().lower()


def _config_da_empresa(slug):
    import yaml

    arquivo = PASTA_EMPRESAS / slug / "config.yaml"
    if not arquivo.exists():
        existem = sorted(p.name for p in PASTA_EMPRESAS.iterdir() if (p / "config.yaml").exists() and not p.name.startswith("_"))
        raise SystemExit(f"--empresa {slug}: não existe {arquivo}. Empresas: {', '.join(existem)}")
    cfg = yaml.safe_load(arquivo.read_text(encoding="utf-8")) or {}
    if str((cfg.get("empresa") or {}).get("slug", "")) != slug:
        raise SystemExit(f"--empresa {slug}: o config.yaml diz slug '{(cfg.get('empresa') or {}).get('slug')}'")
    return cfg


def _ler_env():
    valores = {}
    arquivo = RAIZ / ".env"
    if arquivo.exists():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.strip().startswith("#"):
                chave, valor = linha.split("=", 1)
                valores[chave.strip().lower()] = valor.strip().strip('"').strip()
    return valores


ENV = _ler_env()

def _slug_do_env():
    """`empresa=` do .env que bate com o nome (ou apelido) de uma empresa cadastrada: o processo vira dela, com pasta
    própria. Sem isso, `empresa=VALLE...` no .env gravaria os resultados da Valle na pasta da ANCORE. Sem `empresa=`
    (como a produção roda hoje) devolve "" e nada muda."""
    import unicodedata

    def norm(t):
        return " ".join(unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().upper().split())

    if forcado := ENV.get("empresa_slug", "").strip().lower():
        return forcado
    alvo = norm(ENV.get("empresa", ""))
    if not alvo or not PASTA_EMPRESAS.is_dir():
        return ""
    import yaml

    for pasta in sorted(p for p in PASTA_EMPRESAS.iterdir() if (p / "config.yaml").exists() and not p.name.startswith("_")):
        try:
            emp = (yaml.safe_load((pasta / "config.yaml").read_text(encoding="utf-8")) or {}).get("empresa") or {}
        except Exception:
            continue
        if alvo in {norm(n) for n in [emp.get("nome", ""), *(emp.get("apelidos") or [])] if n}:
            return pasta.name
    return ""


EMPRESA_SLUG = _empresa_pedida() or _slug_do_env()  # "" = nem --empresa nem empresa conhecida no .env (como antes)
EMPRESA_CFG = _config_da_empresa(EMPRESA_SLUG) if EMPRESA_SLUG else {}
if EMPRESA_SLUG:
    ENV["empresa"] = str(EMPRESA_CFG["empresa"]["nome"])
    ENV["empresa_slug"] = EMPRESA_SLUG
    # Servidor de uma empresa só confere com as regras DELA: nunca cai na planilha da ANCORE sem ninguém ver.
    ENV["regras_fonte"] = "padrao"

URL_PRODUCAO = ENV.get("powercrm", "https://app.powercrm.com.br/").rstrip("/")
URL_TESTE = ENV.get("powercrm_beta", "https://beta.powercrm.com.br").rstrip("/")

# leitura = produção só leitura (padrão) | teste = beta, gravação liberada só lá
MODO = os.environ.get("ROBO_MODO", ENV.get("robo_modo", "leitura")).lower()
BASE_URL = URL_TESTE if MODO == "teste" else URL_PRODUCAO
PODE_GRAVAR = MODO == "teste" and "beta." in BASE_URL

FUNIL_VENDAS = "5018e464-ff6a-4663-a928-553468fc9228"
TAGS_ANALISAR = ["26770", "26990"]  # PENDENCIAS LEVES, CADASTRO COMPLETO
VISTORIA = ["3", "4"]  # Em aprovação, Retornadas

NOMES_ANALISTAS = [
    "ESTER", "ESTER DIAS", "JEFFERSON", "PAMMELA", "MARIA CLARA", "SILVIA", "LUANA", "CINTIA", "THAYNA",
    "HELOISE", "BARBARA", "CARINA", "GEOVANNA", "AMANDA", "VITORIA", "KEITY", "NICOLAS", "GUILHERME",
]
# O assistente (automático e pedido) só analisa card com tag de analista liberada. Card sem tag ou
# com tag de outra analista é pulado. Fixo no código (o .env analistas_liberadas não é mais lido). Demo e lote não usam.
ANALISTAS_LIBERADAS = {"BARBARA", "CINTIA", "SILVIA", "AMANDA", "VITORIA"}

# Pedido MANUAL de quem está aqui (nome da chave do analista no servidor) abre qualquer card, com ou sem tag de
# analista: é quem testa o robô (pedido do Patrik em 16/12/2026). O robô continua só lendo o CRM. Não vale para a
# análise automática, que segue ANALISTAS_LIBERADAS. Por empresa: analistas.ignoram_tags no config.yaml.
IGNORAM_TAGS = {"PATRIK"}

if EMPRESA_SLUG:  # com --empresa, o config.yaml da empresa manda (cada empresa tem o funil, as tags e as analistas dela)
    _crm, _ana = EMPRESA_CFG.get("crm") or {}, EMPRESA_CFG.get("analistas") or {}
    FUNIL_VENDAS = str(_crm.get("funil_vendas") or FUNIL_VENDAS)
    TAGS_ANALISAR = [str(t) for t in (_crm.get("tags_analisar") or TAGS_ANALISAR)]
    VISTORIA = [str(v) for v in (_crm.get("vistoria") or VISTORIA)]
    if _crm.get("filtro_desde"):
        ENV.setdefault("filtro_desde", str(_crm["filtro_desde"]))
    NOMES_ANALISTAS = [str(n).upper() for n in (_ana.get("nomes") or NOMES_ANALISTAS)]
    if "liberadas" in _ana:
        ANALISTAS_LIBERADAS = {str(n).upper() for n in (_ana.get("liberadas") or [])}
    if "ignoram_tags" in _ana:
        IGNORAM_TAGS = {str(n).upper() for n in (_ana.get("ignoram_tags") or [])}


def ignora_tags(quem):
    """A chave deste analista abre qualquer card no pedido manual? (comparação sem acento e sem maiúscula)"""
    import unicodedata

    nome = " ".join(unicodedata.normalize("NFKD", str(quem or "")).encode("ascii", "ignore").decode().upper().split())
    return bool(nome) and nome in IGNORAM_TAGS

# Como o visual mostra a empresa (painel da extensão, selos do funil, /admin). Sem --empresa: a do .env.
_vis = EMPRESA_CFG.get("visual") or {}
EMPRESA_VISUAL = {
    "slug": EMPRESA_SLUG or "",
    "nome": ENV.get("empresa", "ANCORE PROTEÇÃO VEICULAR"),
    "rotulo": str(_vis.get("rotulo") or (ENV.get("empresa") or "ANCORE").split()[0]).upper(),
    "cor": str(_vis.get("cor") or "#1f5fa8"),
    # window.currentCompanyId da aba do CRM (ANCORE 147, VALLE 967): a extensão só manda o card a este servidor
    # se a aba for desta empresa. None (servidor sem --empresa, como a produção de hoje): a extensão não tem como conferir.
    "id_crm": str((EMPRESA_CFG.get("crm") or {}).get("id_empresa") or "") or None,
}
# Porta do servidor desta empresa (o --porta da linha de comando ainda manda mais).
PORTA_EMPRESA = int((EMPRESA_CFG.get("servidor") or {}).get("porta") or 0) or None
# Cards analisados ao mesmo tempo no assistente (um por analista, mais a análise automática), no máximo isto.
# Cada card abre um navegador (~300 MB). O OCR é um só e lê um documento por vez (robo/motor_ocr.py).
# config.yaml servidor.simultaneos > .env simultaneos= > 4.
SIMULTANEOS = max(1, int((EMPRESA_CFG.get("servidor") or {}).get("simultaneos") or ENV.get("simultaneos") or 4))
# Horários em que o servidor confere sozinho se o robô acertou (robo/evals.py): depois do trabalho da manhã e da tarde.
# config.yaml servidor.evals_horarios > .env evals_horarios= > 12:30 e 19:00. "não" desliga.
EVALS_HORARIOS = (EMPRESA_CFG.get("servidor") or {}).get("evals_horarios") or ENV.get("evals_horarios") or "12:30, 19:00"


def card_liberado(analistas):
    """Tem tag de analista e todas são de analistas liberadas."""
    nomes = [a.strip().upper() for a in analistas or [] if a.strip()]
    return bool(nomes) and all(n in ANALISTAS_LIBERADAS for n in nomes)

PASTA_SESSAO = RAIZ / "robo" / ".sessao"
# A ANCORE fica em robo/saida (onde está todo o histórico da produção); qualquer outra empresa tem pasta própria:
# resultados, fila, chaves dos analistas, observações, log, custos de IA e incertezas não se misturam.
PASTA_SAIDA = RAIZ / "robo" / "saida"
if EMPRESA_SLUG and EMPRESA_SLUG != "ancore":
    PASTA_SAIDA = RAIZ / "robo" / "saida" / "empresas" / EMPRESA_SLUG
PASTA_AMOSTRAS = RAIZ / "testes" / "amostras"


def segunda_feira(hoje=None):
    hoje = hoje or date.today()
    return hoje - timedelta(days=hoje.weekday())


FILTRAR_TAGS = True  # False só para testes: semana inteira, sem exigir tag ANALISAR / status da vistoria


def _filtro_desde():
    """Data de criação inicial do filtro: filtro_desde= no .env (2020-01-01 ou 01/01/2020); padrão 01/01/2020."""
    from datetime import datetime

    texto = ENV.get("filtro_desde", "").strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).date()
        except ValueError:
            pass
    return date(2020, 1, 1)


FILTRO_DESDE = _filtro_desde()


def url_filtro_semana(inicio=None, fim=None):
    """Filtro do sistema: data de criação desde FILTRO_DESDE (01/01/2020) até hoje, tags PENDENCIAS LEVES / CADASTRO
    COMPLETO, vistoria Em aprovação + Retornadas. (O nome ficou de quando o filtro era só a semana.)"""
    inicio = inicio or FILTRO_DESDE
    fim = fim or date.today() + timedelta(days=1)
    url = f"{BASE_URL}/company/pipeline?dateBegin={inicio:%Y-%m-%d}&dateEnd={fim:%Y-%m-%d}&typeDate=0&tagAutomatic=0"
    if FILTRAR_TAGS:
        url += f"&tagDynamic={'+'.join(TAGS_ANALISAR)}&inspection={'+'.join(VISTORIA)}"
    return url + f"&funnel={FUNIL_VENDAS}"
