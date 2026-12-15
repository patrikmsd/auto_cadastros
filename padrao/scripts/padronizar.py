"""Converte as 3 planilhas enviadas (aceitacao, preco DENTRO, preco FORA) no padrao
por empresa: aceitacao.csv, precos.csv, cotas.csv + manifesto.json.

Uso:
  python -I scripts/padronizar.py <slug> <pasta_das_planilhas> <pasta_de_saida>

Nao altera as planilhas de origem. Falha alto (fail-fast) se um cabecalho esperado mudar.
"""
import csv
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- utilidades

def sem_acento(t):
    t = unicodedata.normalize("NFKD", str(t))
    return "".join(c for c in t if not unicodedata.combining(c))


def chave(t):
    return re.sub(r"[^A-Z0-9]+", "_", sem_acento(t).upper()).strip("_")


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(".", "").replace(",", ".")
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None


def data_do_texto(t):
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(t or ""))
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def linhas(ws, lin_cabecalho):
    """Devolve (cabecalhos, lista de dicts) a partir da linha do cabecalho."""
    cab = [str(c.value).strip() if c.value is not None else "" for c in ws[lin_cabecalho]]
    out = []
    for row in ws.iter_rows(min_row=lin_cabecalho + 1):
        vals = [c.value for c in row]
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        out.append(dict(zip(cab, vals)))
    return cab, out


def achar_cabecalho(ws, primeira_coluna_contem):
    for i in range(1, min(ws.max_row, 12) + 1):
        v = ws.cell(i, 1).value
        if v and primeira_coluna_contem.lower() in sem_acento(v).lower():
            return i
    raise SystemExit(f"[FALHA] aba '{ws.title}': nao achei o cabecalho que comeca com "
                     f"'{primeira_coluna_contem}' nas 12 primeiras linhas")


# ---------------------------------------------------------------- aceitacao

# aba da planilha -> (segmento, de que forma a cota e cobrada)
SEGMENTO = {
    "Leves e Pick-ups": "LEVES_PICKUPS",
    "Caminhoes": "CAMINHOES",
    "Implementos": "IMPLEMENTOS",
    "Motos Normais": "MOTOS",
    "Motos Especiais": "MOTOS",
    "Motos 50cc e outras (Flat)": "MOTOS",
}

COL_ACEITACAO = {
    "PAG_PDF": "pagina_origem",
    "FABRICANTE": "fabricante",
    "MODELO": "modelo",
    "ANO_INICIAL_DO_MODELO": "ano_de",
    "ANO_FINAL_DO_MODELO": "ano_ate",
    "TABELA_DE_ACEITACAO": "tabela_aceitacao",
    "TABELA": "tabela_aceitacao",
    "COTA": "cota",
    "MINIMO": "cota",
    "OBSERVACOES": "observacoes",
    "TAXA_MENSAL_DE_RISCO_R": "taxa_risco_mes",
    "TAXA_MENSAL_DE_RISCO_TEXTO": None,  # texto redundante do valor em R$
}

CAMPOS_ACEITACAO = ["empresa_slug", "segmento", "fabricante", "modelo", "ano_de", "ano_ate",
                    "tabela_aceitacao", "cota_tipo", "cota_valor", "taxa_risco_mes",
                    "observacoes", "atualizado_em", "fonte", "pagina_origem"]


def ler_aceitacao(caminho, slug):
    wb = load_workbook(caminho, data_only=True, read_only=False)
    atualizado = data_do_texto(wb["Leia-me"]["A1"].value)
    fonte = Path(caminho).name
    out, notas = [], []
    for aba in wb.sheetnames:
        if aba == "Leia-me":
            continue
        seg = SEGMENTO.get(sem_acento(aba).replace("Caminhoes", "Caminhoes"))
        if seg is None:
            seg = SEGMENTO.get(aba) or chave(aba)
            notas.append(f"aba '{aba}' sem segmento conhecido; usei '{seg}'")
        ws = wb[aba]
        li = achar_cabecalho(ws, "Pag")
        cab, regs = linhas(ws, li)
        for c in cab:
            if c and chave(c) not in COL_ACEITACAO:
                raise SystemExit(f"[FALHA] aba '{aba}': coluna desconhecida '{c}'")
        for r in regs:
            d = {k: "" for k in CAMPOS_ACEITACAO}
            for c, v in r.items():
                destino = COL_ACEITACAO.get(chave(c)) if c else None
                if destino:
                    d[destino] = v
            cota = d.pop("cota", None)
            n = num(cota)
            if n is None:
                d["cota_tipo"] = "VERIFICAR_TABELA_PRECO"
                d["cota_valor"] = ""
                if cota and "VERIFICAR" not in sem_acento(str(cota)).upper():
                    notas.append(f"{aba}: cota nao numerica '{cota}' em {d['fabricante']} {d['modelo']}")
            elif n < 1:
                d["cota_tipo"], d["cota_valor"] = "PCT", round(n, 6)
            else:
                d["cota_tipo"], d["cota_valor"] = "FIXO_RS", round(n, 2)
            for k in ("ano_de", "ano_ate"):
                v = num(d.get(k))
                d[k] = int(v) if v else ""
            t = num(d.get("taxa_risco_mes"))
            d["taxa_risco_mes"] = round(t, 2) if t else ""
            d["empresa_slug"], d["segmento"] = slug, seg
            d["atualizado_em"], d["fonte"] = atualizado, fonte
            d["modelo"] = str(d["modelo"]).strip() if d["modelo"] else ""
            d["fabricante"] = str(d["fabricante"]).strip() if d["fabricante"] else ""
            d["observacoes"] = str(d["observacoes"]).strip() if d["observacoes"] else ""
            out.append(d)
    return out, atualizado, notas


# ---------------------------------------------------------------- precos

# aba da planilha de preco -> (categoria, tabela, base da faixa)
ABAS_PRECO = {
    "Leves - Normal":              ("LEVES", "NORMAL", "VALOR"),
    "Pick-ups - Normal":           ("PICKUPS", "NORMAL", "VALOR"),
    "Motos - Normal":              ("MOTOS", "NORMAL", "CILINDRADA"),
    "Caminhao e Rebocador":        ("CAMINHAO_REBOCADOR", "NORMAL", "VALOR"),
    "Reboque e Semi-Reboque":      ("REBOQUE_SEMIREBOQUE", "NORMAL", "VALOR"),
    "Leves e Pick-ups - Especial": ("LEVES_PICKUPS", "ESPECIAL", "VALOR"),
    "Motos Especiais":             ("MOTOS", "ESPECIAL", "VALOR"),
    "Leves e Pick-ups - Flat":     ("LEVES_PICKUPS", "FLAT", "VALOR"),
    "Motos - Flat":                ("MOTOS", "FLAT", "CILINDRADA"),
}

CAMPOS_PRECO = ["empresa_slug", "regional", "categoria", "tabela", "base_faixa", "faixa_de",
                "faixa_ate", "ouro", "prata", "bronze", "entrada_minima_rs",
                "entrada_minima_com_rastreador_rs", "atualizado_em", "fonte", "aba_origem"]

CAMPOS_COTA = ["empresa_slug", "regional", "categoria", "tabela", "base_faixa", "faixa_de",
               "faixa_ate", "grupo", "coluna", "cota_tipo", "cota_valor",
               "atualizado_em", "fonte", "aba_origem"]

RE_ENTRADA = re.compile(r"Entrada de R\$\s*([\d.,]+).*?De R\$\s*([\d.,]+)", re.I | re.S)


def _cota_cabecalho(c, categoria):
    """'Leves - Cota 4%' -> ('LEVES', 'Cota 4%'); 'Cota 6%' -> (categoria, 'Cota 6%')."""
    c = str(c).strip()
    m = re.match(r"^(.*?)\s*-\s*(Cota.*)$", c, re.I)
    if m:
        return chave(m.group(1)), m.group(2).strip()
    return categoria, c


def ler_precos(caminho, slug, regional):
    wb = load_workbook(caminho, data_only=True)
    precos, cotas, notas = [], [], []
    vistas = set()
    for aba in wb.sheetnames:
        if aba == "Leia-me":
            continue
        if aba not in ABAS_PRECO:
            raise SystemExit(f"[FALHA] {Path(caminho).name}: aba inesperada '{aba}'")
        vistas.add(aba)
        categoria, tabela, base = ABAS_PRECO[aba]
        ws = wb[aba]
        atualizado = data_do_texto(ws["A2"].value)
        txt = " ".join(str(ws.cell(i, 1).value or "") for i in (3, 4))
        m = RE_ENTRADA.search(txt)
        ent, ent_r = (num(m.group(1)), num(m.group(2))) if m else ("", "")
        li = achar_cabecalho(ws, "Faixa de")
        cab, regs = linhas(ws, li)
        cols_cota = [c for c in cab if c and "cota" in sem_acento(c).lower()]
        esperado = {chave(cab[1]), chave(cab[2])}
        if not esperado & {"VALOR_DE_R", "CILINDRADA_DE_CC", "VALOR_ATE_R", "CILINDRADA_ATE_CC"}:
            raise SystemExit(f"[FALHA] aba '{aba}': colunas 2 e 3 nao sao a faixa ({cab[1]}, {cab[2]})")
        for r in regs:
            de, ate = num(r[cab[1]]), num(r[cab[2]])
            ouro, prata, bronze = (num(r.get(c)) for c in cab[3:6])
            if de is None or ouro is None:
                continue  # rodape/nota solta embaixo da tabela
            base_ids = dict(empresa_slug=slug, regional=regional, categoria=categoria,
                            tabela=tabela, base_faixa=base, faixa_de=int(de),
                            faixa_ate=int(ate) if ate is not None else "")
            precos.append({**base_ids, "ouro": ouro, "prata": prata, "bronze": bronze,
                           "entrada_minima_rs": ent, "entrada_minima_com_rastreador_rs": ent_r,
                           "atualizado_em": atualizado, "fonte": Path(caminho).name,
                           "aba_origem": aba})
            for c in cols_cota:
                v = num(r.get(c))
                if v is None:
                    continue
                grupo, coluna = _cota_cabecalho(c, categoria)
                cotas.append({**base_ids, "grupo": grupo, "coluna": coluna,
                              "cota_tipo": "PCT" if v < 1 else "FIXO_RS",
                              "cota_valor": round(v, 6) if v < 1 else round(v, 2),
                              "atualizado_em": atualizado, "fonte": Path(caminho).name,
                              "aba_origem": aba})
    faltando = set(ABAS_PRECO) - vistas
    if faltando:
        notas.append(f"{regional}: abas esperadas e ausentes: {sorted(faltando)}")
    return precos, cotas, notas


# ---------------------------------------------------------------- escrita

def escrever(pasta, nome, campos, regs):
    p = Path(pasta) / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="raise")
        w.writeheader()
        for r in regs:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in campos})
    return p, len(regs)


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    slug, entrada, saida = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    reg = saida / "empresas" / slug / "regras"

    f_ace = next(entrada.glob("*ACEITACAO*.xlsx"))
    f_den = next(entrada.glob("*PRECO_DENTRO*.xlsx"))
    f_for = next(entrada.glob("*PRECO_FORA*.xlsx"))

    ace, ace_data, notas = ler_aceitacao(f_ace, slug)
    pd_, cd, n1 = ler_precos(f_den, slug, "DENTRO")
    pf, cf, n2 = ler_precos(f_for, slug, "FORA")
    notas += n1 + n2

    r1 = escrever(reg, "aceitacao.csv", CAMPOS_ACEITACAO, ace)
    r2 = escrever(reg, "precos.csv", CAMPOS_PRECO, pd_ + pf)
    r3 = escrever(reg, "cotas.csv", CAMPOS_COTA, cd + cf)

    manifesto = {
        "empresa_slug": slug,
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "gerado_por": "scripts/padronizar.py",
        "arquivos": {
            "regras/aceitacao.csv": {"linhas": r1[1], "atualizado_em": ace_data,
                                     "origem": f_ace.name},
            "regras/precos.csv": {"linhas": r2[1], "origem": [f_den.name, f_for.name]},
            "regras/cotas.csv": {"linhas": r3[1], "origem": [f_den.name, f_for.name]},
        },
        "blocos_ainda_faltando": [
            "regras/tabelas_crm.csv", "regras/escolha_tabela.csv", "regras/excecoes.csv",
            "regras/ajustes.csv", "regras/regional.csv", "regras/vencimentos.csv",
            "regras/coberturas.csv", "config.yaml",
        ],
        "avisos": notas,
    }
    (saida / "empresas" / slug / "manifesto.json").write_text(
        json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"aceitacao.csv : {r1[1]} linhas (atualizado em {ace_data})")
    print(f"precos.csv    : {r2[1]} linhas")
    print(f"cotas.csv     : {r3[1]} linhas")
    for n in notas:
        print(f"AVISO: {n}")


if __name__ == "__main__":
    main()
