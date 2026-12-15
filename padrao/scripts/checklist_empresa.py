"""Lista, passo a passo, tudo que o robo precisa para rodar uma empresa, e diz o que ja existe.

Nao imprime nenhum segredo: de login, senha e chaves de API mostra so "preenchido" ou "VAZIO".

Uso:  python -I scripts/checklist_empresa.py <raiz do projeto> [nome da cooperativa no card]
Ex.:  python -I scripts/checklist_empresa.py projeto/auto_cadastros VALLE
Sai com codigo 1 se algum passo obrigatorio estiver faltando.
"""
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OBRIGATORIO, DEPOIS = "obrigatorio", "pode vir depois"
ABAS_PROMPT = ("ESCOLHA_TABELA", "TABELAS_CRM", "EXCECOES", "REGIONAL", "AJUSTES")


def sem_acento(t):
    return unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper().strip()


def ler_env(raiz):
    valores = {}
    arq = raiz / ".env"
    if arq.exists():
        for linha in arq.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.strip().startswith("#"):
                c, v = linha.split("=", 1)
                valores[c.strip().lower()] = v.strip().strip('"').strip()
    return valores


class Lista:
    def __init__(self):
        self.passos = []

    def passo(self, numero, titulo, quem, onde, situacao, detalhe, nivel=OBRIGATORIO):
        self.passos.append((numero, titulo, quem, onde, situacao, detalhe, nivel))

    def mostrar(self):
        bloco_atual = None
        for n, titulo, quem, onde, ok, detalhe, nivel in self.passos:
            bloco = n.split(".")[0]
            if bloco != bloco_atual:
                bloco_atual = bloco
                print(f"\n{BLOCOS[bloco]}")
                print("-" * 100)
            marca = {True: "[ok]   ", False: "[FALTA]", None: "[ver]  "}[ok]
            print(f" {marca} {n:5} {titulo}")
            print(f"{'':16}quem fornece: {quem}")
            print(f"{'':16}onde entra:   {onde}")
            print(f"{'':16}situacao:     {detalhe}")
            if ok is False and nivel == DEPOIS:
                print(f"{'':16}              (nao trava o start: {nivel})")

    def faltando_obrigatorio(self):
        return [n for n, *_, ok, _, nivel in [(p[0], p[1], p[2], p[3], p[4], p[5], p[6]) for p in self.passos]
                if ok is False and nivel == OBRIGATORIO]


BLOCOS = {
    "1": "BLOCO 1 - ACESSO (sem isto o robo nem entra no CRM)",
    "2": "BLOCO 2 - CONFIGURACAO DO CRM (sem isto ele entra e nao acha card)",
    "3": "BLOCO 3 - REGRAS DE NEGOCIO (sem isto ele acha o card e nao sabe conferir)",
    "4": "BLOCO 4 - VALIDACAO (sem isto ninguem sabe se esta certo)",
}


def main():
    if len(sys.argv) < 2:   # sem a raiz, antes saia um traceback em vez do modo de usar
        raise SystemExit(__doc__)
    raiz = Path(sys.argv[1]).resolve()
    if not raiz.is_dir():
        raise SystemExit(f"nao achei a pasta do projeto: {raiz}")
    cooperativa = sys.argv[2] if len(sys.argv) > 2 else ""
    env = ler_env(raiz)
    L = Lista()

    print(f"Projeto: {raiz}")
    print(f"Associacao conferida: {cooperativa or '(nenhuma informada)'}")

    # ---------------- BLOCO 1: acesso
    nome = env.get("empresa", "")
    L.passo("1.1", "Nome exato da empresa na tela 'selecione a empresa'", "print da tela do CRM, copiado letra por letra",
            ".env -> empresa=", bool(nome), f"'{nome}'" if nome else "nao definido (.env ausente ou sem a linha)")
    L.passo("1.2", "Usuario e senha do robo COM acesso a essa empresa", "TI / administrador do PowerCRM",
            ".env -> login= e password=", bool(env.get("login") and env.get("password")),
            "preenchido" if env.get("login") and env.get("password") else "VAZIO")
    L.passo("1.3", "Endereco do PowerCRM", "ja conhecido, igual para todas as empresas", ".env -> powercrm=",
            True, env.get("powercrm", "padrao https://app.powercrm.com.br/"))
    L.passo("1.4", "Chaves de IA e senha do /admin", "ja existentes, nao mudam por empresa",
            ".env -> api_gpt, anthropic_api_key, admin_senha",
            bool(env.get("api_gpt") or env.get("anthropic_api_key")),
            "preenchido" if env.get("api_gpt") or env.get("anthropic_api_key") else "VAZIO")

    # ---------------- BLOCO 2: configuracao do CRM
    cfg = (raiz / "robo" / "config.py").read_text(encoding="utf-8") if (raiz / "robo" / "config.py").exists() else ""
    funil = re.search(r'FUNIL_VENDAS\s*=\s*"([^"]+)"', cfg)
    tags = re.search(r'TAGS_ANALISAR\s*=\s*\[([^\]]+)\]', cfg)
    vist = re.search(r'VISTORIA\s*=\s*\[([^\]]+)\]', cfg)
    analistas = re.search(r"NOMES_ANALISTAS\s*=\s*\[(.*?)\]", cfg, re.S)
    liberadas = re.search(r"ANALISTAS_LIBERADAS\s*=\s*\{([^}]+)\}", cfg)
    L.passo("2.1", "Codigo do funil de vendas da empresa", "URL do funil no CRM: ...pipeline?funnel=<codigo>",
            "robo/config.py -> FUNIL_VENDAS", bool(funil),
            f"{funil.group(1)} (fixo no codigo: hoje so cabe UMA empresa)" if funil else "nao encontrado")
    L.passo("2.2", "Codigos das tags de entrada (quais cards o robo olha)", "URL do funil filtrado por tag: &tagDynamic=",
            "robo/config.py -> TAGS_ANALISAR", bool(tags),
            f"{tags.group(1).strip()} (PENDENCIAS LEVES, CADASTRO COMPLETO)" if tags else "nao encontrado")
    L.passo("2.3", "Codigos das etapas de vistoria", "URL do funil filtrado: &inspection=",
            "robo/config.py -> VISTORIA", bool(vist),
            f"{vist.group(1).strip()} (Em aprovacao, Retornadas)" if vist else "nao encontrado")
    n_analistas = len(re.findall(r'"', analistas.group(1))) // 2 if analistas else 0
    L.passo("2.4", "Nome de TODAS as analistas da empresa", "lista de tags de analista no CRM",
            "robo/config.py -> NOMES_ANALISTAS", n_analistas > 0,
            f"{n_analistas} nomes. Analista nova fora da lista = o robo abre os cards dela")
    L.passo("2.5", "Quais analistas o robo pode atender", "decisao da gestao",
            "robo/config.py -> ANALISTAS_LIBERADAS", bool(liberadas),
            liberadas.group(1).replace('"', "").strip() if liberadas else "nao encontrado")
    reg = (raiz / "robo" / "regras.py").read_text(encoding="utf-8") if (raiz / "robo" / "regras.py").exists() else ""
    fotos = re.search(r"FOTOS_OBRIGATORIAS\s*=\s*\((.*?)\)", reg, re.S)
    L.passo("2.6", "Nome exato dos espacos de foto da vistoria", "tela de vistoria do CRM da empresa",
            "robo/regras.py -> FOTOS_OBRIGATORIAS", bool(fotos),
            f"{len(re.findall(chr(34), fotos.group(1))) // 2} espacos. Nome diferente = 'faltando foto' em todo card"
            if fotos else "nao encontrado")
    L.passo("2.7", "Nome da associacao como aparece no campo 'Cooperativa' do card", "abrir um card e ler o campo",
            "casa com o nome da aba da planilha de vencimentos", bool(cooperativa),
            f"'{cooperativa}'" if cooperativa else "nao informado neste teste")

    # ---------------- BLOCO 3: regras de negocio
    planilha = raiz / "BASE REGRAS ROBO CADASTRO.xlsx"
    abas = {}
    if planilha.exists():
        from openpyxl import load_workbook
        wb = load_workbook(planilha, read_only=True, data_only=True)
        for n in wb.sheetnames:
            abas[n] = sum(1 for r in wb[n].iter_rows(min_row=2, values_only=True) if any(c is not None for c in r))
    def aba(nome):
        return abas.get(nome, 0)

    L.passo("3.1", "Tabelas cadastradas no CRM: regional, codigo, nome exato, cota %",
            "select 'Cotacoes -> Planos' de um card, copiado inteiro, por regional",
            f"aba TABELAS_CRM da {planilha.name}", aba("TABELAS_CRM") > 0,
            f"{aba('TABELAS_CRM')} linhas. E o bloco que trava tudo: a IA nao tem para que codigo apontar")
    aceita = sorted((raiz / "robo" / "regras").glob("tabela_aceitacao*.txt")) if (raiz / "robo" / "regras").exists() else []
    L.passo("3.2", "Tabela de aceitacao: marca, modelo, faixa de ano, categoria e cota",
            "a empresa (PDF ou planilha oficial)", "robo/regras/tabela_aceitacao_<data>.txt", bool(aceita),
            f"{aceita[-1].name}, {len(aceita[-1].read_text(encoding='utf-8').splitlines())} linhas" if aceita else "nao existe")
    pdfs_d = sorted(raiz.glob("*TABELA PRE*DENTRO*.pdf"))
    pdfs_f = sorted(raiz.glob("*TABELA PRE*FORA*.pdf"))
    L.passo("3.3", "Tabela de preco DENTRO: Ouro/Prata/Bronze por faixa + entrada minima", "a empresa",
            "PDF na raiz do projeto", bool(pdfs_d), pdfs_d[0].name if pdfs_d else "nao existe")
    L.passo("3.4", "Tabela de preco FORA", "a empresa", "PDF na raiz do projeto", bool(pdfs_f),
            pdfs_f[0].name if pdfs_f else "nao existe")
    pagina = re.search(r"PAGINA_PRECO\s*=\s*\{([^}]*)\}", reg)
    L.passo("3.5", "De que pagina do PDF sai cada codigo de tabela", "conferencia manual, uma vez por PDF",
            "robo/regras.py -> PAGINA_PRECO", False if (pagina and pagina.group(1).count(":") < 2) else bool(pagina),
            f"{{{pagina.group(1).strip()}}}: so {pagina.group(1).count(':')} codigo mapeado, o resto nao confere mensalidade"
            if pagina else "nao encontrado")
    L.passo("3.6", "Regional: cidades DENTRO, estados aceitos, cidades nao cobertas",
            "gestor comercial da empresa", f"aba REGIONAL da {planilha.name}", aba("REGIONAL") > 0,
            f"{aba('REGIONAL')} linhas")
    L.passo("3.7", "Ordem de decisao: qual criterio manda em qual", "gestor comercial + analista experiente",
            f"aba ESCOLHA_TABELA da {planilha.name}", aba("ESCOLHA_TABELA") > 0, f"{aba('ESCOLHA_TABELA')} linhas")
    L.passo("3.8", "Excecoes ja decididas (documento x tabela de aceitacao)", "analista experiente",
            f"aba EXCECOES da {planilha.name}", aba("EXCECOES") > 0, f"{aba('EXCECOES')} linhas")
    L.passo("3.9", "Ajustes dos gestores, com data de inicio e fim", "comunicados da gestao",
            f"aba AJUSTES da {planilha.name}", aba("AJUSTES") > 0, f"{aba('AJUSTES')} linhas")

    venc = sorted(raiz.glob("VENCIMENTOS DAS ASSOCIA*.xlsx"))
    situacao_venc, detalhe_venc = False, "planilha de vencimentos nao existe"
    if venc:
        from openpyxl import load_workbook
        wb = load_workbook(venc[0], read_only=True, data_only=True)
        alvo = next((n for n in wb.sheetnames if cooperativa and sem_acento(n) in sem_acento(cooperativa)), None)
        if not cooperativa:
            situacao_venc, detalhe_venc = None, f"{venc[0].name}: {len(wb.sheetnames)} abas; informe a cooperativa para conferir a dela"
        elif alvo:
            ultimas = [r[0] for r in wb[alvo].iter_rows(min_row=2, values_only=True) if r and hasattr(r[0], "year")]
            fim = max(ultimas).date() if ultimas else None
            situacao_venc = bool(fim and fim >= date.today())
            detalhe_venc = f"aba '{alvo}' vai ate {fim:%d/%m/%Y}" + ("" if situacao_venc else " - JA VENCEU: o robo passa a deduzir")
        else:
            detalhe_venc = f"nenhuma aba casa com '{cooperativa}' (a aba precisa estar contida no campo Cooperativa do card)"
    L.passo("3.10", "Calendario de vencimentos da associacao, com as antecipacoes marcadas", "financeiro da empresa",
            "aba com o nome da associacao na planilha VENCIMENTOS", situacao_venc, detalhe_venc)

    fixas = {"estados negados": r"UF_NEGADAS\s*=", "cidades de PE isentas de rastreador": r"PE_ISENTAS\s*=",
             "cilindrada que obriga rastreador": r"cc\s*>\s*501", "idade maxima do veiculo": r"limite\s*=\s*30",
             "valor que obriga rastreador": r"150_000", "excecao BYD": r'"BYD"'}
    achadas = [k for k, p in fixas.items() if re.search(p, reg)]
    L.passo("3.11", "Regras numericas que hoje estao DENTRO do codigo", "gestor comercial (confirmar se valem na empresa nova)",
            "robo/regras.py (precisa de alteracao de codigo)", len(achadas) == len(fixas),
            f"{len(achadas)} de {len(fixas)} achadas: {', '.join(achadas)}")
    L.passo("3.12", "O que cada plano cobre (Ouro/Prata/Bronze)", "a empresa", "nao existe lugar no robo ainda",
            False, "nao existe em nenhum arquivo; no PDF de preco e imagem", nivel=DEPOIS)

    # ---------------- BLOCO 4: validacao
    L.passo("4.1", "Cards reais ja conferidos a mao, com o resultado esperado", "analista experiente da empresa",
            f"aba CASOS_TESTE da {planilha.name}", aba("CASOS_TESTE") >= 20,
            f"{aba('CASOS_TESTE')} casos (meta: 30 a 50 por empresa)")
    L.passo("4.2", "Rodar a regressao do projeto", "ninguem: e comando", "python -m robo.testar_feedback", None,
            "rodar depois de qualquer mudanca de regra")
    L.passo("4.3", "Conferir 10 cards reais da empresa em modo so leitura", "ninguem: e comando",
            "python -m robo.lote", None, "comparar com o que a analista decidiria")
    L.passo("4.4", "Perguntas guardadas, sem resposta", "gestao", f"aba PENDENCIAS da {planilha.name}",
            None, f"{aba('PENDENCIAS')} pendencias abertas", nivel=DEPOIS)

    L.mostrar()
    faltam = [p[0] for p in L.passos if p[4] is False and p[6] == OBRIGATORIO]
    depois = [p[0] for p in L.passos if p[4] is False and p[6] == DEPOIS]
    print("\n" + "=" * 100)
    print(f"Obrigatorios faltando: {len(faltam)}" + (f" -> {', '.join(faltam)}" if faltam else " (nenhum)"))
    print(f"Pode vir depois:       {len(depois)}" + (f" -> {', '.join(depois)}" if depois else ""))
    print("Empresa com passo obrigatorio faltando nao sobe em producao.")
    return 1 if faltam else 0


if __name__ == "__main__":
    raise SystemExit(main())
