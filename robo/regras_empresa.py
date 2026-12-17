"""Fonte das regras por empresa: lê os CSV de `padrao/empresas/<slug>` em vez da planilha da raiz.

O robô não escolhe empresa aqui: ele usa a MESMA do `.env` (`empresa=`, o nome que o `robo/sessao.py` clica
na tela "selecione a empresa"). Este módulo só acha a pasta cujo `config.yaml` tem aquele nome e devolve as
regras dela. É isso que faz "empresa nova = trocar o nome": os dados ficam em arquivo, não no código.

Como decide a fonte (`regras_fonte=` no .env):
  auto (padrão)  usa os CSV quando eles carregam inteiros; qualquer problema → volta para a planilha antiga
  padrao         obriga os CSV (se falharem, o card dá erro em vez de conferir com regra pela metade)
  planilha       ignora os CSV (o comportamento de antes desta mudança)

No modo auto nada aqui levanta exceção para fora: problema vira aviso no log e a planilha assume.
"""
import importlib.util
import sys
import threading
import unicodedata

from . import config

FONTE = config.ENV.get("regras_fonte", "auto").strip().lower()
PASTA_EMPRESAS = config.RAIZ / "padrao" / "empresas"
CARREGADOR = config.RAIZ / "padrao" / "carregador.py"

_cache = {}  # (slug, assinatura dos arquivos) -> Regras
_TRAVA = threading.RLock()  # vários cards ao mesmo tempo no assistente: monta uma vez


def _log(mensagem):
    print(mensagem, flush=True)  # mesmo caminho do resto do robô: cai no log do dia


def _sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "").strip().upper())
                   if unicodedata.category(c) != "Mn")


class Regras:
    """O que o robô usa de uma carga: o texto do prompt e as tabelas do CRM para conferir por código."""

    def __init__(self, slug, texto, tabelas, regional, linhas, completude):
        self.slug, self.texto, self.tabelas, self.regional = slug, texto, tabelas, regional
        self.linhas, self.completude = linhas, completude


def nome_no_crm():
    """O mesmo nome clicado na tela 'selecione a empresa'. Vem do sessao para não duplicar o padrão."""
    try:
        from . import sessao

        return sessao.EMPRESA
    except Exception:  # script solto, sem playwright instalado: o .env ainda responde
        return config.ENV.get("empresa", "ANCORE PROTEÇÃO VEICULAR")


def _carregador():
    """Importa padrao/carregador.py pelo caminho: ele é a ferramenta de quem cadastra, não um pacote do robô."""
    pronto = sys.modules.get("carregador")
    if pronto is not None and getattr(pronto, "__file__", "") == str(CARREGADOR):
        return pronto
    spec = importlib.util.spec_from_file_location("carregador", CARREGADOR)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["carregador"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def slug_da_empresa(nome=None):
    """Acha a pasta da empresa pelo nome do CRM. `empresa_slug=` no .env manda mais, para nome repetido."""
    if forcado := config.ENV.get("empresa_slug"):
        return forcado.strip()
    alvo = _sem_acento(nome or nome_no_crm())
    if not PASTA_EMPRESAS.is_dir():
        raise RuntimeError(f"não existe a pasta {PASTA_EMPRESAS}")
    achados, existem = [], []
    for pasta in sorted(p for p in PASTA_EMPRESAS.iterdir() if p.is_dir()):
        arquivo = pasta / "config.yaml"
        if pasta.name.startswith("_") or not arquivo.exists():
            continue
        existem.append(pasta.name)
        import yaml

        dados = yaml.safe_load(arquivo.read_text(encoding="utf-8")) or {}
        if _sem_acento((dados.get("empresa") or {}).get("nome")) == alvo:
            achados.append(pasta.name)
    if len(achados) > 1:
        raise RuntimeError(f"mais de uma empresa com empresa.nome \"{nome or nome_no_crm()}\": {', '.join(achados)}")
    if not achados:
        raise RuntimeError(f"nenhuma empresa em padrao/empresas tem empresa.nome = \"{nome or nome_no_crm()}\" "
                           f"(existem: {', '.join(existem) or 'nenhuma'}). Crie com "
                           "padrao/scripts/nova_empresa.py, ou aponte com empresa_slug= no .env")
    return achados[0]


def _assinatura(slug):
    """Muda quando qualquer arquivo da empresa muda: o texto é remontado sem reiniciar o serviço."""
    pasta = PASTA_EMPRESAS / slug
    return tuple(sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                        for p in list(pasta.glob("*.yaml")) + list(pasta.glob("regras/*.csv"))))


def _por_cento(fracao, observacao=""):
    """0.04 -> '4%', como estava escrito na coluna "Cota %" da aba TABELAS_CRM. Sem percentual, vale o que
    está escrito em cota_obs ("fixo por cc" das motos): é o mesmo texto que a planilha trazia na coluna."""
    return f"{float(fracao) * 100:g}%" if fracao is not None else (observacao or "")


def _montar(slug, carregador):
    carga = carregador.carregar(PASTA_EMPRESAS, slug)
    graves = [e for e in carga.erros if e not in carga.completude]
    if graves:
        raise RuntimeError("; ".join(graves[:5]) + (f" (+{len(graves) - 5} erro(s))" if len(graves) > 5 else ""))
    tabelas = [(l["regional"], l["codigo"], l["nome"], _por_cento(l["cota_pct"], l["cota_obs"]))
               for l in carga.con.execute("SELECT regional, codigo, nome, cota_pct, cota_obs FROM tabelas_crm")]
    # cidade por cidade, como na aba REGIONAL: quem normaliza acento é quem consulta (robo/regras.py)
    regional = [(l["uf"], l["cidade"], l["regra"]) for l in
                carga.con.execute("SELECT uf, cidade, regra FROM regional WHERE nivel = 'CIDADE'")]
    return Regras(slug, carregador.texto_do_prompt(carga, carregador.NO_PROMPT), tabelas, regional,
                  sum(carga.contagem.get(b, 0) for b in carregador.NO_PROMPT), list(carga.completude))


def regras_da_empresa(avisar=_log):
    """Devolve as Regras vindas dos CSV, ou None para a planilha antiga assumir.

    No modo auto, erro que estraga o texto (arquivo faltando, coluna trocada, linha recusada pelas travas)
    derruba para a planilha. Erro de empresa INCOMPLETA (calendário de vencimento vencido, regional sem
    tabela do CRM) não derruba: a planilha antiga tem exatamente o mesmo furo e não avisa ninguém. Vira
    aviso no log, e continua erro no relatório de quem cadastra, que é quem pode resolver.
    """
    if FONTE == "planilha":
        return None
    with _TRAVA:  # vários cards ao mesmo tempo no assistente: monta uma vez só
        try:
            slug = slug_da_empresa()
            chave = (slug, _assinatura(slug))
            if chave not in _cache:
                regras = _montar(slug, _carregador())
                for a in regras.completude:
                    avisar(f"   [regras] FALTA DADO em {slug}: {a}")
                avisar(f"   [regras] empresa {slug}: {regras.linhas} linhas vindas de padrao/empresas "
                       f"({len(regras.texto)} caracteres no prompt)")
                _cache.clear()  # CSV antigo não volta a ser usado: guarda só a carga de agora
                _cache[chave] = regras
            return _cache[chave]
        except Exception as e:
            recado = f"as regras de padrao/empresas não puderam ser usadas: {e}"
            if FONTE == "padrao":
                raise SystemExit(f"regras_fonte=padrao no .env e {recado}")
            avisar(f"   [regras] {recado}")
            avisar("   [regras] usando a planilha BASE REGRAS ROBO CADASTRO.xlsx")
            return None
