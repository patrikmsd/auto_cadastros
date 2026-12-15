"""Gera a planilha de coleta de uma empresa nova: uma aba por bloco, já com as colunas certas.

Uso:
  python -I scripts/formulario_empresa.py <pasta empresas> <slug> <arquivo .xlsx de saida>
                                          [--partir-de <slug>] [--so bloco,bloco]

Ex.: python -I scripts/formulario_empresa.py padrao/empresas protegecar FORMULARIO-PROTEGECAR.xlsx
Ex.: python -I scripts/formulario_empresa.py padrao/empresas valle FALTA.xlsx --so regional,tabelas_crm

--so <blocos> gera só as abas pedidas, para quando a empresa já está no meio do caminho e você quer
mandar ao gestor um arquivo pequeno com o que falta, em vez da planilha inteira de novo. Não muda
nada do que o carregador exige: bloco que ficar de fora continua obrigatório e continua travando.

Para que serve: ninguém precisa abrir CSV nem saber o que é uma coluna. O gestor da empresa nova
recebe esta planilha, preenche no Excel e devolve; scripts/importar_formulario.py transforma o que
ele preencheu nos arquivos do padrão.

Cada aba já vem com:
  - a linha de cabeçalho exata que o carregador espera (não mexer, não renomear, não reordenar);
  - um comentário em cada título de coluna dizendo o que preencher e quais valores são aceitos,
    lido das travas do próprio carregador (fonte única: muda a trava, muda o formulário);
  - duas ou três linhas de exemplo em amarelo, que o importador joga fora sozinho porque o
    empresa_slug delas é 'exemplo' e não o da empresa de verdade.

Quando a empresa declara `partir_de: <outra empresa>` no config.yaml (ou se vier `--partir-de <slug>`),
as abas chegam PREENCHIDAS com as linhas daquela empresa, em laranja, para o gestor corrigir só onde
difere em vez de digitar tudo. Isso não é herança: o que ele devolver vira dado próprio desta empresa,
e o carregador avisa quando um bloco ficou igual linha por linha ao da outra (cópia não revisada).

A aba LEIA-ME traz a ordem de preenchimento, quem costuma ter cada dado e o que trava a subida.
"""
import csv
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
_aqui = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in (_aqui.parent / "padrao", _aqui, _aqui.parent) if (p / "carregador.py").exists()]
import carregador  # noqa: E402

from openpyxl import Workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

TITULO = PatternFill("solid", fgColor="1F4E79")
EXEMPLO = PatternFill("solid", fgColor="FFF2CC")
REVISAR = PatternFill("solid", fgColor="FCE4D6")   # linha vinda de outra empresa, a conferir
OBRIGATORIO = PatternFill("solid", fgColor="C00000")

# Para que serve cada bloco e quem costuma ter o dado, em português de gente.
SOBRE = {
    "aceitacao": ("Quais veículos a empresa aceita, por marca, modelo e faixa de ano, e em qual "
                  "tabela de aceitação cada um cai (normal, especial, flat).",
                  "Gestor de aceitação / underwriting. Costuma existir como planilha ou PDF."),
    "precos": ("Quanto custa a mensalidade em cada plano (ouro, prata, bronze), por faixa de valor "
               "do veículo ou de cilindrada, e a entrada mínima.",
               "Comercial. É a tabela de preços que o vendedor usa."),
    "cotas": ("Quanto o associado paga de cota de participação em caso de sinistro, por faixa.",
              "Comercial. Vem na mesma tabela de preços, em outra coluna ou outra aba."),
    "tabelas_crm": ("As tabelas que existem dentro do PowerCRM, pelo código de dois dígitos e pelo "
                    "nome exato. É a lista de onde a IA escolhe.",
                    "Quem administra o CRM. Tem de ser copiado da tela, letra por letra."),
    "regional": ("Quais cidades e estados são DENTRO da área de atuação e quais são FORA.",
                 "Diretoria. Define o preço e a tabela que o card vai receber."),
    "vencimentos": ("O calendário: quem foi liberado a partir de tal dia vence em tal data. "
                    "Antecipação entra aqui marcada como exceção.",
                    "Financeiro. É o dado que mais vence: peça sempre o ano inteiro seguinte."),
    "escolha_tabela": ("A ordem das perguntas que decide a tabela: primeiro a regional, depois o "
                       "segmento, depois a aceitação.",
                       "Você mesmo, junto com o gestor. Quase sempre igual ao de outra empresa."),
    "ajustes": ("Os combinados que não estão em tabela nenhuma: somar R$ 5 na moto, exigir laudo "
                "acima de 20 anos, cota mínima no especial.",
                "Gestores. É o que normalmente só existe no WhatsApp."),
    "excecoes": ("O que fazer quando dois dados brigam entre si. Sem isto a IA decide sozinha.",
                 "Gestores, por escrito."),
    "coberturas": ("O que cada plano cobre. Opcional: o robô ainda não confere isto.",
                   "Comercial. Está no material de venda."),
}

# Quem precisa existir antes de a empresa poder rodar, na ordem em que faz sentido perguntar.
ORDEM = ["regional", "tabelas_crm", "escolha_tabela", "aceitacao", "precos", "cotas",
         "vencimentos", "ajustes", "excecoes", "coberturas"]


def regras_da_coluna(sql, coluna):
    """Lê as travas do CREATE TABLE e descreve, em português, o que a coluna aceita."""
    partes = []
    corpo = " ".join(sql.split())
    if re.search(rf"\b{re.escape(coluna)}\b[^,]*NOT NULL", corpo):
        partes.append("obrigatório")
    valores = re.search(rf"\b{re.escape(coluna)}\b[^,]*?IN \(([^)]*)\)", corpo)
    if valores:
        itens = [v.strip().strip("'\"") for v in valores.group(1).split(",")]
        aceitos = ", ".join(dict.fromkeys(i for i in itens if i))
        partes.append(f"só aceita: {aceitos}" if aceitos else "deixe vazio")
    if re.search(rf"\b{re.escape(coluna)}\b\s+INTEGER", corpo):
        partes.append("número inteiro (ex.: 2018)")
    elif re.search(rf"\b{re.escape(coluna)}\b\s+REAL", corpo):
        partes.append("número; porcentagem como fração (4% = 0.04)")
    if coluna.endswith(("_de", "_desde", "_em", "inicio", "fim", "vencimento")):
        partes.append("data no formato AAAA-MM-DD")
    return "; ".join(partes) or "texto livre, pode ficar vazio"


def main():
    # --partir-de e --so levam um valor junto; sem tirar o valor também, ele era contado como se fosse
    # a pasta de saída e o script morria mostrando o modo de usar.
    argumentos, pular = [], False
    for a in sys.argv[1:]:
        if pular:
            pular = False
            continue
        if a.startswith("--"):
            pular = a in ("--partir-de", "--so")
            continue
        argumentos.append(a)
    if len(argumentos) != 3:
        raise SystemExit(__doc__)
    pasta_empresas, slug, saida = Path(argumentos[0]), argumentos[1], Path(argumentos[2])
    if slug == "exemplo":
        raise SystemExit("o slug 'exemplo' é reservado: as linhas de exemplo usam esse nome")
    modelo = pasta_empresas / "_modelo"
    if not modelo.is_dir():
        raise SystemExit(f"não achei o modelo em {modelo}")
    referencia = pasta_empresas / "exemplo"

    # Ponto de partida: a empresa de quem as abas vêm pré-preenchidas, para o gestor corrigir só o que
    # difere. NÃO é herança — nenhuma aba deixa de ser perguntada, porque cada empresa tem os dados dela.
    partir_de = sys.argv[sys.argv.index("--partir-de") + 1] if "--partir-de" in sys.argv else None
    config = pasta_empresas / slug / "config.yaml"
    if not partir_de and config.exists():
        import yaml
        cfg = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
        regras = cfg.get("regras") or {}
        partir_de = (regras.get("partir_de") or cfg.get("partir_de")
                     or regras.get("mesmas_regras_de") or cfg.get("mesmas_regras_de"))
    origem = pasta_empresas / str(partir_de) if partir_de else None
    if origem and not origem.is_dir():
        raise SystemExit(f"ponto de partida '{partir_de}': não existe {origem}")
    # --so: planilha pequena só com as abas que faltam. Empresa no meio do caminho não deve receber de
    # volta as 10 abas inteiras: o gestor se perde e corre o risco de reenviar por cima do que já está
    # certo. Nome errado aqui vira erro na hora, não aba faltando em silêncio.
    perguntar = list(ORDEM)
    if "--so" in sys.argv:
        pedidos = [b.strip() for b in sys.argv[sys.argv.index("--so") + 1].split(",") if b.strip()]
        if desconhecidos := [b for b in pedidos if b not in ORDEM]:
            raise SystemExit(f"--so cita bloco que não existe: {', '.join(desconhecidos)}\n"
                             f"Os blocos são: {', '.join(ORDEM)}")
        perguntar = [b for b in ORDEM if b in pedidos]

    def de_onde(bloco):
        """De onde saem as linhas já preenchidas de uma aba: desta empresa, do ponto de partida, ou nada.

        O que a empresa já tem vem na frente: ninguém quer receber de volta a tabela da outra empresa
        por cima do que já estava cadastrado aqui.
        """
        arquivo = carregador.ESQUEMA[bloco][0]
        meu = pasta_empresas / slug / arquivo
        if meu.exists() and len(meu.read_text(encoding="utf-8-sig").splitlines()) > 1:
            return "propria"
        if origem and (origem / arquivo).exists():
            return "partida"
        return None

    wb = Workbook()
    leiame = wb.active
    leiame.title = "LEIA-ME"
    leiame.column_dimensions["A"].width = 18
    leiame.column_dimensions["B"].width = 72
    leiame.column_dimensions["C"].width = 52
    leiame["A1"] = f"FORMULÁRIO DE CADASTRO DA EMPRESA: {slug}"
    leiame["A1"].font = Font(bold=True, size=14)
    linha = 3
    for texto in ([
        f"As abas já vêm preenchidas com as linhas da {str(partir_de).upper()}, em laranja, só para você "
        "não digitar tudo de novo. Confira linha por linha: corrija o que for diferente nesta empresa e "
        "apague o que não existe aqui.",
        f"O que ficar na planilha vira o dado DA {slug.upper()}, não uma cópia ligada à "
        f"{str(partir_de).upper()}: mexer na outra empresa depois não muda nada aqui.",
    ] if partir_de else []) + ([
        f"Esta planilha traz SÓ o que ainda falta ({', '.join(perguntar)}). O resto da "
        f"{slug.upper()} já está cadastrado e não precisa ser reenviado.",
    ] if len(perguntar) < len(ORDEM) else []) + [
        "Preencha uma aba por vez, na ordem em que elas aparecem abaixo.",
        "Não renomeie as abas, não mude a linha 1 e não troque colunas de lugar: é por ela que o importador lê.",
        "As linhas amarelas são exemplo. Pode apagar ou deixar: o importador joga fora sozinho.",
        "Coloque o nome curto da empresa na primeira coluna de cada linha que você escrever "
        f"(empresa_slug = {slug}).",
        "Passe o mouse no título de cada coluna para ver o que preencher e quais valores são aceitos.",
        "Porcentagem vai como fração: 4% se escreve 0.04. Data vai como 2027-01-10.",
        "Quando não souber um dado, deixe vazio e avise: é melhor um buraco visível do que um chute.",
    ]:
        leiame[f"B{linha}"] = "• " + texto
        leiame[f"B{linha}"].alignment = Alignment(wrap_text=True, vertical="top")
        linha += 2

    linha += 1
    for cabecalho, col in (("ABA", "A"), ("O QUE É", "B"), ("QUEM COSTUMA TER", "C")):
        leiame[f"{col}{linha}"] = cabecalho
        leiame[f"{col}{linha}"].font = Font(bold=True, color="FFFFFF")
        leiame[f"{col}{linha}"].fill = TITULO
    linha += 1
    for bloco in perguntar:
        arquivo, obrigatorio, *_ = carregador.ESQUEMA[bloco]
        o_que, quem = SOBRE[bloco]
        if de_onde(bloco) == "partida":
            quem = f"{quem}\nJÁ VEM PREENCHIDA com as linhas de {partir_de}: confira e corrija o que difere."
        elif de_onde(bloco) == "propria":
            quem = f"{quem}\nJÁ VEM PREENCHIDA com o que esta empresa tem hoje: corrija o que mudou."
        leiame[f"A{linha}"] = bloco + ("" if obrigatorio else "  (opcional)")
        leiame[f"A{linha}"].font = Font(bold=obrigatorio)
        leiame[f"B{linha}"] = o_que
        leiame[f"C{linha}"] = quem
        for col in "BC":
            leiame[f"{col}{linha}"].alignment = Alignment(wrap_text=True, vertical="top")
        leiame.row_dimensions[linha].height = 30
        linha += 1

    linha += 1
    leiame[f"B{linha}"] = ("Sem as abas em negrito a empresa não sobe: o carregador recusa e diz "
                           "qual falta. Isso é de propósito — é melhor parar antes do que conferir "
                           "cadastro com regra pela metade.")
    leiame[f"B{linha}"].alignment = Alignment(wrap_text=True, vertical="top")
    leiame.row_dimensions[linha].height = 45

    for bloco in perguntar:
        arquivo, obrigatorio, sql, *_ = carregador.ESQUEMA[bloco]
        colunas = (modelo / arquivo).read_text(encoding="utf-8-sig").splitlines()[0].split(",")
        aba = wb.create_sheet(bloco)
        for i, coluna in enumerate(colunas, start=1):
            celula = aba.cell(row=1, column=i, value=coluna)
            celula.font = Font(bold=True, color="FFFFFF")
            celula.fill = TITULO
            celula.comment = Comment(f"{coluna}\n{regras_da_coluna(sql, coluna)}", "robo", height=120)
            aba.column_dimensions[get_column_letter(i)].width = max(12, min(26, len(coluna) + 6))
        aba.freeze_panes = "A2"

        # Ponto de partida: as linhas da outra empresa já entram preenchidas, em laranja, com o slug
        # trocado pelo desta empresa. O gestor corrige o que difere e apaga o que não existe aqui; o que
        # ficar vira o dado DESTA empresa, não uma referência ao arquivo da outra.
        # O que a própria empresa já tem vem na frente do ponto de partida: ninguém quer receber de
        # volta o calendário da outra empresa por cima do que já estava cadastrado aqui.
        ja_tenho = de_onde(bloco) == "propria"
        partida = (pasta_empresas / slug / arquivo) if ja_tenho else (
            (origem / arquivo) if de_onde(bloco) == "partida" else None)
        if partida and partida.exists():
            with partida.open(encoding="utf-8-sig", newline="") as f:
                linhas_partida = list(csv.reader(f))[1:]
            if ja_tenho:
                for n, campos in enumerate(linhas_partida, start=2):
                    for i, valor in enumerate(campos[:len(colunas)], start=1):
                        aba.cell(row=n, column=i, value=valor)
                aba.cell(row=1, column=len(colunas) + 2,
                         value=f"<- {len(linhas_partida)} linhas JÁ CADASTRADAS nesta empresa. Corrija o "
                               "que mudou e acrescente o que falta.").font = Font(italic=True, size=9)
                continue
            for n, campos in enumerate(linhas_partida, start=2):
                for i, valor in enumerate(campos[:len(colunas)], start=1):
                    celula = aba.cell(row=n, column=i,
                                      value=slug if colunas[i - 1] == "empresa_slug" else valor)
                    celula.fill = REVISAR
            aba.cell(row=1, column=len(colunas) + 2,
                     value=f"<- {len(linhas_partida)} linhas vieram de {partir_de} como PONTO DE PARTIDA. "
                           "Confira, corrija o que for diferente nesta empresa e apague o que não "
                           "existe aqui: o que ficar vira o dado desta empresa.").font = Font(italic=True, size=9)
            continue

        # sem ponto de partida: linhas de exemplo da empresa de referência que já passa no carregador
        fonte = referencia / arquivo
        if fonte.exists():
            with fonte.open(encoding="utf-8-sig", newline="") as f:
                linhas_exemplo = list(csv.reader(f))[1:4]
            for n, campos in enumerate(linhas_exemplo, start=2):
                for i, valor in enumerate(campos, start=1):
                    celula = aba.cell(row=n, column=i, value=valor)
                    celula.fill = EXEMPLO
        aba.cell(row=1, column=len(colunas) + 2, value="<- escreva a partir da linha 2; "
                 "as amarelas são exemplo e o importador descarta").font = Font(italic=True, size=9)

    saida.parent.mkdir(parents=True, exist_ok=True)
    wb.save(saida)
    print(f"gerado {saida}")
    print(f"  {len(perguntar)} abas + LEIA-ME, cabeçalhos lidos do _modelo e travas lidas do carregador")
    if partir_de:
        de_partida = [b for b in perguntar if de_onde(b) == "partida"]
        ja_minhas = [b for b in perguntar if de_onde(b) == "propria"]
        print(f"  {len(de_partida)} aba(s) pré-preenchidas com as linhas de {partir_de}, para revisar: "
              f"{', '.join(de_partida) or '-'}")
        if ja_minhas:
            print(f"  {len(ja_minhas)} aba(s) com o que {slug} já tem hoje: {', '.join(ja_minhas)}")
        print(f"  nada fica ligado à outra empresa: o que voltar preenchido vira dado próprio de {slug}")
    print(f"  exemplos copiados de {referencia}" if referencia.is_dir() else
          f"  sem exemplos: {referencia} não existe")
    print(f"\nDepois de preenchido:\n"
          f"  python -I scripts/importar_formulario.py {saida} {pasta_empresas} {slug}")


if __name__ == "__main__":
    main()
