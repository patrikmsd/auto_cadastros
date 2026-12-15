"""Converte as abas de regra da BASE REGRAS ROBO CADASTRO.xlsx nos CSV do padrão.

Uso: python -I scripts/extrair_blocos.py <BASE REGRAS....xlsx> <pasta de saida> <slug>
Ex.:  python -I scripts/extrair_blocos.py "...\\BASE REGRAS ROBO CADASTRO.xlsx" padrao/empresas/ancore/regras ancore

Cobre os 5 blocos que ainda estavam só na planilha:
  TABELAS_CRM -> tabelas_crm.csv      REGIONAL -> regional.csv
  ESCOLHA_TABELA -> escolha_tabela.csv  EXCECOES -> excecoes.csv  AJUSTES -> ajustes.csv

Para de propósito se uma aba não existir ou vier vazia: arquivo pela metade é pior que arquivo nenhum.
Converte porcentagem escrita como texto ("4%", "10%") em número (0.04, 0.1), que é o formato que o
carregador valida. O que não dá para converter com certeza vai para a coluna de observação, não some.
"""
import csv
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def texto(v):
    return "" if v is None else str(v).strip()


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t)) if unicodedata.category(c) != "Mn")


def fracao(v):
    """"4%" -> 0.04 · 0.04 -> 0.04 · "7" -> 0.07 · "" -> "". Devolve texto pronto para o CSV."""
    t = texto(v).replace(",", ".")
    if not t:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(round(v if v < 1 else v / 100, 6))
    m = re.match(r"^(\d+(?:\.\d+)?)\s*%?$", t)
    if not m:
        return ""
    n = float(m.group(1))
    return str(round(n / 100 if n >= 1 else n, 6))


def data_no_texto(t):
    """"Usuário 28/10/2026" -> 2026-10-28. Sem data reconhecível devolve vazio."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto(t))
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat() if m else ""


def linhas_da_aba(wb, nome):
    aba = next((n for n in wb.sheetnames if sem_acento(n).upper() == nome), None)
    if not aba:
        raise SystemExit(f"aba {nome} não existe. Abas: {wb.sheetnames}")
    saida = []
    for linha in wb[aba].iter_rows(min_row=2, values_only=True):
        valores = [texto(c) for c in linha]
        if not any(valores):
            continue
        saida.append(valores + [""] * 12)
    if not saida:
        raise SystemExit(f"aba {aba}: nenhuma linha lida. Confira o formato antes de usar este arquivo.")
    return aba, saida


def tabelas_crm(slug, l):
    """Cota vem como "8%" ou como "fixo por cc" (motos): o que não é porcentagem vai para cota_obs,
    em vez de virar célula vazia e sumir."""
    if not l[1] and not l[2]:
        return None  # linha de lembrete ("SP2 FORA · a confirmar – lista não vista"): não é tabela
    pct = fracao(l[3])
    return {"empresa_slug": slug, "regional": l[0].upper(), "codigo": l[1].zfill(2), "nome": l[2],
            "cota_pct": pct, "cota_obs": "" if pct or not l[3] else l[3],
            "variacao": l[4].upper(), "situacao": l[5]}


def regional(slug, l):
    return {"empresa_slug": slug, "nivel": l[0].upper(), "uf": l[1].upper(), "cidade": l[2].upper(),
            "regra": l[3].upper(), "acrescimo_cota_pct": "", "observacao": ""}


def escolha_tabela(slug, l):
    return {"empresa_slug": slug, "ordem": l[0], "criterio": l[1].upper(), "condicao": l[2],
            "tabela_ou_acao": l[3], "fonte": l[4]}


def excecoes(slug, l):
    return {"empresa_slug": slug, "caso": l[0], "conflito": l[1], "decisao": l[2],
            "fonte": l[3], "decidido_em": data_no_texto(l[3])}


def ajustes(slug, l):
    """Campo "cota %" guarda a fração; "mensalidade" e "cota mínima R$" guardam reais. Não misturar."""
    campo = sem_acento(l[3]).lower().replace(" ", "_").replace("%", "_pct").replace("r$", "rs").strip("_")
    valor = fracao(l[5]) if "pct" in campo else texto(l[5]).replace(",", ".").replace("R$", "").strip()
    return {"empresa_slug": slug, "id": l[0], "fonte": l[1], "a_quem_vale": l[2], "campo": campo,
            "operacao": sem_acento(l[4]).lower(), "valor": valor, "inicio": l[6], "fim": l[7],
            "status": sem_acento(l[8]).upper(), "observacao": l[9]}


BLOCOS = [
    ("TABELAS_CRM", "tabelas_crm.csv", tabelas_crm),
    ("REGIONAL", "regional.csv", regional),
    ("ESCOLHA_TABELA", "escolha_tabela.csv", escolha_tabela),
    ("EXCECOES", "excecoes.csv", excecoes),
    ("AJUSTES", "ajustes.csv", ajustes),
]


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    planilha, pasta, slug = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    wb = load_workbook(planilha, read_only=True, data_only=True)
    pasta.mkdir(parents=True, exist_ok=True)

    for nome_aba, arquivo, converter in BLOCOS:
        aba, cruas = linhas_da_aba(wb, nome_aba)
        convertidas = [converter(slug, l) for l in cruas]
        linhas = [l for l in convertidas if l]
        puladas = len(convertidas) - len(linhas)
        destino = pasta / arquivo
        with destino.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]))
            w.writeheader()
            w.writerows(linhas)
        vazios = [c for c in linhas[0] if all(not l[c] for l in linhas)]
        aviso = f"  ATENCAO colunas vazias: {', '.join(vazios)}" if vazios else ""
        if puladas:
            aviso += f"  ({puladas} linha(s) de lembrete puladas: sem código e sem nome)"
        print(f"{arquivo}: {len(linhas)} linhas (aba {aba}){aviso}")


if __name__ == "__main__":
    main()
