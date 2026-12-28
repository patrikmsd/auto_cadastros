"""Certeza de verdade para o que a IA leu nos documentos (a "certeza" que a própria IA diz não vale como prova).

1. CONTAS: datas que fazem sentido (idade, emissão × validade, 1ª habilitação), CEP com 8 dígitos, categoria só com A–E.
   Conta que não fecha = a leitura está errada.
2. SEGUNDA LEITURA: o OCR local (RapidOCR, grátis, nada sai do computador) lê a MESMA imagem que a IA usou.
   Os dois chegaram ao mesmo valor → confirmado. Só a IA achou → incerteza (vai para o registro).
   A imagem que o OCR do lote não leu (CNH enviada no espaço das chaves) é lida aqui e guardada em ocr_extra.json.
Nome, CPF, nº da CNH, placa, chassi e renavam não passam por aqui: quem decide é o árbitro (robo/arbitro.py).
"""
import json
import re
from datetime import date, datetime

from rapidfuzz import fuzz

from . import arbitro, formatar, regras

# campo da tela → (documento, chave na leitura da IA)
CAMPOS = {"clntRG": ("cnh", "rg"), "clntExpdtDate": ("cnh", "data_emissao"), "clntfrstQual": ("cnh", "primeira_habilitacao"),
          "clntCNHExpir": ("cnh", "validade"), "clntBirthdate": ("cnh", "data_nascimento"), "clntCNHCategory": ("cnh", "categoria"),
          "clntExpdt": ("cnh", "orgao_expedidor"),
          "clntAddressZipcode": ("comprovante", "cep"), "clntAddress": ("comprovante", "logradouro"),
          "clntAddressNumber": ("comprovante", "numero"), "clntAddressNeighborhood": ("comprovante", "bairro"),
          "vhclClr": ("crlv", "cor"), "vhclFbrctnYrMdl": ("crlv", "ano_modelo"), "vhclBrand": ("crlv", "marca"),
          "vhclType": ("crlv", "especie_tipo")}
FOTO_DO_DOC = {"cnh": "CNH do associado", "crlv": "CRLV do veículo", "comprovante": "comprovante de endereço"}


def _digitos(t):
    return re.sub(r"\D", "", str(t or ""))


def _data(t):
    try:
        return datetime.strptime(str(t or "").strip()[:10], "%d/%m/%Y").date()
    except ValueError:
        return None


def contas(doc, chave, valor, lido):
    """Erro de conta da leitura (texto) ou "" se fecha / não há conta para esse campo. lido = tudo que a IA leu do documento."""
    if not valor:
        return ""
    hoje = date.today()
    if chave == "cep":
        return "" if len(_digitos(valor)) == 8 else "CEP não tem 8 dígitos"
    if chave == "categoria":
        return "" if re.fullmatch(r"[A-E]{1,5}", str(valor).upper().replace(" ", "")) else "categoria fora de A–E"
    if chave in ("data_nascimento", "data_emissao", "validade", "primeira_habilitacao"):
        d = _data(valor)
        if not d:
            return "data fora do formato dd/mm/aaaa"
        nasc, emissao, primeira = (_data(lido.get(k)) for k in ("data_nascimento", "data_emissao", "primeira_habilitacao"))
        if chave == "data_nascimento" and not 18 <= (hoje - d).days / 365.25 <= 100:
            return "a idade não fica entre 18 e 100 anos"
        if chave == "data_emissao" and d > hoje:
            return "data de emissão no futuro"
        if chave == "validade" and emissao and d <= emissao:
            return "a validade não é depois da emissão"
        if chave == "primeira_habilitacao":
            if nasc and (d - nasc).days / 365.25 < 18:
                return "1ª habilitação antes dos 18 anos"
            if emissao and d > emissao:
                return "1ª habilitação depois da emissão"
    return ""


def _palavras(t):
    return [p for p in regras.sem_acento(str(t or "")).upper().replace(".", " ").split() if len(p) >= 2]


def no_ocr(valor, texto):
    """O OCR leu esse valor no documento? texto = lista de linhas. None: não dá para dizer."""
    if not texto or not valor:
        return None
    linhas = [regras.sem_acento(t) for t in texto]
    d = _digitos(valor)
    if len(d) >= 8 and len(d) >= len(re.sub(r"\s", "", str(valor))) - 4:  # CPF, registro, datas, CEP
        return d in "".join(_digitos(t) for t in linhas) or any(d in _digitos(t) for t in linhas)
    # o valor todo na mesma linha, mesmo grudado ("RUADASPALMEIRAS,115"). O número não pode continuar (RUA 10 não é RUA 100),
    # e valor curto não pode ser pedaço de outra palavra ("PC GO" em "PCGOIANIA")
    partes = re.findall(r"[A-Z]+|\d+", regras.sem_acento(str(valor)))
    tamanho = len("".join(partes))
    if tamanho >= 4:
        borda = lambda parte: r"\d" if parte.isdigit() else "A-Z" if tamanho < 6 else ""
        antes, depois = borda(partes[0]), borda(partes[-1])
        inteiro = (f"(?<![{antes}])" if antes else "") + r"\W*".join(partes) + (f"(?![{depois}])" if depois else "")
        if any(re.search(inteiro, t) for t in linhas):
            return True
    if d:  # "RUA 5", RG curto: com número no meio, só o valor inteiro vale (um dígito trocado é outra rua, outro RG)
        return False
    palavras = _palavras(valor)
    if not palavras:
        return None
    soltas = {p for t in linhas for p in re.findall(r"[A-Z0-9]+", t)}
    colado = re.sub(r"[^A-Z0-9]", "", "".join(linhas))  # o OCR gruda palavras ("JOAOSILVA")
    # palavra curta ("AB", "VW") só vale solta: grudada ela aparece em qualquer texto
    return all(p in soltas or len(p) >= 4 and (p in colado or any(fuzz.ratio(p, s) >= 85 for s in soltas)) for p in palavras)


TIPOS_DE_RUA = {"AVENIDA", "ALAMEDA", "TRAVESSA", "ESTRADA", "RODOVIA", "PRACA", "VIELA"}


def numero_no_ocr(numero, rua, texto):
    """O número da casa está na linha da rua, depois do nome dela? Solto não prova nada: "12" aparece em qualquer data.
    Medido em 28/12/2026: em 31 dos 32 comprovantes em que o OCR leu a rua e o número, os dois estavam na mesma linha."""
    if not numero:
        return None
    nomes = [p for p in re.findall(r"[A-Z]{4,}", regras.sem_acento(rua or "")) if p not in TIPOS_DE_RUA]
    for linha in map(regras.sem_acento, texto):
        fim = max((linha.find(p) + len(p) for p in nomes if p in linha), default=0)
        if fim and re.search(rf"(?<!\d)0*{numero}(?!\d)", linha[fim:]):
            return True
    return False


def categoria_no_ocr(categoria, registro, texto):
    """A categoria está escrita no campo dela? "AB", "AD"... só aparecem ali. Uma letra sozinha também está na tabela do verso
    (A, B, C, D, BE...): só vale a primeira solta, perto do rótulo CAT. HAB. ou do número do registro."""
    linhas = [regras.sem_acento(t) for t in texto]
    registro = _digitos(registro)
    if not categoria:
        return None
    if registro and any(re.search(rf"{registro}\W*{categoria}(?![A-Z])", t) for t in linhas):
        return True
    soltas = [(i, m[1]) for i, t in enumerate(linhas) if (m := re.fullmatch(r"\W*([A-E]{1,2})\W*", t))]
    if len(categoria) > 1:
        return categoria in {letra for _, letra in soltas}
    campo = [i for i, t in enumerate(linhas) if "CAT" in t and "HAB" in t or registro and registro in _digitos(t)]
    return bool(soltas) and soltas[0][1] == categoria and any(abs(soltas[0][0] - i) <= 8 for i in campo)


def linhas_da_imagem(pasta_card, rotulo, caminho, ocr, de_novo=False):
    """[(texto, nitidez)] do OCR local: o que o lote já leu, ou lê agora (girando: documento de lado) e guarda em ocr_extra.json.
    de_novo: a segunda leitura, ampliada, da foto que deixou dúvida. Leitura guardada antes de existir a nitidez entra com
    0,5: só confirma, nunca prova sozinha."""
    lido = ocr.get(rotulo)
    if lido and not de_novo:
        return arbitro.linhas_lidas(lido)
    cache = pasta_card / "ocr_extra.json"
    extra = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    chave = f"{rotulo} · 2ª leitura" if de_novo else rotulo
    if chave not in extra:
        from .motor_ocr import ler_de_novo, ler_girando
        from .ocr import ler_imagem

        img = ler_imagem(caminho) if caminho else None
        extra[chave] = [] if img is None else ler_de_novo(img) if de_novo else ler_girando(img)[0]
        cache.write_text(json.dumps(extra, ensure_ascii=False), encoding="utf-8")
    return [(x, .5) if isinstance(x, str) else tuple(x) for x in extra[chave]]


def checar(docs, linhas_de, no_card=lambda nome: "", hoje=None):
    """Para cada campo da tela lido pela IA: {"v": o valor que vale (nas datas pode não ser o da IA), "erro": conta que não
    fecha, "ocr": True (confirmou) / False / None, "por": o que explicar para a analista}.
    linhas_de(rótulo) → [(texto, nitidez)] que o OCR leu na foto · no_card(campo) → valor no card · hoje = criação do card."""
    resultado, fotos = {}, docs.get("_fotos") or {}
    da_cnh, datas = docs.get("cnh") or {}, {}
    if da_cnh and fotos.get(FOTO_DO_DOC["cnh"]):  # cada data no campo dela: a IA troca uma pela outra
        tela = {chave: nome for nome, (_, chave) in CAMPOS.items() if chave in arbitro.DATAS_CNH}
        datas = arbitro.datas_da_cnh(da_cnh, linhas_de(fotos[FOTO_DO_DOC["cnh"]]), {k: no_card(n) for k, n in tela.items()}, hoje or date.today())
        da_cnh = {**da_cnh, **{k: d["v"] for k, d in datas.items()}}
    for nome, (doc, chave) in CAMPOS.items():
        lido = da_cnh if doc == "cnh" else docs.get(doc) or {}
        valor, rotulo = lido.get(chave), fotos.get(FOTO_DO_DOC[doc])
        if not valor or not rotulo:
            continue
        textos = [t for t, _ in linhas_de(rotulo)]
        if chave in datas:
            confirmou = datas[chave]["prova"]
        elif chave == "categoria":
            confirmou = categoria_no_ocr(re.sub(r"[^A-E]", "", str(valor).upper()), lido.get("registro"), textos)
        elif chave == "numero":
            confirmou = numero_no_ocr(formatar.numero_da_casa(valor), lido.get("logradouro"), textos)
        else:
            confirmou = no_ocr(valor, textos)
        resultado[nome] = {"v": valor, "erro": contas(doc, chave, valor, lido), "ocr": confirmou, "por": datas.get(chave, {}).get("por", "")}
    return resultado
