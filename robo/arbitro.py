"""Quem tem razão, o card ou o documento? O robô só preenche e só acusa erro quando tem PROVA.

Uma leitura sozinha não prova nada: a IA troca letra ("HELLEN") e o OCR lê G como 6. Aqui entram TODAS as leituras de um
campo e sai uma decisão:
  ok        o card está certo
  sugerido  o card está vazio e o valor tem prova        → entra no "Preencher tudo"
  diverge   o documento, com prova, diz outra coisa      → botão "usar o do documento"
  conferir  só leitura fraca, ou nenhuma                 → a analista olha

Leitura = {"v": valor, "de": origem, "conf": nitidez do OCR (0 a 1), "doc": rótulo da foto}. Origens:
  pdf      texto do próprio PDF (CRLV digital)                     prova
  faixa    linha lida por máquina no verso da CNH (dígito certo)   prova
  ocr      OCR local da foto                                       prova se nítido (FORTE)
  ia       a IA olhando a foto                                     prova se o dígito verificador fecha (CPF, CNH, renavam)
  gravado  chassi gravado no carro                                 sozinho nunca prova, só confirma
Duas origens lendo o mesmo valor também são prova. Leitura impossível (dígito que não fecha, chassi fora do padrão) nem entra.

Medido em 28/12/2026 em 38 cards terminados, contra o que as analistas salvaram no CRM (mesmas fotos e mesma leitura da IA,
código antigo × este): acerto 97,6% → 99,7% · valor inventado no "Preencher tudo" 11 → 0 · acusou à toa 7 → 1 · deixou passar
4 → 0. Testes: python -m robo.testar_arbitro. O número do dia a dia sai nos evals (robo/evals.py).
"""
import re
import unicodedata
from datetime import date

from rapidfuzz.distance import Levenshtein

from . import formatar, incertezas
from .regras import sem_acento

VERSAO = "28/12/2026"  # mudou uma regra que decide valor? Mude a data: os evals (robo/evals.py) contam o acerto por versão
CAMPOS = {"nome": "clntFullName", "cpf": "clntRegistration", "cnh": "clntCNH",
          "placa": "vhclPlates", "chassi": "vhclChassi", "renavam": "vhclRenavam"}
# nitidez mínima do OCR para valer sozinho, medida nos cards: chassi e placa não têm dígito verificador e abaixo de 0,98 o
# OCR já erra; em CPF, CNH e renavam a conta barra a leitura errada
FORTE = {"chassi": 0.98, "placa": 0.98, "nome": 0.95, "cpf": 0.90, "cnh": 0.90, "renavam": 0.90}
COM_DIGITO = ("cpf", "cnh", "renavam")
CHASSI = re.compile(r"[A-HJ-NPR-Z0-9]{13}\d{4}")
PLACA = re.compile(r"[A-Z]{3}\d[A-Z0-9]\d{2}")
ANO_CHASSI = "ABCDEFGHJKLMNPRSTVWXY123456789"  # 10º caractere: A = 1980 ... 9 = 2009, A = 2010 (volta a cada 30 anos)
# 3 primeiros caracteres do chassi = a fábrica. Só serve para confirmar o card; fábrica fora da lista não acusa ninguém
FABRICA = {"9BW": "VOLKSWAGEN", "8AW": "VOLKSWAGEN", "9BD": "FIAT", "8AP": "FIAT", "988": "FIAT JEEP RAM", "9BG": "CHEVROLET",
           "8AG": "CHEVROLET", "9BF": "FORD", "8AF": "FORD", "9BR": "TOYOTA", "8AJ": "TOYOTA", "93H": "HONDA", "9C2": "HONDA",
           "9C6": "YAMAHA", "9BH": "HYUNDAI", "95P": "HYUNDAI", "93Y": "RENAULT", "935": "CITROEN", "936": "PEUGEOT",
           "94D": "NISSAN", "93X": "MITSUBISHI", "9BM": "MERCEDES", "9BV": "VOLVO", "92T": "BAJAJ", "96P": "KAWASAKI"}
PREPOSICOES = ("DE", "DA", "DO", "DAS", "DOS", "E")
SEM_VALOR = ("não encontrado", "não lido", "número de enfeite")
LEITURA_FRACA, SO_A_IA = "leitura fraca: confira no documento", "só a IA leu: confira no documento"
DE_ONDE = {"pdf": "texto do PDF", "faixa": "faixa da CNH", "ocr": "OCR local", "ia": "IA", "gravado": "OCR local"}


def digitos(t):
    return re.sub(r"\D", "", str(t or ""))


def letras(t):
    return re.sub(r"[^A-Z0-9]", "", sem_acento(str(t or "")))


def palavras(nome):
    return re.sub(r"[^A-Z ]", " ", sem_acento(str(nome or ""))).split()


# ---------------- contas: o valor é possível? ----------------

def normal(chave, valor):
    """O valor só com o que conta na comparação. Renavam antigo tem 9 dígitos: completa com zeros até 11."""
    if chave in COM_DIGITO:
        d = digitos(valor)
        return d.zfill(11) if chave == "renavam" and len(d) == 9 else d
    v = letras(valor)
    return v[:-3] if chave == "chassi" and len(v) == 20 and v.endswith("REM") else v  # "...REM" = remarcado


def do_card(chave, valor):
    """O valor digitado no card, pronto para comparar. Renavam sem os zeros da frente é o mesmo renavam."""
    v = normal(chave, valor)
    return v.zfill(11) if v and chave == "renavam" else v


def cnpj_valido(n):
    if len(n) != 14 or n == n[0] * 14:
        return False
    for k, pesos in ((12, "543298765432"), (13, "6543298765432")):
        resto = sum(int(a) * int(p) for a, p in zip(n, pesos)) % 11
        if int(n[k]) != (0 if resto < 2 else 11 - resto):
            return False
    return True


def possivel(chave, v):
    """O dígito verificador fecha (CPF, CNH, renavam) ou o formato é o certo (placa, chassi)?"""
    from .ocr import cpf_valido

    if chave == "chassi":
        return bool(CHASSI.fullmatch(v)) and len(re.findall(r"[A-Z]", v[:11])) >= 2
    if chave == "placa":
        return bool(PLACA.fullmatch(v))
    conta = {"cpf": cpf_valido, "cnh": incertezas.cnh_valida, "renavam": incertezas.renavam_valido}[chave]
    return len(v) == 11 and int(v) > 0 and conta(v)


def ano_bate(chassi, ano):
    """O 10º caractere do chassi é o ano-modelo do card, com 1 ano de folga (há fábrica que grava o de fabricação)."""
    if not ano or len(chassi) != 17 or chassi[9] not in ANO_CHASSI:
        return not ano
    return (ano - 1980 - ANO_CHASSI.index(chassi[9]) + 1) % 30 <= 2


def da_marca(chassi, marca):
    """O código da fábrica no chassi é mesmo o da marca do carro ("VW - VolksWagen" × 9BW)?"""
    return any(m in sem_acento(marca) for m in FABRICA.get(chassi[:3], "").split())


def mercosul(placa):
    """Placa antiga → a mesma no padrão Mercosul (o 2º número vira letra: 0 = A ... 9 = J)."""
    return placa[:4] + "ABCDEFGHIJ"[int(placa[4])] + placa[5:] if re.fullmatch(r"[A-Z]{3}\d{4}", placa) else placa


# ---------------- o que cada texto traz (OCR ou PDF): linhas = [(texto, nitidez)] ----------------

def candidatos(chave, linhas):
    """[(valor, nitidez)] dos valores possíveis, na ordem do documento. Uma linha nunca é colada na outra: era daí que
    saíam chassis que não existem."""
    achados = []
    for texto, conf in linhas:
        t = sem_acento(texto)
        if chave == "chassi":
            for x in dict.fromkeys(re.split(r"[^A-Z0-9]+", t) + [letras(t)]):
                x = re.sub(r"^.*CHASSIS?|^[A-Z]{3}\d[A-Z0-9]\d{2}[A-Z]{2}|^[A-Z]{2}(?=9)", "", x)  # "CHASSI9BD...", "ABC1D23SP93H..."
                x = normal(chave, x)
                if len(x) == 17 and possivel(chave, x) and (x, conf) not in achados:
                    achados.append((x, conf))
        elif chave == "placa":
            achados += [(letras(m), conf) for m in re.findall(r"(?<![A-Z0-9])[A-Z]{3}[- ]?\d[A-Z0-9]\d{2}(?![A-Z0-9])", t)]
        else:
            formato = {"cpf": r"\d{3}\.?\d{3}\.?\d{3}[-/ ]?\d{2}", "cnh": r"\d{11}", "renavam": r"\d{10}-?\d|\d{8}-?\d"}[chave]
            for m in re.findall(rf"(?<!\d)(?:{formato})(?!\d)", t):
                # CPF só com pontuação: 11 números soltos podem ser o registro da CNH ou o renavam
                if possivel(chave, normal(chave, m)) and (chave != "cpf" or not m.isdigit()):
                    achados.append((normal(chave, m), conf))
    return achados


def faixa_da_cnh(linhas):
    """CNH nova: faixa de leitura por máquina no verso, igual à do passaporte. Só vale com o dígito de controle fechando.
    {"cnh": registro, "nascimento": dd/mm/aaaa, "sexo": M/F, "validade": dd/mm/aaaa}"""
    def controle(t):
        return str(sum((int(c) if c.isdigit() else 0) * p for c, p in zip(t, [7, 3, 1] * 5)) % 10)

    lido = {}
    for texto, _ in linhas:
        t = re.sub(r"\s", "", sem_acento(texto))
        m = re.search(r"BRA(\d{9})\D{0,2}(\d{2})(\d)(?!\d)", t)
        if m and controle(m[1] + m[2]) == m[3] and possivel("cnh", m[1] + m[2]):
            lido["cnh"] = m[1] + m[2]
        m = re.search(r"(\d{6})(\d)([MF])(\d{6})(\d)BRA", t)
        if m and controle(m[1]) == m[2] and controle(m[4]) == m[5]:
            seculo = 19 if int(m[1][:2]) > date.today().year % 100 - 16 else 20
            data = lambda x, s: f"{x[4:]}/{x[2:4]}/{s}{x[:2]}"
            lido.update(nascimento=data(m[1], seculo), sexo=m[3], validade=data(m[4], 20))
    return lido


def nomes_no_documento(linhas):
    """{nome sem espaços: [(nitidez, foto) como titular, (nitidez, foto) na filiação]}. Nome quebrado em duas linhas também
    entra. As linhas de cada foto vêm depois de ("\\f", rótulo da foto)."""
    pais, foto, limpas = False, "", []
    for texto, conf in linhas:
        if texto == "\f":
            pais, foto = False, conf
            limpas.append(("", 0, False, foto))
            continue
        t = sem_acento(texto)
        # na CNH, depois do CPF ou do rótulo FILIAÇÃO vêm os nomes dos pais
        pais = pais or "FILIA" in t or bool(re.search(r"\d{3}\.\d{3}\.?\d{3}-?\d{2}", t)) and not re.search(r"[A-Z]{5}", t)
        if "FILIA" in t:
            continue
        t = re.sub(r"^(?:\d\s*E?\s*\d?\s*)?(?:NOME(?:\s*E\s*SOBRENOME)?|SOBRENOME)[\s:/|-]*", "", t)
        so = re.sub(r"[^A-Z]", "", t.replace("0", "O").replace("1", "I")) if len(digitos(t)) <= 2 else ""
        limpas.append((so, conf, pais, foto))
    nomes = {}
    juntas = [(a[0] + b[0], min(a[1], b[1]), a[2] or b[2], b[3]) for a, b in zip(limpas, limpas[1:])
              if len(a[0]) >= 3 and len(b[0]) >= 2]
    for so, conf, e_dos_pais, foto in limpas + juntas:
        if len(so) >= 5:
            lugar = nomes.setdefault(so, [(0, ""), (0, "")])
            lugar[e_dos_pais] = max(lugar[e_dos_pais], (conf, foto))
    return nomes


def linhas_do_pdf(caminho):
    """Texto do PDF digital (CRLV-e): não precisa de OCR e não tem erro de leitura."""
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(str(caminho))
        texto = "\n".join(pdf[i].get_textpage().get_text_range() for i in range(min(len(pdf), 4)))
        pdf.close()
    except Exception:
        return []  # PDF que é só foto, protegido ou quebrado: vale o OCR da imagem
    return [(t, 1.0) for t in texto.splitlines() if t.strip()]


# ---------------- decisões ----------------

def _decisao(st, v, por, leituras=(), **mais):
    return {"st": st, "v": v, "por": por, "leituras": [l for l in leituras if l["v"] == v], **mais}


def decidir(chave, card, leituras, ano=None, carro=(), marca=""):
    """chave = cpf, cnh, placa, chassi ou renavam · ano e marca = do card · carro = placas lidas nas fotos do veículo.
    "olhar" na resposta = vale a pena ler a foto de novo antes de desistir."""
    card = do_card(chave, card)
    lidas = [{**l, "v": v} for l in leituras if (v := normal(chave, l["v"]))]
    if chave == "placa" and PLACA.fullmatch(card):  # "placa anterior" no CRLV: a mesma placa no padrão antigo não é erro
        lidas = [l for l in lidas if l["v"] == card or mercosul(l["v"]) != mercosul(card)]
    boas = [l for l in lidas if possivel(chave, l["v"])]
    origens = lambda v: {l["de"] for l in boas if l["v"] == v}

    def tem_prova(v):
        de = origens(v)
        if chave == "cnh" and de == {"ocr"} and possivel("cpf", v):
            return False  # pode ser o CPF, que o OCR leu sem os pontos
        return (len(de) > 1 or bool(de & {"pdf", "faixa"}) or chave in COM_DIGITO and "ia" in de
                or any(l["conf"] >= FORTE[chave] for l in boas if l["v"] == v and l["de"] == "ocr"))

    posicao = {v: i for i, v in reversed(list(enumerate(l["v"] for l in boas if l["de"] != "ia")))}
    ordem = sorted(dict.fromkeys(l["v"] for l in boas), reverse=True, key=lambda v: (
        tem_prova(v), len(origens(v)) > 1,
        -posicao.get(v, 99) if chave == "renavam" else 0,  # o CRLV traz outros números de 11 dígitos, depois do renavam
        chave != "chassi" or ano_bate(v, ano), bool(origens(v) & {"pdf", "faixa"}),
        sum(l["v"] == v for l in boas), max(l["conf"] for l in boas if l["v"] == v)))
    provado = next((v for v in ordem if tem_prova(v) and (chave != "chassi" or ano_bate(v, ano))), "")
    melhor = ordem[0] if ordem else ""

    if not card:
        if provado and chave == "placa" and provado not in carro and "pdf" not in origens(provado):
            return _decisao("conferir", provado, "confirme na foto do carro (I/1 e O/0 se confundem)", boas)
        if provado:
            return _decisao("sugerido", provado, "", boas)
        return _decisao("conferir", melhor, LEITURA_FRACA if melhor else "não encontrado", boas, olhar=True)
    if card in ordem:
        return _decisao("ok", card, "", boas)
    card_ok = possivel(chave, card)
    if provado:
        quase = chave in ("chassi", "placa") and card_ok and Levenshtein.distance(provado, card) <= 2
        if quase and (chave != "chassi" or ano_bate(card, ano)) and len(origens(provado)) == 1 and "pdf" not in origens(provado):
            return _decisao("conferir", provado, "o documento foi lido quase igual ao card, por uma leitura só", boas, olhar=True)
        return _decisao("diverge", provado, "" if card_ok else FORA_DA_CONTA[chave], boas)
    if chave == "placa" and card_ok and card in carro and sum(incertezas.iguais_parecidos(mercosul(x), mercosul(card)) for x in carro) > 1:
        return _decisao("ok", card, "o documento está pouco legível; a placa nas fotos do carro é a do card",
                        [{"v": card, "de": "ia", "conf": 0, "doc": "fotos do veículo"}])
    if chave == "chassi" and card_ok:
        perto = [l for l in lidas if len(l["v"]) == 17 and sum(a != b for a, b in zip(l["v"], card)) <= 3]
        if len({l["doc"] for l in perto}) > 1 and all(any(l["v"][i] == card[i] for l in perto) for i in range(17)):
            return _decisao("ok", card, "somando o documento e o número gravado no carro, todos os caracteres batem",
                            [{**l, "v": card} for l in perto])
        # 9BW lido como 9BV: os 14 caracteres que identificam o carro batem, e o código da fábrica no card é o da marca
        iguais = [l for l in lidas if len(l["v"]) == 17 and l["v"][3:] == card[3:] and not da_marca(l["v"], marca)]
        if iguais and da_marca(card, marca):
            return _decisao("ok", card, "a leitura só errou o código da fábrica: os outros 14 caracteres batem", [{**l, "v": card} for l in iguais])
        outro = next((v for v in ordem if v[:3] == card[:3] and ano_bate(v, ano) and sum(a != b for a, b in zip(v, card)) > 3), "")
        if outro:  # da mesma fábrica e bem diferente: não é letra lida errado, é o chassi de outro carro (UJH4J57)
            return _decisao("diverge", outro, "são dois chassis diferentes, não é erro de leitura: confira se a foto e o documento "
                            "são deste carro", boas, outro_carro=True)
    if not card_ok:
        return _decisao("diverge", melhor, FORA_DA_CONTA[chave], boas, olhar=True)
    quase = [{**l, "v": card} for l in lidas if Levenshtein.distance(l["v"], card) <= 2]
    if chave in COM_DIGITO and quase:
        return _decisao("ok", card, "o dígito verificador do card fecha; o da leitura, quase igual, não", quase)
    return _decisao("conferir", melhor, LEITURA_FRACA if lidas else "não encontrado", boas, olhar=True)


FORA_DA_CONTA = {"cpf": "o CPF do card não fecha o dígito verificador", "cnh": "a CNH do card não fecha o dígito verificador",
                 "renavam": "o renavam do card não fecha o dígito verificador", "placa": "a placa do card não tem formato de placa",
                 "chassi": "o chassi do card não tem formato de chassi (17 caracteres, sem I, O e Q)"}


def variantes(nome):
    """O mesmo nome com uma preposição a mais, a menos ou trocada: a IA inventa ou engole um "DE"."""
    p = nome.split()
    for i in range(1, len(p)):
        if p[i] in PREPOSICOES:
            yield " ".join(p[:i] + p[i + 1:])
            yield from (" ".join(p[:i] + [x] + p[i + 1:]) for x in PREPOSICOES if x != p[i])
        elif p[i - 1] not in PREPOSICOES:
            yield from (" ".join(p[:i] + [x] + p[i:]) for x in PREPOSICOES)


def _nosso_alfabeto(leitura, impressos):
    """A IA escreveu "JACIРО" com o Р e o О do russo, iguais na tela (FMF6F79): vale a letra que está impressa no documento.
    Sem achar o nome impresso, essa leitura não serve."""
    estranha = lambda c: c.isalpha() and "LATIN" not in unicodedata.name(c, "")
    if not any(map(estranha, leitura["v"])):
        return leitura
    molde = "".join("[A-Z]" if estranha(c) else letras(c) for c in leitura["v"])
    impresso = next((n for n in impressos if re.fullmatch(molde, n)), None)
    if impresso is None:
        return None
    certas = iter(impresso)
    return {**leitura, "v": "".join(next(certas) if estranha(c) or letras(c) else c for c in leitura["v"])}


def decidir_nome(card, leituras, linhas):
    """leituras = o nome que a IA leu em cada foto da CNH/RG · linhas = o OCR dessas fotos e do CRLV. Prova = o OCR leu numa
    linha exatamente o mesmo nome, letra por letra, e não no lugar do nome dos pais."""
    do_card, impressos = " ".join(palavras(card)), nomes_no_documento(linhas)
    leituras = [x for l in leituras if l["v"] and (x := _nosso_alfabeto(l, impressos))]
    achado = lambda n, dos_pais=False: impressos.get(n.replace(" ", ""), [(0, ""), (0, "")])[dos_pais]
    titular = lambda n: achado(n)[0]
    pelo_ocr = lambda n: {"v": n, "de": "ocr", "conf": titular(n), "doc": achado(n)[1]}
    todas = [{**l, "v": " ".join(palavras(l["v"])), "bruto": l["v"]} for l in leituras if palavras(l["v"])]
    lidas = [l for l in todas if titular(l["v"]) or achado(l["v"], True)[0] < .8]  # sem o nome da mãe ou do pai
    for l in lidas:  # a IA pôs, tirou ou trocou uma preposição: vale o que está impresso
        nitido, impresso = max(((titular(v), v) for v in variantes(l["v"])), default=(0, ""))
        if not titular(l["v"]) and nitido >= FORTE["nome"]:
            l.update(v=impresso, bruto=impresso, ia=l["v"])
    nitido, melhor = max(((titular(l["v"]), l["v"]) for l in lidas), default=(0, ""))
    provas = lidas + [pelo_ocr(n) for n in dict.fromkeys(l["v"] for l in lidas) if titular(n)]
    primeiro = lidas[0]["v"] if lidas else ""
    if not do_card:
        if nitido >= .90:
            return _decisao("sugerido", melhor, "", provas)
        return _decisao("conferir", primeiro, SO_A_IA if primeiro else "não encontrado", provas, olhar=True)
    if do_card in [l["v"] for l in todas]:
        return _decisao("ok", do_card, "", provas + todas)
    espaco = next((l["v"] for l in lidas if l["v"].replace(" ", "") == do_card.replace(" ", "")), "")
    if espaco:  # "JACIRAVILHENA": o OCR cola as palavras, então quem separa é a IA (ou a linha do OCR que veio com os espaços)
        separado = any(" ".join(palavras(t)) == espaco for t, _ in linhas)
        return _decisao("diverge" if separado else "conferir", espaco, "as letras são as mesmas, só os espaços estão em outro lugar", provas)
    # nome quebrado em duas linhas: um dos dois lados pode ter só a primeira. O mais comprido, se também está impresso, é o nome
    no_doc, falta_no_card, falta_na_ia = titular(do_card), melhor.startswith(do_card + " "), bool(melhor) and do_card.startswith(melhor + " ")
    if " " in do_card and no_doc >= FORTE["nome"] and not falta_no_card and (no_doc >= nitido or falta_na_ia):
        return _decisao("ok", do_card, "o OCR local leu no documento exatamente o nome do card", [pelo_ocr(do_card)])
    if falta_na_ia:
        return _decisao("conferir", melhor, "o nome lido é só o começo do nome do card", provas, olhar=True)
    if nitido >= FORTE["nome"]:
        if any(l.get("ia") == do_card for l in lidas):
            return _decisao("conferir", melhor, "a IA leu como está no card, mas o OCR local leu assim no documento", provas)
        return _decisao("diverge", melhor, "", provas)
    if primeiro:
        return _decisao("conferir", primeiro, SO_A_IA, provas, olhar=True)
    return _decisao("conferir", "", "o nome do titular não ficou legível", olhar=True)


# ---------------- câmbio: o nome na FIPE e o que as fotos mostram ----------------

AUTOMATICO = re.compile(r"\bAUT\b|\bAUTOMATIC|\bCVT\b|TRONIC\b|\bELETRICO\b")  # "AUT" inteiro: o Sandero Authentique é manual
MANUAL = re.compile(r"\bMEC\b|\bMANUAL\b")


def cambio_do_nome(nome):
    """"Automático" ou "Manual" quando o nome do modelo diz; "" quando não diz (Dualogic e I-Motion ficam para a foto)."""
    t = sem_acento(nome)
    return "Automático" if AUTOMATICO.search(t) else "Manual" if MANUAL.search(t) else ""


def decidir_cambio(card, nome, fotos):
    """card = valor do campo ("" = vazio) · nome = modelo na FIPE e no CRLV · fotos = {rótulo: a IA viu câmbio automático?}.
    None = ninguém disse nada. A FIPE escreve "Aut." em quase todo automático: um nome sem isso reforça a foto que mostra
    manual, mas sozinho não prova."""
    escrito, vistos = cambio_do_nome(nome), {"Automático" if a else "Manual" for a in fotos.values()}
    visto = vistos.pop() if len(vistos) == 1 else ""  # as fotos discordam entre si: não valem
    if not (escrito or visto):
        return None
    diz = " e ".join(filter(None, [f"o nome na FIPE diz {escrito}" if escrito else "", f"a foto mostra {visto}" if visto else "",
                                   'o nome na FIPE não traz "Aut."' if nome and not escrito and visto == "Manual" else ""]))
    if escrito and visto and escrito != visto:
        return {"st": "conferir", "v": visto if card == escrito else escrito, "por": diz, "prova": False}
    v = escrito or visto
    prova = bool(escrito) or len(fotos) > 1 or bool(nome) and v == "Manual"
    if card:
        return {"st": "ok" if card == v else "diverge" if escrito and visto else "conferir", "v": v,
                "por": "" if card == v else f"{diz}; no card: {card}", "prova": prova}
    return {"st": "sugerido", "v": v, "por": diz if prova else f"só {diz}: confira olhando a foto", "prova": prova}


# ---------------- datas da CNH: a data existe no documento, mas é a DESTE campo? ----------------

DATAS_CNH = ("data_nascimento", "primeira_habilitacao", "data_emissao", "validade")  # em toda CNH elas vêm nesta ordem
DATA = re.compile(r"(?<!\d)(\d{2})(?:[/.-](\d{2})[/.-]?|(\d{2})[/.-])(\d{4})(?!\d)")  # o OCR às vezes engole uma barra: "2904/2026"


def _data(t):
    m = DATA.search(str(t or ""))
    try:
        return date(int(m[4]), int(m[2] or m[3]), int(m[1])) if m else None
    except ValueError:
        return None


def _nao_combinam(datas, hoje):
    """Os campos de data que não podem estar certos ao mesmo tempo. Regras de toda CNH: 1ª habilitação com 18 anos feitos,
    expedição depois dela e validade até 10 anos depois da expedição. As duas primeiras só são iguais na permissão, que vale 1 ano."""
    nasc, primeira, emissao, validade = (datas[k] for k in DATAS_CNH)
    vale = (validade - emissao).days if validade and emissao else 0
    ruins = {k for k in DATAS_CNH[:3] if datas[k] and datas[k] > hoje}
    for a, b, combina in (
            *((DATAS_CNH[0], k, lambda d=datas[k]: (d - nasc).days >= 6570) for k in DATAS_CNH[1:]),
            (DATAS_CNH[1], DATAS_CNH[2], lambda: primeira < emissao or primeira == emissao and 0 < vale <= 400),
            (DATAS_CNH[1], DATAS_CNH[3], lambda: (validade - primeira).days >= 300),
            (DATAS_CNH[2], DATAS_CNH[3], lambda: 0 < vale <= 3700)):
        if datas[a] and datas[b] and not combina():
            ruins |= {a, b}
    return ruins


def datas_da_cnh(ia, linhas, card, hoje):
    """{chave: {"v": "dd/mm/aaaa", "prova": bool, "por": texto}} para as 4 datas da CNH.
    A IA troca uma pela outra (pôs a 1ª habilitação na expedição, SBZ1H59) e o OCR "confirmava", porque a data está mesmo
    escrita no documento. Só tem prova a data que o OCR também leu, que combina com as outras três e cujo lugar não caberia a
    outra data que o OCR leu e a IA não usou. Com as 4 lidas pelo OCR, vale a ordem delas. O OCR nítido (0,98) não errou
    nenhuma das 134 datas de 48 CNHs reais (28/12/2026).
    ia, card = {chave: texto} · linhas = [(texto, nitidez)] do OCR da foto · hoje = quando o card foi criado"""
    lidas, do_card = ({k: _data(x.get(k)) for k in DATAS_CNH} for x in (ia, card))
    da_ia, nitidez = set(filter(None, lidas.values())), {}
    for texto, conf in linhas:
        for m in DATA.finditer(texto):
            d = _data(m[0])
            if d and (d in da_ia or abs((d - hoje).days) > 60):  # data de agora que a IA não viu na CNH: carimbo da impressão
                nitidez[d] = max(conf, nitidez.get(d, 0))
    escritas = sorted(nitidez)
    por_ordem = dict(zip(DATAS_CNH, escritas)) if len(escritas) == 4 else {}
    if por_ordem and _nao_combinam(por_ordem, hoje):
        por_ordem = {}
    briga, briga_no_card = _nao_combinam(lidas, hoje), _nao_combinam(do_card, hoje)
    sobra = [d for d in escritas if d not in da_ia]
    saida = {}
    for k in DATAS_CNH:
        v, certa, no_card, por = lidas[k], por_ordem.get(k), do_card[k], ""
        if not certa or v == certa:
            prova = v in nitidez and (v == certa or k not in briga and all(k in _nao_combinam({**lidas, k: d}, hoje) for d in sobra))
            if k in briga and not prova:
                por = "as datas da CNH não combinam entre si: confira no documento"
        else:
            trocou = certa in da_ia or v in nitidez
            v, prova = certa, not trocou and nitidez[certa] >= FORTE["placa"]  # data também não tem dígito verificador
            por = ("a IA pôs esta data em outro campo; pela ordem das datas da CNH ela é daqui: confira" if trocou else
                   "" if prova else f"a IA leu {ia.get(k) or 'nada'} e o OCR local leu {v:%d/%m/%Y}: confira no documento")
        # o card tem a data que o OCR leu: ou é a mesma daqui, ou a da IA é ela com um ou dois números trocados. Não vale se as
        # datas do próprio card não combinam: a 1ª habilitação digitada também na expedição (RQH8B03)
        if no_card in nitidez and v and (no_card == certa or k not in briga_no_card) and (v == no_card or no_card not in da_ia and sum(
                a != b for a, b in zip(f"{no_card:%d%m%Y}", f"{v:%d%m%Y}")) <= 2):
            v, prova, por = no_card, True, ""
        if v:
            saida[k] = {"v": f"{v:%d/%m/%Y}", "prova": prova, "por": por}
    return saida


# ---------------- junta as leituras dos documentos do card ----------------

def linhas_lidas(d):
    """[(texto, nitidez)] de um documento que o OCR do lote já leu. Resultado antigo não guardou a nitidez: 0,5, só confirma."""
    textos = d.get("texto") or []
    return list(zip(textos, d.get("nitidez") or [.5] * len(textos)))


def ano_modelo(titulo):
    """O ano no fim do título do card: "Fiat, Strada Working 1.4 2014" → 2014."""
    m = re.search(r"(19|20)\d{2}$", (titulo or "").strip())
    return int(m.group(0)) if m else None


NOTA_FISCAL = re.compile(r"DANFE|NOTAFISCAL|NFENT|DTFAT|CALCULODOISSQN|CALCULODOICMS")  # texto do OCR sem espaços
DOC_VEICULO = re.compile(r"documento do ve|crlv", re.I)


def de_outro_veiculo(placa_lida, texto, card):
    """CRLV de outro carro, com prova: a placa dele é bem diferente E nenhum número do card aparece no texto dele. Uma letra
    lida errado na placa não descarta mais o documento inteiro. texto = OCR só com letras e números."""
    lida, placa = mercosul(letras(placa_lida)), mercosul(letras(card.get("placa")))
    if not lida or not placa or Levenshtein.distance(lida, placa) <= 1:
        return False
    return not any((n := letras(card.get(k)).lstrip("0")) and n in texto for k in ("placa", "chassi", "renavam"))


def juntar(card, ocr, bruto, docs, linhas_de, pdf_de=lambda rot: [], vistas=None):
    """Todas as leituras do associado e do veículo deste card: {chave: [leitura]}, mais "_nome" (linhas em que o nome pode
    estar), "_carro" (placas vistas nas fotos do veículo) e "_fotos" (de onde veio cada grupo, para ler de novo na dúvida).
    card = {chave: valor} · docs = escolher_documentos() · linhas_de(rótulo), pdf_de(rótulo) → [(texto, nitidez)]"""
    L = {**{k: [] for k in CAMPOS}, "_nome": [], "_carro": [], "_fotos": {}}
    por_ia = {i["rotulo"]: i for i in (bruto or {}).get("imagens") or [] if i.get("rotulo")}

    def por(chave, valor, de, conf, doc):
        if valor:
            L[chave].append({"v": valor, "de": de, "conf": conf, "doc": doc})

    # a pessoa: CNH ou RG do associado (sem a leitura da IA, o que o OCR reconheceu como CNH)
    cnhs = docs.get("_cnhs") or ([rot for rot, d in ocr.items() if d.get("cnh")] if not por_ia else [])
    for rot in cnhs:
        i, linhas = por_ia.get(rot) or {}, linhas_de(rot)
        for chave, campo in (("nome", "nome_completo"), ("cpf", "cpf"), ("cnh", "registro")):
            por(chave, (i.get(i.get("tipo")) or {}).get(campo), "ia", 0, rot)
        cpfs = candidatos("cpf", linhas)
        for v, conf in cpfs:
            por("cpf", v, "ocr", conf, rot)
        for v, conf in candidatos("cnh", linhas):
            if v not in {c for c, _ in cpfs}:
                por("cnh", v, "ocr", conf, rot)
        por("cnh", faixa_da_cnh(linhas).get("cnh"), "faixa", 1, rot)
        L["_nome"] += [("\f", rot)] + linhas

    # o veículo: CRLV deste carro (nota fiscal de zero km só vale para o chassi: o RENAVAM dela é o código do modelo)
    aceitos, outros = docs.get("_crlvs") or [], set(docs.get("_de_outro") or [])
    usados = []
    for rot in aceitos + [rot for rot, d in ocr.items() if rot not in aceitos and rot not in outros
                          and (d.get("crlv") or DOC_VEICULO.search(rot))]:
        x, linhas = (por_ia.get(rot) or {}).get("crlv") or {}, linhas_de(rot)
        texto = letras(" ".join(t for t, _ in linhas))
        if rot not in aceitos and de_outro_veiculo(next((v for v, _ in candidatos("placa", linhas)), ""), texto, card):
            continue
        usados.append(rot)
        # a IA olhou e não viu um CRLV (CNH no espaço errado: o registro dela passa por renavam): só confirma
        so_confirma = rot not in aceitos and (rot in por_ia or not (ocr.get(rot) or {}).get("crlv"))
        pdf = [] if so_confirma else pdf_de(rot)
        for chave in ("chassi",) if NOTA_FISCAL.search(texto) else ("placa", "chassi", "renavam"):
            por(chave, x.get(chave), "ia", 0, rot)
            for v, conf in candidatos(chave, linhas):
                por(chave, v, "ocr", min(conf, .5) if so_confirma else conf, rot)
            for v, conf in candidatos(chave, pdf):
                por(chave, v, "pdf", conf, rot)
        if not so_confirma:
            L["_nome"] += [("\f", rot)] + linhas  # o nome do dono no CRLV também prova o nome do associado
    for rot, d in ocr.items():
        if rot.startswith("Número do chassi"):
            for v, conf in candidatos("chassi", linhas_de(rot)):
                por("chassi", v, "gravado", conf, rot)
    for rot, x in (vistas or {}).items():
        if "erro" not in x and not rot.startswith(("Documento", "Anexo")) and (placa := letras((x.get("veiculo") or {}).get("placa_visivel"))):
            L["_carro"].append(placa)
    L["_fotos"] = {"pessoa": cnhs, "veiculo": usados}
    return L


def julgar(card, L, titulo=""):
    """A decisão de cada um dos 6 campos. card = {chave: valor que está no card ("" = vazio)} · titulo = "marca, modelo ano"."""
    ano, marca = ano_modelo(titulo), (titulo or "").partition(",")[0]
    saida = {k: decidir(k, card[k], L[k], ano, L["_carro"], marca) for k in CAMPOS if k != "nome"}
    saida["nome"] = decidir_nome(card["nome"], L["nome"], L["_nome"])
    cnpj = digitos(card["cpf"])
    if cnpj_valido(cnpj):  # cadastro de empresa: as analistas usam a CNH do responsável, menos o nome e o CPF
        no_doc = any(cnpj in digitos(t) for t, _ in L["_nome"])
        saida["cpf"] = _decisao("ok" if no_doc else "conferir", cnpj if no_doc else "",
                                "CNPJ escrito no documento do veículo" if no_doc else "cadastro de empresa (CNPJ): confira no contrato social")
        if saida["nome"]["st"] != "ok":
            saida["nome"] = _decisao("conferir", "", "cadastro de empresa (CNPJ): o nome na CNH é o do responsável")
    return saida


def so_pelo_ocr(pasta_card, card, ocr):
    """A conferência sem a IA (lote e demo): (valores do card, decisões, fotos usadas como documento do veículo)."""
    from .ocr import valores_do_card

    valores = {**dict.fromkeys(CAMPOS, ""), **valores_do_card(pasta_card)}
    L = juntar(valores, ocr, None, {}, lambda rot: linhas_lidas(ocr[rot]))
    return valores, julgar(valores, L, card.get("veiculo")), L["_fotos"]["veiculo"]


def em_duvida(decisoes, L):
    """Fotos que valem uma segunda leitura: as dos campos que ficaram sem prova."""
    grupo = lambda k: "pessoa" if k in ("nome", "cpf", "cnh") else "veiculo"
    return list(dict.fromkeys(rot for k, d in decisoes.items() if d.get("olhar") for rot in L["_fotos"][grupo(k)]))


def texto(chave, decisao):
    """O valor decidido como vai para a tela: CPF com pontos, nome no formato."""
    v = decisao["v"]
    if chave == "nome":  # do jeito que foi lido ("D'AVILA"), só que em CAIXA ALTA e sem acento
        return formatar.nome(next((l["bruto"] for l in decisao["leituras"] if l.get("bruto")), v))
    return f"{v[:3]}.{v[3:6]}.{v[6:9]}-{v[9:]}" if chave == "cpf" and len(v) == 11 else v


def fonte(leituras):
    """"Documento CNH - Aberto (IA + OCR local)". Começa sempre pelo rótulo da foto: é por ele que a tela acha a foto."""
    por_doc = {}
    for l in leituras:
        por_doc.setdefault(l["doc"], {})[DE_ONDE[l["de"]]] = 1
    return " + ".join(f"{doc} ({' + '.join(de)})" for doc, de in por_doc.items())


# ---------------- última porta antes da tela ----------------

def validar(campos, placa=None):
    """Passa em todos os campos do resultado, novo ou já gravado. Rodar de novo não muda nada.
    · o valor que o robô vai pôr sai sempre no formato (nome em CAIXA ALTA sem acento, Flex)
    · card certo mas fora do formato vira sugestão de troca (`substitui`)
    · campo vazio nunca aparece como certo
    · valor sem prova, ou que não fecha a conta, nunca entra no "Preencher tudo" nem acusa erro em vermelho
    placa: se vier, o que foi segurado vai para o registro de incertezas."""
    for c in campos:
        nome, valor, atual = c["nome"], str(c.get("encontrado") or ""), str(c.get("atual") or "")
        tem_valor = bool(valor) and not valor.startswith(SEM_VALOR)
        chave = next((k for k, n in CAMPOS.items() if n == nome and k != "nome"), None)

        def explicar(texto):
            if texto not in (c.get("nota") or ""):
                c["nota"] = " · ".join(x for x in (texto, c.get("nota")) if x)

        if tem_valor and c["status"] != "ok":
            c["encontrado"] = valor = formatar.do_campo(nome, valor)
        if c.get("prova") is None and "só a IA leu" in (c.get("fonte") or ""):
            c["prova"] = False  # resultado gravado antes de existir a prova
        if chave and c.get("pode_preencher") and not possivel(chave, normal(chave, valor)):
            c.update(prova=False, pode_preencher=False)
            explicar("esse número não passa na conferência: leitura errada")
        if c["status"] == "ok" and not atual:
            c.update(status="conferir", pode_preencher=False)
            explicar("o campo está vazio no card")

        certo = formatar.fora_do_formato(nome, atual)
        if certo and (c["status"] == "ok" or nome == "vhclFuel"):  # Alcool/Gasolina é sempre Flex, diga o documento o que disser
            c.update(status="sugerido", encontrado=certo, substitui=True, prova=True, pode_preencher=True, pode_trocar=True,
                     nota="álcool e gasolina no sistema é sempre Flex" if nome == "vhclFuel" else
                          "o nome está certo: falta só deixar em CAIXA ALTA e sem acento")
        elif certo and not c.get("substitui"):
            c["formatado"] = certo  # o nome ainda é dúvida, mas a escrita já dá para arrumar

        if c.get("prova") is False:
            if placa and tem_valor and c["status"] != "ok":
                incertezas.anotar(placa, c["rotulo"], valor, "uma leitura só, sem nada confirmando", c.get("fonte") or "",
                                  sensivel=chave in ("cpf", "cnh"))
            if c["status"] == "sugerido" and nome in NAO_LIDOS_NA_TELA:
                c["outro_valor"] = "conferir"  # quem compara com o card é a extensão, e sem prova a diferença não é erro
            elif c["status"] in ("sugerido", "diverge"):
                c["status"] = "conferir"
            c["pode_trocar"] = tem_valor and bool(c.get("pode_trocar") or c.get("pode_preencher"))  # só pelo botão do campo
            c["pode_preencher"] = False
    return campos


NAO_LIDOS_NA_TELA = ("vhclClr", "clntCNHCategory")  # listas especiais do CRM: o robô não consegue ler o valor atual
