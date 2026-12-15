"""Mostra, bloco a bloco, o que é diferente entre os dados de duas empresas.

Uso:
  python -I scripts/comparar_empresas.py <pasta empresas> <slug A> <slug B> [--linhas N] [--bloco nome]

Ex.: python -I scripts/comparar_empresas.py padrao/empresas ancore valle
     python -I scripts/comparar_empresas.py padrao/empresas ancore valle --bloco precos --linhas 20

Para que serve: cada empresa tem os dados dela, inclusive quando as tabelas "parecem iguais". Duas
cópias parecidas é exatamente onde a diferença some de vista — alguém corrige o preço de uma empresa e
a outra segue com o antigo, e o robô confere o card com a tabela errada sem reclamar. Aqui a diferença
fica na tela: o que só existe em A, o que só existe em B e, quando o bloco tem chave, o que mudou
campo a campo.

Não altera nada: só lê os CSV. Sai com código 1 se achou alguma diferença (dá para usar em conferência
automática), 0 quando os dois estão iguais em tudo que foi comparado.
"""
import csv
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
_aqui = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in (_aqui.parent / "padrao", _aqui, _aqui.parent) if (p / "carregador.py").exists()]
import carregador  # noqa: E402


def chave_do_bloco(sql):
    """Colunas do UNIQUE do CREATE TABLE, tirando o empresa_slug: é por elas que a linha se reconhece."""
    achado = re.search(r"UNIQUE\s*\(([^)]*)\)", " ".join(sql.split()))
    if not achado:
        return []
    return [c.strip() for c in achado.group(1).split(",") if c.strip() != "empresa_slug"]


def ler(caminho, colunas):
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        return [{c: (l.get(c) or "").strip() for c in colunas} for l in csv.DictReader(f)]


def cabecalho(caminho):
    with caminho.open(encoding="utf-8-sig", newline="") as f:
        return [c.strip() for c in next(csv.reader(f), [])]


def resumo(linha, chave):
    return " · ".join(linha[c] for c in chave) if chave else " · ".join(list(linha.values())[:4])


def comparar(pasta, a, b, limite, so_bloco):
    diferentes = 0
    for bloco, (arquivo, _obrig, sql, *_) in carregador.ESQUEMA.items():
        if so_bloco and bloco != so_bloco:
            continue
        fa, fb = pasta / a / arquivo, pasta / b / arquivo
        print(f"\n=== {bloco}")
        if not fa.exists() or not fb.exists():
            qual = ", ".join(s for s, f in ((a, fa), (b, fb)) if not f.exists())
            print(f"    não dá para comparar: {arquivo} não existe em {qual}")
            diferentes += 1
            continue

        comuns = [c for c in cabecalho(fa)
                  if c and c not in carregador.COLUNAS_DE_CONTROLE and c in cabecalho(fb)]
        if sobrando := [c for c in cabecalho(fa) + cabecalho(fb)
                        if c and c not in comuns and c not in carregador.COLUNAS_DE_CONTROLE]:
            print(f"    colunas que só existem em um dos dois (fora da comparação): "
                  f"{', '.join(dict.fromkeys(sobrando))}")
        la, lb = ler(fa, comuns), ler(fb, comuns)
        chave = [c for c in chave_do_bloco(sql) if c in comuns]

        if not chave:   # sem chave, compara a linha inteira: dá para contar, não dá para dizer o que mudou
            sa = {tuple(l.values()) for l in la}
            sb = {tuple(l.values()) for l in lb}
            print(f"    {len(la)} linhas em {a} · {len(lb)} em {b} · {len(sa & sb)} iguais")
            for titulo, conjunto in ((f"só em {a}", sa - sb), (f"só em {b}", sb - sa)):
                for valores in list(conjunto)[:limite]:
                    print(f"    [{titulo}] {' · '.join(list(valores)[:4])}")
                if len(conjunto) > limite:
                    print(f"    [{titulo}] ... e mais {len(conjunto) - limite}")
            diferentes += len(sa - sb) + len(sb - sa)
            continue

        da = {tuple(l[c] for c in chave): l for l in la}
        db = {tuple(l[c] for c in chave): l for l in lb}
        so_a = [da[k] for k in da if k not in db]
        so_b = [db[k] for k in db if k not in da]
        mudou = [(da[k], db[k], [c for c in comuns if da[k][c] != db[k][c]])
                 for k in da if k in db and da[k] != db[k]]
        iguais = len(da) - len(so_a) - len(mudou)
        print(f"    {len(la)} linhas em {a} · {len(lb)} em {b} · {iguais} iguais · "
              f"{len(mudou)} com valor diferente · {len(so_a)} só em {a} · {len(so_b)} só em {b}")
        print(f"    (reconhecidas por: {', '.join(chave)})")
        for linha_a, linha_b, campos in mudou[:limite]:
            trocas = "; ".join(f"{c}: {linha_a[c] or '(vazio)'} → {linha_b[c] or '(vazio)'}" for c in campos)
            print(f"    [mudou] {resumo(linha_a, chave)} :: {trocas}")
        if len(mudou) > limite:
            print(f"    [mudou] ... e mais {len(mudou) - limite}")
        for titulo, linhas in ((f"só em {a}", so_a), (f"só em {b}", so_b)):
            for linha in linhas[:limite]:
                print(f"    [{titulo}] {resumo(linha, chave)}")
            if len(linhas) > limite:
                print(f"    [{titulo}] ... e mais {len(linhas) - limite}")
        diferentes += len(so_a) + len(so_b) + len(mudou)
    return diferentes


def main():
    argumentos, opcoes, resto = [], {}, list(sys.argv[1:])
    while resto:
        item = resto.pop(0)
        if item.startswith("--"):
            opcoes[item] = resto.pop(0) if resto else ""
        else:
            argumentos.append(item)
    if len(argumentos) != 3:
        raise SystemExit(__doc__)
    pasta, a, b = Path(argumentos[0]), argumentos[1], argumentos[2]
    limite = int(opcoes.get("--linhas") or 10)
    so_bloco = opcoes.get("--bloco")
    if so_bloco and so_bloco not in carregador.ESQUEMA:
        raise SystemExit(f"bloco '{so_bloco}' não existe. Tem: {', '.join(carregador.ESQUEMA)}")
    for slug in (a, b):
        if not (pasta / slug).is_dir():
            raise SystemExit(f"não existe a pasta {pasta / slug}")

    print(f"COMPARANDO {a} × {b} (mostrando até {limite} linhas por lista)")
    print("Cada empresa tem os dados dela: o que aparece aqui como igual também é dado próprio, só não "
          "foi revisado ainda.")
    diferentes = comparar(pasta, a, b, limite, so_bloco)
    print(f"\n{'IGUAIS em tudo que foi comparado' if not diferentes else f'{diferentes} diferença(s)'} "
          f"entre {a} e {b}")
    sys.exit(1 if diferentes else 0)


if __name__ == "__main__":
    main()
