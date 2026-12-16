"""Testes da escolha de fonte das regras (CSV de padrao/empresas x planilha antiga). Sem IA e sem CRM.

Uso, da raiz do projeto:  python -m padrao.scripts.teste_fonte_regras
                     ou:  python padrao/scripts/teste_fonte_regras.py

Confere o que mais importa: que as duas fontes digam a MESMA coisa nas conferências por código, e que
qualquer problema nos CSV derrube para a planilha em vez de deixar o robô conferir com regra pela metade.
"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from robo import decidir_tabela as dt  # noqa: E402
from robo import regras, regras_empresa  # noqa: E402

certos, errados = 0, []


def caso(nome, obtido, esperado):
    global certos
    if obtido == esperado:
        certos += 1
        print(f"OK   {nome}")
    else:
        errados.append(nome)
        print(f"ERRO {nome}\n       esperado: {esperado!r}\n       obtido:   {obtido!r}")


def limpar():
    regras_empresa._cache.clear()


def calado(_mensagem):
    pass


def com(fonte=None, pasta=None, empresa=None):
    """Troca a configuração do módulo só durante o teste."""
    regras_empresa.FONTE = fonte or "auto"
    regras_empresa.PASTA_EMPRESAS = pasta or RAIZ / "padrao" / "empresas"
    # troca o nome em vez do .env: sessao.EMPRESA é lido uma vez, no import, e o teste não precisa do playwright
    regras_empresa.nome_no_crm = lambda: empresa or "ANCORE PROTEÇÃO VEICULAR"
    regras_empresa.config.ENV.pop("empresa_slug", None)
    limpar()


# --- 1. com os CSV em pé, as duas fontes conferem a mesma coisa -----------------------------------
com()
tabelas_csv, regional_csv = dt.tabelas_do_crm(), regras._regional_planilha()
prompt_csv = dt.montar_regras()
com(fonte="planilha")
tabelas_planilha, regional_planilha = dt.tabelas_do_crm(), regras._regional_planilha()
prompt_planilha = dt.montar_regras()

caso("regional: CSV e planilha dão o mesmo mapa de cidades", regional_csv, regional_planilha)
caso("tabelas do CRM: o CSV não perde nenhuma linha da planilha",
     [l for l in tabelas_planilha if l[1].isdigit() and l not in tabelas_csv], [])
caso("tabelas do CRM: o CSV não inventa linha", [l for l in tabelas_csv if l not in tabelas_planilha], [])
caso("tabelas do CRM: 'fixo por cc' das motos continua escrito",
     sorted({l[3] for l in tabelas_csv if "MOTOCICLETAS" in l[2]}), ["fixo por cc"])
caso("o prompt dos CSV traz as regras da empresa", "<regras_da_empresa" in prompt_csv, True)
caso("o prompt da planilha continua como era", "<planilha_regras>" in prompt_planilha, True)
caso("instrução da planilha sai do molde único", dt.INSTRUCOES, dt.INSTRUCOES_MOLDE.format(onde="aba", a="a"))
caso("instrução dos CSV sai do mesmo molde",
     dt.INSTRUCOES_CSV.startswith(dt.INSTRUCOES_MOLDE.format(onde="bloco", a="o")), True)
caso("o molde cita os 4 blocos de dado pelo nome",
     sorted(set(re.findall(r"\{onde\} ([A-Z_]+)", dt.INSTRUCOES_MOLDE))),
     ["ESCOLHA_TABELA", "EXCECOES", "REGIONAL", "TABELAS_CRM"])

# --- 2. sem os CSV, o robô volta para a planilha sozinho -------------------------------------------
com(pasta=RAIZ / "padrao" / "nao-existe")
caso("pasta de empresas ausente → volta para a planilha", regras_empresa.regras_da_empresa(calado), None)
caso("pasta ausente → montar_regras usa a planilha", "<planilha_regras>" in dt.montar_regras(), True)

com(empresa="EMPRESA QUE NAO EXISTE LTDA")
caso("empresa do .env sem pasta → volta para a planilha", regras_empresa.regras_da_empresa(calado), None)

# --- 3. CSV com linha torta: erro grave derruba para a planilha ------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    copia = Path(tmp) / "empresas"
    shutil.copytree(RAIZ / "padrao" / "empresas", copia)
    arquivo = copia / "ancore" / "regras" / "tabelas_crm.csv"
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    linhas[1] = linhas[1].replace(",01,", ",1,", 1)  # código de 1 dígito: as travas recusam a linha
    arquivo.write_text("\n".join(linhas) + "\n", encoding="utf-8")

    com(pasta=copia)
    caso("linha recusada pelas travas → volta para a planilha", regras_empresa.regras_da_empresa(calado), None)

    com(fonte="padrao", pasta=copia)
    try:
        regras_empresa.regras_da_empresa(calado)
        caso("regras_fonte=padrao com CSV torto → para o card", "não parou", "SystemExit")
    except SystemExit as e:
        caso("regras_fonte=padrao com CSV torto → para o card", "CHECK constraint" in str(e), True)

    # empresa incompleta (calendário vencido) NÃO derruba: a planilha antiga tem o mesmo furo
    com(pasta=copia)
    arquivo.write_text("\n".join(linhas).replace(",1,", ",01,", 1) + "\n", encoding="utf-8")
    limpar()
    achado = regras_empresa.regras_da_empresa(calado)
    caso("empresa só com falta de dado → usa os CSV assim mesmo", achado is not None, True)
    caso("e a falta de dado fica registrada", bool(achado and achado.completude), True)

com()
print(f"\n{certos}/{certos + len(errados)} certos" + (f" · falhou: {', '.join(errados)}" if errados else ""))
sys.exit(1 if errados else 0)
