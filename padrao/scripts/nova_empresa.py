"""Cria a pasta de uma empresa nova já no padrão, pronta para preencher.

Uso:
  python -I scripts/nova_empresa.py <pasta empresas> <slug> "<NOME EXATO NO CRM>" [--partir-de <slug>]

Ex.: python -I scripts/nova_empresa.py padrao/empresas protegecar "PROTEGE CAR PROTEÇÃO VEICULAR"
     python -I scripts/nova_empresa.py padrao/empresas nova "NOVA LTDA" --partir-de ancore

O que ele faz: copia o config.yaml do modelo com o slug e o nome já trocados e cria cada CSV de regra
só com o cabeçalho (sem as linhas de exemplo, que são a origem de metade dos enganos). Não inventa
nenhuma regra: tudo nasce vazio e o carregador recusa a empresa até alguém preencher.

Cada empresa tem os dados dela: nenhuma empresa lê o arquivo de outra. `--partir-de <slug>` só escreve
no config.yaml de qual empresa o formulário sai pré-preenchido, para o gestor corrigir o que difere em
vez de digitar tudo; o que ele devolver vira CSV desta empresa.

Recusa criar por cima de uma pasta que já existe.
"""
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
# Acha o carregador tanto na árvore do projeto (scripts/ ao lado de padrao/) quanto na pasta
# compartilhada, onde os dois arquivos ficam lado a lado.
_aqui = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in (_aqui.parent / "padrao", _aqui, _aqui.parent) if (p / "carregador.py").exists()]
import carregador  # noqa: E402


def main():
    argumentos, opcoes, resto = [], {}, list(sys.argv[1:])
    while resto:  # cada --opcao consome o valor que vem logo depois dela
        a = resto.pop(0)
        if a.startswith("--"):
            opcoes[a] = resto.pop(0) if resto else ""
        else:
            argumentos.append(a)
    if len(argumentos) != 3:
        raise SystemExit(__doc__)
    pasta_empresas, slug, nome = Path(argumentos[0]), argumentos[1], argumentos[2]
    partir = opcoes.get("--partir-de")

    if not re.match(r"^[a-z0-9_-]+$", slug):
        raise SystemExit(f"slug '{slug}': use só minúsculas, números, - e _ (vira nome de pasta)")
    modelo = pasta_empresas / "_modelo"
    if not modelo.is_dir():
        raise SystemExit(f"não achei o modelo em {modelo}")
    destino = pasta_empresas / slug
    if destino.exists():
        raise SystemExit(f"{destino} já existe. Apague à mão se for mesmo para recomeçar.")
    if partir and not (pasta_empresas / partir).is_dir():
        raise SystemExit(f"--partir-de {partir}: essa empresa não existe em {pasta_empresas}")

    (destino / "regras").mkdir(parents=True)

    # config.yaml: o do modelo, com slug e nome trocados e o ponto de partida escrito quando pedido.
    linhas = []
    for linha in (modelo / "config.yaml").read_text(encoding="utf-8").splitlines():
        if re.match(r"\s*slug\s*:", linha):
            linha = f"  slug: {slug}"
        elif re.match(r"\s*nome\s*:", linha):
            linha = f'  nome: "{nome}"   # copiado da tela "selecione a empresa" do CRM'
        elif re.match(r"\s*apelidos\s*:", linha):
            linha = f"  apelidos: [{nome.split()[0].upper()}]"
        linhas.append(linha)
    if partir:
        linhas += ["", f"  # Ponto de partida do formulário: as abas saem preenchidas com as linhas de",
                   f"  # {partir} para o gestor corrigir só o que difere. NÃO é herança: nenhum dado é",
                   f"  # lido da pasta de {partir}, e o que voltar preenchido vira CSV desta empresa.",
                   f"  partir_de: {partir}"]
    (destino / "config.yaml").write_text("\n".join(linhas) + "\n", encoding="utf-8")

    criados = []
    for bloco, (arquivo, *_) in carregador.ESQUEMA.items():
        cabecalho = (modelo / arquivo).read_text(encoding="utf-8-sig").splitlines()[0]
        (destino / arquivo).write_text(cabecalho + "\n", encoding="utf-8")
        criados.append(bloco)

    print(f"criado {destino}")
    print(f"  config.yaml com nome \"{nome}\"" + (f" e ponto de partida {partir}" if partir else ""))
    print(f"  {len(criados)} CSV vazios para preencher: {', '.join(criados)}")
    print(f"\nPróximo passo: gerar o formulário para o gestor"
          + (f" (já com as linhas de {partir} para revisar)" if partir else "") + "\n"
          f"  python -I scripts/formulario_empresa.py {pasta_empresas} {slug} FORMULARIO-{slug.upper()}.xlsx\n"
          f"e, depois de preenchido e importado, conferir com\n"
          f"  python -I padrao/carregador.py {pasta_empresas} {slug}")


if __name__ == "__main__":
    main()
