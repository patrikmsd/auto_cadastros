"""Transforma o formulário preenchido nos arquivos de regra da empresa, e confere na hora.

Uso:
  python -I scripts/importar_formulario.py <formulario.xlsx> <pasta empresas> <slug> [--forcar] [--parcial]

Ex.: python -I scripts/importar_formulario.py FORMULARIO-PROTEGECAR.xlsx padrao/empresas protegecar

O que ele faz, nesta ordem:
  1. lê cada aba do formulário e confere se a linha 1 bate com o cabeçalho que o carregador espera;
  2. descarta as linhas de exemplo (as que vêm com empresa_slug 'exemplo') e as linhas vazias;
  3. carimba o empresa_slug certo em toda linha, mesmo que o gestor tenha esquecido de preencher;
  4. grava os CSV na pasta da empresa;
  5. roda o carregador e mostra o resultado.

Não grava nada se algum cabeçalho estiver trocado: prefere parar a gerar arquivo torto.
Com --forcar sobrescreve CSV que já tenham conteúdo; sem ele, recusa para não apagar trabalho feito.

--parcial aceita um formulário com só algumas abas (o que `formulario_empresa.py --so` gera): a aba
que não vier não é erro, é bloco que fica como está. Sem esta opção, aba obrigatória faltando continua
sendo erro, porque o caso mais comum é o gestor ter apagado a aba sem querer.
"""
import csv
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
_aqui = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in (_aqui.parent / "padrao", _aqui, _aqui.parent) if (p / "carregador.py").exists()]
import carregador  # noqa: E402

from openpyxl import load_workbook  # noqa: E402


def texto(valor):
    """Converte a célula em texto sem a cauda de .0 que o Excel põe em código e ano."""
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def main():
    argumentos = [a for a in sys.argv[1:] if not a.startswith("--")]
    forcar = "--forcar" in sys.argv
    parcial = "--parcial" in sys.argv
    if len(argumentos) != 3:
        raise SystemExit(__doc__)
    formulario, pasta_empresas, slug = Path(argumentos[0]), Path(argumentos[1]), argumentos[2]
    if not formulario.exists():
        raise SystemExit(f"não achei {formulario}")
    destino = pasta_empresas / slug
    if not destino.is_dir():
        raise SystemExit(f"{destino} não existe. Crie antes com:\n"
                         f"  python -I scripts/nova_empresa.py {pasta_empresas} {slug} \"NOME NO CRM\"")
    modelo = pasta_empresas / "_modelo"

    # Todo bloco vem no formulário: nenhuma empresa pega dado de outra (as abas podem ter chegado
    # pré-preenchidas com as linhas de outra empresa, mas o que volta aqui é dado desta).
    wb = load_workbook(formulario, data_only=True)
    problemas, prontos, pulados, ausentes = [], {}, {}, []

    for bloco, (arquivo, obrigatorio, *_) in carregador.ESQUEMA.items():
        if bloco not in wb.sheetnames:
            if obrigatorio and not parcial:
                problemas.append(f"aba '{bloco}' não existe no formulário")
            elif obrigatorio:
                ausentes.append(bloco)   # --parcial: não veio nesta planilha, fica como está
            continue
        esperado = (modelo / arquivo).read_text(encoding="utf-8-sig").splitlines()[0].split(",")
        aba = wb[bloco]
        cabecalho = [texto(c) for c in next(aba.iter_rows(min_row=1, max_row=1, values_only=True),
                                            ())][:len(esperado)]
        if cabecalho != esperado:
            problemas.append(f"aba '{bloco}': a linha 1 foi alterada.\n"
                             f"       esperado: {','.join(esperado)}\n"
                             f"       achei:    {','.join(cabecalho)}")
            continue

        linhas, n_exemplo = [], 0
        for valores in aba.iter_rows(min_row=2, values_only=True):
            campos = [texto(v) for v in valores][:len(esperado)]
            campos += [""] * (len(esperado) - len(campos))
            if not any(campos[1:]):          # linha em branco, ou só com o slug: ignora
                continue
            if campos[0].lower() == "exemplo":
                n_exemplo += 1
                continue
            campos[0] = slug                 # carimba o slug certo, preenchido ou não
            linhas.append(campos)
        prontos[bloco] = (arquivo, esperado, linhas)
        pulados[bloco] = n_exemplo

    if problemas:
        print("NÃO GRAVEI NADA. Conserte o formulário e rode de novo:\n")
        for p in problemas:
            print(f"  - {p}")
        raise SystemExit(1)

    # Bloco ainda sem arquivo nenhum na pasta não está "ocupado": antes isto estourava com
    # FileNotFoundError justamente na empresa nova, que é quando o script mais é usado.
    ocupados = [b for b, (arq, _, linhas) in prontos.items()
                if linhas and (destino / arq).exists()
                and len((destino / arq).read_text(encoding="utf-8-sig").splitlines()) > 1]
    if ocupados and not forcar:
        raise SystemExit("estes blocos já têm conteúdo na pasta da empresa: "
                         + ", ".join(ocupados) + "\nUse --forcar se é para sobrescrever.")

    escritos = 0
    for bloco, (arquivo, esperado, linhas) in prontos.items():
        if not linhas:
            continue
        alvo = destino / arquivo
        alvo.parent.mkdir(parents=True, exist_ok=True)
        with alvo.open("w", encoding="utf-8", newline="") as f:
            escritor = csv.writer(f, lineterminator="\n")
            escritor.writerow(esperado)
            escritor.writerows(linhas)
        escritos += 1
        extra = f" (+{pulados[bloco]} de exemplo descartadas)" if pulados.get(bloco) else ""
        print(f"  {bloco:16} {len(linhas):>5} linhas{extra}")
    vazios = [b for b, (_, _, linhas) in prontos.items() if not linhas]
    if vazios:
        print(f"\n  abas entregues em branco: {', '.join(vazios)}")
    if ausentes:
        print(f"\n  formulário parcial: {', '.join(ausentes)} não veio nesta planilha e ficou "
              f"exatamente como estava.")
    print(f"\n{escritos} arquivo(s) gravado(s) em {destino}\n")

    # Confere na hora, chamando o próprio carregador: o relatório é um só, aqui e lá.
    print("=" * 70)
    onde = Path(carregador.__file__)
    saida = subprocess.run([sys.executable, "-I", str(onde), str(pasta_empresas), slug],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(saida.stdout.strip() or saida.stderr.strip())
    raise SystemExit(saida.returncode)


if __name__ == "__main__":
    main()
