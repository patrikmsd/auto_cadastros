"""Converte uma aba da planilha VENCIMENTOS DAS ASSOCIAÇÕES no vencimentos.csv do padrão.

Uso: python -I scripts/vencimentos_csv.py <slug> <aba> <planilha.xlsx> <saida.csv>
Ex.:  python -I scripts/vencimentos_csv.py valle VALLE "...\\VENCIMENTOS DAS ASSOCIAÇÕES (1).xlsx" padrao\\empresas\\valle\\regras\\vencimentos.csv

Para de propósito (fail-fast) se a aba não existir ou se nenhuma linha for lida: melhor nenhum arquivo
do que um arquivo pela metade que o robô use achando que está completo.

Colunas de saída:
  empresa_slug      nome curto da empresa (pasta dentro de empresas/)
  liberado_desde    AAAA-MM-DD · a partir deste dia de cadastro vale este vencimento
  vencimento        AAAA-MM-DD · data cheia do 1º vencimento (o ano vem do próximo dd/mm depois da liberação)
  dia               10 ou 25
  excecao           ANTECIPACAO quando a linha é exceção; vazio quando é o calendário normal
  observacao        o que a planilha manda fazer nessa linha
  fonte             de onde veio a linha
"""
import csv
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OBS_ANTECIPACAO = ("só com autorização da diretoria; anexar o print da autorização e escrever nas observações "
                   "do contrato: ANTECIPAÇÃO DE VENCIMENTO - PRINT DE AUTORIZAÇÃO DA DIRETORIA EM ANEXOS.")


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t)) if unicodedata.category(c) != "Mn")


def e_antecipacao(resto):
    """Marcação curta ANTECIPAÇÃO ao lado da data. O parágrafo de instrução da aba também traz a palavra."""
    return any("ANTECIPA" in sem_acento(c).upper() and len(str(c).strip()) < 40 for c in resto if c)


def data_da_celula(v):
    if hasattr(v, "year"):
        return date(v.year, v.month, v.day)
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$", str(v))
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def dia_mes(v):
    """VENCIMENTO LIBERADO: "25/02" ou, quando o Sheets converteu em data, 2025-02-25. Só o dia e o mês valem."""
    if hasattr(v, "year"):
        return v.day, v.month
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})", str(v))
    return (int(m.group(1)), int(m.group(2))) if m else None


def proximo(liberacao, dia, mes):
    """O 1º vencimento é sempre o próximo dd/mm depois da liberação: 22/11/2026 → 10/01 = 10/01/2027."""
    for ano in (liberacao.year, liberacao.year + 1):
        d = date(ano, mes, dia)
        if d > liberacao:
            return d
    raise SystemExit(f"vencimento {dia:02d}/{mes:02d} não cabe depois de {liberacao}")


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    slug, nome_aba, planilha, saida = sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    wb = load_workbook(planilha, read_only=True, data_only=True)
    aba = next((n for n in wb.sheetnames if sem_acento(n).upper() == sem_acento(nome_aba).upper()), None)
    if not aba:
        raise SystemExit(f"aba {nome_aba} não existe em {planilha.name}. Abas: {wb.sheetnames}")

    linhas = []
    for linha in wb[aba].iter_rows(min_row=2, values_only=True):
        if len(linha) < 2 or linha[0] is None or linha[1] is None:
            continue
        liberacao, venc = data_da_celula(linha[0]), dia_mes(linha[1])
        if not liberacao or not venc:
            continue
        excecao = e_antecipacao(linha[2:])
        dia, mes = venc
        linhas.append({
            "empresa_slug": slug,
            "liberado_desde": liberacao.isoformat(),
            "vencimento": proximo(liberacao, dia, mes).isoformat(),
            "dia": f"{dia:02d}",
            "excecao": "ANTECIPACAO" if excecao else "",
            "observacao": OBS_ANTECIPACAO if excecao else "",
            "fonte": f"{planilha.name} · aba {aba}",
        })
    if not linhas:
        raise SystemExit(f"aba {aba}: nenhuma linha de data lida. Confira o formato antes de usar este arquivo.")

    linhas.sort(key=lambda l: (l["liberado_desde"], l["dia"]))
    dias = {l["dia"] for l in linhas} - {"10", "25"}
    if dias:
        print(f"AVISO: dia de vencimento fora de 10 e 25: {sorted(dias)}")

    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)

    normais = [l for l in linhas if not l["excecao"]]
    print(f"{saida}: {len(linhas)} linhas ({len(normais)} normais, {len(linhas) - len(normais)} de antecipação)")
    print(f"vale de {linhas[0]['liberado_desde']} a {linhas[-1]['liberado_desde']}")
    fim = date.fromisoformat(linhas[-1]["liberado_desde"])
    if fim < date.today():
        print(f"AVISO: o calendário terminou em {fim:%d/%m/%Y}. Cadastro feito depois disso cai na dedução do robô.")


if __name__ == "__main__":
    main()
