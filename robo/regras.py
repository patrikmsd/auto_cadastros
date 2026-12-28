"""Conferências feitas por código, sem IA. Cada uma devolve (status, detalhe).

status: OK · DIVERGENTE (erro no card) · ALERTA (precisa de olho humano) · NAO_VERIFICAVEL (falta dado)
"""
import json
import re
import unicodedata
from datetime import date

from openpyxl import load_workbook

from . import config, regras_empresa

PLANILHA = config.RAIZ / "BASE REGRAS ROBO CADASTRO.xlsx"
UF = {"Acre": "AC", "Alagoas": "AL", "Amapá": "AP", "Amazonas": "AM", "Bahia": "BA", "Ceará": "CE", "Distrito Federal": "DF",
      "Espírito Santo": "ES", "Goiás": "GO", "Maranhão": "MA", "Mato Grosso": "MT", "Mato Grosso do Sul": "MS",
      "Minas Gerais": "MG", "Pará": "PA", "Paraíba": "PB", "Paraná": "PR", "Pernambuco": "PE", "Piauí": "PI",
      "Rio de Janeiro": "RJ", "Rio Grande do Norte": "RN", "Rio Grande do Sul": "RS", "Rondônia": "RO", "Roraima": "RR",
      "Santa Catarina": "SC", "São Paulo": "SP", "Sergipe": "SE", "Tocantins": "TO"}
UF_NEGADAS = {"AC", "AP", "AM", "PA", "RO", "RR"}
# DOC: motos em PE têm rastreador obrigatório, exceto nestas cidades
PE_ISENTAS = {"CARNAIBA", "FLORES", "TRIUNFO", "AFOGADOS DA INGAZEIRA", "TABIRA", "TRINDADE", "ARARIPINA", "BODOCO", "EXU",
              "GRANITO", "IPUBI", "MOREILANDIA", "OURICURI", "SANTA CRUZ", "SANTA FILOMENA", "PARNAMIRIM", "SALGUEIRO",
              "TERRA NOVA", "PETROLINA", "QUIXABA", "ITAPETIM", "SAO JOSE DO EGITO", "BREJINHO", "SERTANIA",
              "SANTA TEREZINHA", "SANTA CRUZ DO CAPIBARIBE", "TUPARETAMA"}
# fotos que precisam existir na vistoria (procura pelo começo do nome que o CRM mostra)
FOTOS_OBRIGATORIAS = ("Documento CNH", "Documento do veículo", "Comprovante de endereço", "Número do chassi",
                      "Frente", "Traseira", "Painel com registro e km")
FOTOS_DOCUMENTO = ("Documento CNH", "Documento do veículo", "Comprovante de endereço")


# letras russas e gregas iguais às nossas na tela: sem trocar, elas sumiriam ("JACIРО" com o О russo viraria "JACI")
IGUAIS_NA_TELA = str.maketrans("АВЕКМНОРСТУХІЈЅаеорсухіјѕΑΒΕΖΗΙΚΜΝΟΡΤΥΧ", "ABEKMHOPCTYXIJSaeopcyxijsABEZHIKMNOPTYX")


def sem_acento(texto):
    return unicodedata.normalize("NFKD", (texto or "").translate(IGUAIS_NA_TELA)).encode("ascii", "ignore").decode().upper().strip()


def brl(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def reais(texto):
    m = re.search(r"R\$\s*([\d.]+,\d{2})", texto or "")
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


def _regional_planilha():
    """(UF, CIDADE sem acento) -> regra. A mesma fonte que foi para o prompt: CSV da empresa ou a planilha."""
    if regras := regras_empresa.regras_da_empresa():
        return {(str(uf), sem_acento(str(cidade))): str(regra) for uf, cidade, regra in regras.regional}
    wb = load_workbook(PLANILHA, read_only=True, data_only=True)
    linhas = list(wb["REGIONAL"].iter_rows(min_row=2, values_only=True))
    return {(str(uf), sem_acento(str(cidade))): str(regra) for nivel, uf, cidade, regra in linhas if nivel == "CIDADE"}


VENCIMENTOS = next(iter(sorted(config.RAIZ.glob("VENCIMENTOS DAS ASSOCIA*.xlsx"))), None)


def data_do_card(card):
    """Data de referência do vencimento: o dia em que o card foi criado (cotação), não o dia da análise.
    Analisar dias depois não pode mudar o que estava liberado quando o consultor cadastrou."""
    try:
        d, m, a = map(int, str(card.get("criado_em") or "")[:10].split("/"))
        return date(a, m, d)
    except ValueError:
        return None


def _antecipacao(resto):
    """Linha marcada ANTECIPAÇÃO na planilha de vencimentos: exceção que só vale com autorização da diretoria.
    Só a marcação curta ao lado da data conta; o parágrafo de instrução no meio da aba também diz 'antecipação'."""
    return any("ANTECIPA" in sem_acento(str(c)).upper() and len(str(c).strip()) < 40 for c in resto if c)


def vencimento_liberado(cooperativa, hoje=None):
    """Planilha VENCIMENTOS DAS ASSOCIAÇÕES: aba da associação (ANCORE, VALLE...), última DATA LIBERAÇÃO ≤ hoje.
    Linha marcada ANTECIPAÇÃO não é o vencimento liberado do período: é exceção, só com autorização da diretoria.
    Devolve (dia "10"/"25", "25/11", data da linha[, nota]) ou None."""
    if not VENCIMENTOS:
        return None
    hoje = hoje or date.today()
    wb = load_workbook(VENCIMENTOS, read_only=True, data_only=True)
    aba = next((n for n in wb.sheetnames if sem_acento(n) in sem_acento(cooperativa)), None)
    if not aba:
        return None
    escolhida, linhas, excecoes = None, [], []
    for linha in wb[aba].iter_rows(min_row=2, values_only=True):
        if len(linha) < 2:  # aba com linha vazia (PLENA, 7 MARES) devolve tupla curta
            continue
        liberacao, venc, resto = linha[0], linha[1], linha[2:]
        if liberacao is None or venc is None:
            continue
        if isinstance(liberacao, str):  # na aba ANCORE as datas estão como texto "10/01/2026"
            try:
                d, m, a = map(int, liberacao.strip().split("/"))
                liberacao = date(a, m, d)
            except ValueError:
                continue
        liberacao = liberacao.date() if hasattr(liberacao, "date") else liberacao
        if not isinstance(liberacao, date):
            continue
        # "25/02" digitado sem o ano vira data no Sheets (MASTER, PLENA: 2025-02-25). Vale o dia e o mês, não o ano.
        venc = f"{venc:%d/%m}" if hasattr(venc, "year") else str(venc)
        if _antecipacao(resto):  # exceção: fora do calendário normal e fora do padrão mensal deduzido
            excecoes.append((liberacao, venc))
            continue
        linhas.append((liberacao, venc))
        if liberacao <= hoje and (escolhida is None or liberacao > escolhida[2]):
            escolhida = (venc.split("/")[0], venc, liberacao)
    # planilha que acabou (última liberação há mais de 16 dias e nenhuma futura): segue o padrão mensal dela.
    # Ex.: ANCORE termina em 22/10/2026 → 10/12; em 19/11 o liberado é 10/11 → 25/12 (o que a Barbara usa)
    if escolhida and (hoje - escolhida[2]).days > 16 and not any(lib > hoje for lib, _ in linhas):
        deduzida = _seguir_padrao(linhas, hoje)
        if deduzida:
            lib, venc = deduzida
            return (venc.split("/")[0], venc, lib, f"deduzido: a planilha de vencimentos termina em {escolhida[2]:%d/%m/%Y}; "
                    f"seguindo o padrão dela, desde {lib:%d/%m/%Y} o liberado é {venc}. Atualize a planilha")
    # antecipação aberta depois da última liberação normal: o analista precisa saber que ela existe
    aberta = max((e for e in excecoes if e[0] <= hoje), default=None)
    if escolhida and aberta and aberta[0] > escolhida[2]:
        return escolhida + (f"a planilha marca ANTECIPAÇÃO desde {aberta[0]:%d/%m/%Y} → {aberta[1]}, "
                            "que só vale com autorização da diretoria anexada ao contrato",)
    return escolhida


def _mais_meses(d, k):
    m = d.month - 1 + k
    return date(d.year + m // 12, m % 12 + 1, min(d.day, 28))


def _seguir_padrao(linhas, hoje):
    """As linhas do último mês da planilha, repetidas mês a mês até hoje: (liberação, "dd/mm" do vencimento) ou None."""
    try:
        ultimo = max(lib for lib, _ in linhas)
        ciclo = [(lib, venc) for lib, venc in linhas if (lib.year, lib.month) == (ultimo.year, ultimo.month)]
        melhor = None
        for k in range(1, 13):
            for lib, venc in ciclo:
                dia, mes = map(int, venc.split("/")[:2])
                nova = date(lib.year + (lib.month - 1 + k) // 12, (lib.month - 1 + k) % 12 + 1, lib.day)
                if nova <= hoje and (melhor is None or nova > melhor[0]):
                    v = _mais_meses(date(2000, mes, 1), k)
                    melhor = (nova, f"{dia:02d}/{v.month:02d}")
        return melhor
    except (ValueError, TypeError):
        return None


PAGINA_PRECO = {"01": 1}  # código da tabela do CRM → página do PDF de preço (1 = VEÍCULOS LEVES). Outras: a mapear


def _conferir_mensalidade(card, valor, regional_cidade):
    from . import precos

    planos = card.get("_planos") or {}
    codigo = (re.match(r"(\d{2})", card.get("_tabela_no_card", "")) or [None, None])[1]
    if codigo is None:  # empresa sem código no CRM (VALLE): "LEVES (4%)"/"LEVES (5%)" é a mesma tabela que a 01
        from .decidir_tabela import nome_base

        if nome_base(card.get("_tabela_no_card", "")) == "LEVES" and re.search(r"\((4|5)%\)", card.get("_tabela_no_card", "")):
            codigo = "01"
    if not planos or not valor:
        return ("NAO_VERIFICAVEL", "planos ou valor protegido não lidos no card")
    if codigo not in PAGINA_PRECO:
        return ("NAO_VERIFICAVEL", f"tabela {card.get('_tabela_no_card')}: preço ainda não mapeado no PDF")
    regional = "DENTRO" if regional_cidade.startswith("DENTRO") else "FORA"
    faixa, tabela = precos.preco(regional, valor, PAGINA_PRECO[codigo])
    if not faixa:
        return ("NAO_VERIFICAVEL", f"faixa de R$ {brl(valor)} não encontrada no PDF {regional}")
    difs = {p: round(planos[p] - faixa[p.lower()], 2) for p in ("OURO", "PRATA", "BRONZE") if p in planos}
    texto = " · ".join(f"{p.title()} R$ {brl(planos[p])} (PDF {brl(faixa[p.lower()])})" for p in difs)
    fonte = f"{tabela['arquivo']} pág. {tabela['pagina']}, faixa R$ {brl(faixa['de'])}–{brl(faixa['ate'])}"
    if all(d == 0 for d in difs.values()):
        return ("OK", f"{texto} · {fonte}")
    if len(set(difs.values())) == 1:  # mesma diferença em todos os planos: típico de ajuste dos gestores
        d = next(iter(difs.values()))
        return ("ALERTA", f"todos os planos R$ {brl(abs(d))} {'acima' if d > 0 else 'abaixo'} do PDF: ajuste não cadastrado "
                          f"na aba AJUSTES ou tabela desatualizada? {texto} · {fonte}")
    return ("DIVERGENTE", f"diferença varia entre os planos: {texto} · {fonte}")


def tipo(card):
    t = card["tipo_veiculo"].lower()
    return "moto" if "moto" in t else "caminhao" if "caminh" in t else "leve"


def cilindrada(card):
    """Vale o número do nome do modelo (CG 160 → 160), não a cc real."""
    modelo = re.sub(r"\b(19|20)\d{2}\b", "", card["veiculo"].split(",", 1)[-1])
    m = re.search(r"(?<![\d.,])(\d{2,4})(?![\d.,])", modelo)  # pega "750" em "NC 750X", ignora "1.0" e anos
    return int(m.group(1)) if m else None


def verificar(card, pasta_fotos=None, ler_fotos=True):
    r = {}
    valor = reais(card["valor_protegido"])
    fipe = reais(card["valor_fipe"])
    uf = UF.get(card["estado_circulacao"], card["estado_circulacao"])
    cidade = sem_acento(card["cidade_circulacao"])
    regional_cidade = _regional_planilha().get((uf, cidade), "")

    # 1. local de circulação autorizado
    if uf in UF_NEGADAS:
        r["regional_autorizada"] = ("DIVERGENTE", f"{uf}: estado não autorizado para cadastro")
    elif "NÃO COBERTA" in regional_cidade:
        r["regional_autorizada"] = ("DIVERGENTE", f"{card['cidade_circulacao']}/{uf}: {regional_cidade}")
    elif not uf:
        r["regional_autorizada"] = ("NAO_VERIFICAVEL", "estado de circulação não lido")
    else:
        r["regional_autorizada"] = ("OK", f"{card['cidade_circulacao']}/{uf}" + (f" · {regional_cidade}" if regional_cidade else ""))

    # 2. valor protegido × FIPE (depreciação de 30% só com motivo: sinistro, chassi remarcado, leilão)
    depreciado = card.get("_depreciacao") not in ("", "Selecione", None)
    if not (valor and fipe):
        r["valor_protegido"] = ("NAO_VERIFICAVEL", "valor FIPE ou protegido não lido")
    elif depreciado:
        r["valor_protegido"] = (("OK" if abs(valor - fipe * 0.7) < 1 else "ALERTA"),
                                f"depreciação '{card['_depreciacao']}': protegido R$ {brl(valor)} · FIPE R$ {brl(fipe)}")
    else:
        r["valor_protegido"] = (("OK" if abs(valor - fipe) < 1 else "DIVERGENTE"), f"protegido R$ {brl(valor)} · FIPE R$ {brl(fipe)}")

    # 2b. mensalidade de cada plano × tabela de preço (PDF) da regional, pela faixa do valor protegido
    r["mensalidade"] = _conferir_mensalidade(card, valor, regional_cidade)

    # 3. dia de vencimento
    dia = card.get("_dia_vencimento", "")
    liberado = vencimento_liberado(card.get("cooperativa", ""), data_do_card(card))
    regra = f"planilha: liberação desde {liberado[2]:%d/%m/%Y} → 1º vencimento {liberado[1]} (dia {liberado[0]})" if liberado else ""
    if liberado and len(liberado) > 3:
        regra += f" · {liberado[3]}"
    if dia in ("", "Selecione"):
        r["dia_vencimento"] = ("NAO_VERIFICAVEL", "não preenchido" + (f" · {regra}" if regra else ""))
    elif dia not in ("10", "25"):
        r["dia_vencimento"] = ("DIVERGENTE", f"dia {dia} (só 10 ou 25)")
    elif liberado and dia != liberado[0]:
        r["dia_vencimento"] = ("ALERTA", f"dia {dia} no card · {regra} · outro dia só com antecipação autorizada pela diretoria")
    else:
        r["dia_vencimento"] = ("OK", f"dia {dia}" + (f" · {regra}" if regra else ""))

    # 4. combustível e câmbio obrigatórios
    from . import formatar  # aqui dentro: formatar usa este módulo

    for campo in ("combustivel", "cambio"):
        v = card.get(campo, "")
        r[campo] = ("NAO_VERIFICAVEL", "vazio (obrigatório)") if v in ("", "Selecione") else ("OK", v)
    if certo := formatar.fora_do_formato("vhclFuel", card.get("combustivel", "")):
        r["combustivel"] = ("ALERTA", f"no card {card['combustivel']}: no sistema o certo é {certo}")

    # 5. idade do veículo
    try:
        ano = int(card["ano_fabricacao"])
        idade = date.today().year - ano
        limite = 30 if tipo(card) == "caminhao" else 20
        r["idade"] = (("ALERTA", f"{idade} anos: só com autorização da diretoria (Flat)") if idade > limite else ("OK", f"{idade} anos"))
    except ValueError:
        r["idade"] = ("NAO_VERIFICAVEL", "ano de fabricação não lido")

    # 6. rastreador obrigatório
    motivos = []
    cc = cilindrada(card) if tipo(card) == "moto" else None
    if tipo(card) == "moto":
        if cc and cc > 501:
            motivos.append(f"moto de {cc}cc (> 501cc)")
        if uf == "PE" and cidade not in PE_ISENTAS:
            motivos.append("moto em Pernambuco (cidade não isenta)")
        if "RIBEIRÃO PRETO" in regional_cidade or "SP2 FORA" in regional_cidade:
            motivos.append(f"moto na regional {regional_cidade.split(' –')[0]}")
    elif valor and valor > 150_000:
        motivos.append("valor acima de R$150 mil")
    if tipo(card) == "leve" and "SP2 FORA" in regional_cidade and valor and valor >= 75_000:
        motivos.append("carro ≥ R$75 mil no SP2 FORA")
    rastreador = reais(card.get("_rastreador_no_card"))
    if "BYD" in card["veiculo"].upper():
        r["rastreador"] = ("ALERTA", "BYD não leva rastreador: conferir se está como 'adequação rastreador'")
    elif motivos:
        r["rastreador"] = (("OK" if rastreador else "DIVERGENTE"),
                           f"obrigatório ({'; '.join(motivos)}) · no card: {card.get('_rastreador_no_card') or '?'}")
    else:
        r["rastreador"] = ("OK", "não obrigatório")

    # 7. fotos da vistoria
    if pasta_fotos and (pasta_fotos / "fotos.json").exists():
        fotos = json.loads((pasta_fotos / "fotos.json").read_text(encoding="utf-8"))
        rotulos = [f["rotulo"] for f in fotos]
        faltando = [o for o in FOTOS_OBRIGATORIAS if not any(rt.startswith(o) for rt in rotulos)]
        r["fotos_obrigatorias"] = (("DIVERGENTE", "faltando: " + ", ".join(faltando)) if faltando else ("OK", f"{len(fotos)} fotos"))
        if ler_fotos:
            r["fotos_documento"] = _ler_documentos(pasta_fotos, fotos)
    elif pasta_fotos is not None:  # card real sem fotos baixadas (nos cards simulados não há fotos)
        r["fotos_obrigatorias"] = ("NAO_VERIFICAVEL", "fotos não baixadas")
    return r


def _ler_documentos(pasta_fotos, fotos):
    """OCR local rápido: foto de documento com quase nenhum texto provavelmente não mostra o documento."""
    import cv2
    from .motor_ocr import RapidOCR

    from .ocr import ler_imagem

    ocr = RapidOCR()
    suspeitas = []
    for f in fotos:
        if not f["rotulo"].startswith(FOTOS_DOCUMENTO):
            continue
        img = ler_imagem(pasta_fotos / f["arquivo"])
        if img is None:
            continue
        linhas = max(len(ocr(g)[0] or []) for g in (img, cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)))
        if linhas < 5:
            suspeitas.append(f"{f['rotulo']} ({linhas} linhas de texto)")
    if suspeitas:
        return ("ALERTA", "pouco ou nenhum texto, pode estar sem documento ou ilegível: " + "; ".join(suspeitas))
    return ("OK", "documentos com texto legível")
