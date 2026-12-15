"""Teste de regressão do carregador: planta erro de propósito e confere se a trava pegou.

Uso: python -I scripts/teste_carregador.py <pasta empresas de referencia> <slug de referencia>
Ex.:  python -I scripts/teste_carregador.py padrao/empresas ancore

Copia a empresa de referência para uma pasta temporária, estraga UMA coisa por vez e confere que o
carregador recusa com o motivo certo. Se um dia alguém afrouxar uma trava sem querer, este teste cai.
Nada aqui escreve na pasta real: a cópia é apagada no fim.
"""
import csv
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
# Acha o carregador tanto na árvore do projeto (scripts/ ao lado de padrao/) quanto na pasta
# compartilhada, onde os dois arquivos ficam lado a lado.
_aqui = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in (_aqui.parent / "padrao", _aqui, _aqui.parent) if (p / "carregador.py").exists()]
import carregador  # noqa: E402  (precisa do sys.path acima)

from datetime import date  # noqa: E402

HOJE = date(2026, 6, 1)  # data fixa para o teste não mudar de resultado com o passar dos dias


def mexer(pasta, arquivo, indice, coluna, valor):
    """Troca o valor de uma coluna na linha <indice> (0 = primeira linha de dado) do CSV."""
    caminho = pasta / "regras" / arquivo
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        linhas = list(csv.DictReader(f))
    linhas[indice][coluna] = valor
    with caminho.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)


def apagar(pasta, arquivo):
    (pasta / "regras" / arquivo).unlink()


CASOS = [
    ("faixa de ano invertida", lambda p: mexer(p, "aceitacao.csv", 0, "ano_de", "2030"), "ano"),
    ("cota de 400% (digitou 4 em vez de 0,04)",
     lambda p: mexer(p, "aceitacao.csv", 0, "cota_valor", "4"), "aceitacao.csv"),
    ("segmento escrito errado", lambda p: mexer(p, "aceitacao.csv", 0, "segmento", "LEVE"), "segmento"),
    ("modelo em branco", lambda p: mexer(p, "aceitacao.csv", 0, "modelo", ""), "modelo"),
    ("mensalidade ouro menor que a prata",
     lambda p: mexer(p, "precos.csv", 0, "ouro", "1"), "precos.csv"),
    ("mensalidade negativa", lambda p: mexer(p, "precos.csv", 0, "prata", "-80"), "precos.csv"),
    ("código de tabela do CRM com 1 dígito",
     lambda p: mexer(p, "tabelas_crm.csv", 0, "codigo", "1"), "tabelas_crm.csv"),
    ("cota da tabela do CRM acima de 100%",
     lambda p: mexer(p, "tabelas_crm.csv", 0, "cota_pct", "4"), "tabelas_crm.csv"),
    ("UF com 3 letras", lambda p: mexer(p, "regional.csv", 0, "uf", "GOI"), "regional.csv"),
    ("nível CIDADE sem cidade", lambda p: mexer(p, "regional.csv", 0, "cidade", ""), "regional.csv"),
    ("vencimento em dia que não existe (dia 15)",
     lambda p: mexer(p, "vencimentos.csv", 0, "dia", "15"), "vencimentos.csv"),
    ("vencimento antes da liberação",
     lambda p: mexer(p, "vencimentos.csv", 0, "vencimento", "2020-01-01"), "vencimentos.csv"),
    ("operação de ajuste inventada",
     lambda p: mexer(p, "ajustes.csv", 0, "operacao", "dobrar"), "ajustes.csv"),
    ("dois ajustes com o mesmo id", lambda p: mexer(p, "ajustes.csv", 1, "id", "1"), "ajustes.csv"),
    ("bloco de aceitação apagado", lambda p: apagar(p, "aceitacao.csv"), "falta o arquivo"),
    ("bloco de tabelas do CRM apagado", lambda p: apagar(p, "tabelas_crm.csv"), "falta o arquivo"),
    ("config.yaml apagado", lambda p: (p / "config.yaml").unlink(), "config.yaml"),
]


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    origem = Path(sys.argv[1]) / sys.argv[2]
    if not origem.is_dir():
        raise SystemExit(f"não achei {origem}")

    base = Path(tempfile.mkdtemp(prefix="teste_carregador_"))
    try:
        certos = 0
        for titulo, estragar, esperado in CASOS:
            pasta = base / "empresa"
            shutil.rmtree(pasta, ignore_errors=True)
            shutil.copytree(origem, pasta)
            estragar(pasta)
            carga = carregador.carregar(base, "empresa", hoje=HOJE)
            pegou = any(esperado.lower() in e.lower() for e in carga.erros)
            certos += pegou
            print(f"  [{'pegou' if pegou else 'PASSOU BATIDO'}] {titulo}")
            if not pegou:
                print(f"      esperava um erro falando de '{esperado}'. Erros: {carga.erros[:3]}")

        # A cópia intacta tem de passar pelas travas de linha: nenhuma linha pode ser recusada.
        pasta = base / "empresa"
        shutil.rmtree(pasta, ignore_errors=True)
        shutil.copytree(origem, pasta)
        limpa = carregador.carregar(base, "empresa", hoje=HOJE)
        recusadas = [e for e in limpa.erros if "recusada" in e]
        print(f"\n  [{'ok' if not recusadas else 'FALHOU'}] empresa intacta: "
              f"{sum(limpa.contagem.values())} linhas, {len(recusadas)} recusada(s)")

        print(f"\n{certos} de {len(CASOS)} erros plantados foram barrados.")
        sys.exit(0 if certos == len(CASOS) and not recusadas else 1)
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
