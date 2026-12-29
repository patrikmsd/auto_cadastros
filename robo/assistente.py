"""Assistente de preenchimento: servidor local (127.0.0.1:8780) + extensão do Chrome (pasta extensao/).

1. na página http://127.0.0.1:8780 você digita o código do card (ou a placa) e ele entra na fila
2. o robô confere o card como o lote (SÓ LEITURA: OCR, fotos pela IA, FIPE oficial, tabela, regras), sem preencher nada
3. monta o resultado CAMPO A CAMPO: o que está no card × o que foi encontrado, a fonte e se bate
4. a extensão, quando você abre esse card no PowerCRM, mostra um selo ao lado de cada campo e um painel lateral.
   O valor sugerido aparece "apagado" no campo vazio; "preencher" (ou "Preencher tudo") só digita na tela: quem confere e salva é o analista.
   O analista pode marcar o que está errado e deixar uma observação (saida/assistente/observacoes.csv).
   Nome, CPF, categoria da CNH e sexo: a IA (luna) olha a CNH e a selfie do associado (uma chamada, custo registrado,
   cache em pessoa_ia.json). O código FIPE não tem botão: o robô só sugere.

Uso:  python -m robo.assistente                      (servidor + página)
      python -m robo.assistente --importar robo/saida/20261030-100606   (usa uma demo já rodada, sem abrir o CRM)
O demo e o lote continuam iguais: este script só reaproveita as peças deles.
"""
import argparse
import csv
import json
import re
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__ in (None, ""):  # rodando como arquivo (py assistente.py): vira pacote para os imports relativos
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "robo"

from rapidfuzz import fuzz

from . import arbitro, config, custo_ia, decidir_tabela, formatar, gpt, incertezas, por_card, regras, validar_docs
from .conferir import NOMES, situacao

PORTA = config.PORTA_EMPRESA or 8780  # com --empresa: a porta do config.yaml dela (ANCORE 8780, VALLE 8781)
VERSAO = 5  # sobe quando a API muda: a página (lida do disco a cada acesso) avisa se o servidor aberto é mais antigo
PASTA = config.PASTA_SAIDA / "assistente"
INDICE = PASTA / "indice.json"
OBSERVACOES = PASTA / "observacoes.csv"  # todas as observações dos analistas (acumula; uma linha por envio)
CABECALHO = "X-Assistente"  # toda chamada da API exige: página de outro site não consegue mandar sem a permissão (CORS)
CHAVE = "X-Chave"  # chave do analista: obrigatória para quem chega pela rede (o próprio PC do servidor dispensa)
ANALISTAS = PASTA / "analistas.json"  # chave → nome do analista (python -m robo.assistente --nova-chave "Nome")
VAZIOS = ("", "Selecione", "Não Informado", None)
ENFEITE = re.compile(r"^\s*(?:[.\-_/0\s]*|S\s*/?\s*N[º°o]?)\s*$", re.I)  # "...", "-", "0", "S/N": endereço de enfeite no card
PERGUNTA_DOCS = """Cadastro de proteção veicular. Você recebe {n} imagens, nesta ordem (o rótulo é onde a foto foi enviada, que pode estar ERRADO):
{ordem}
Para CADA imagem diga o que ela realmente mostra e só leia campos de documento que estejam de fato na imagem. NÃO invente:
o que não estiver legível na própria imagem fica "". Uma foto de carro não é CNH, nem CRLV, nem comprovante.
Responda só JSON: {"imagens": [{"n": 1, "tipo": "cnh|rg|crlv|comprovante|selfie_com_pessoa|veiculo|outro", "legivel": true,
  "cnh": {"nome_completo": "", "cpf": "", "rg": "", "orgao_expedidor": "", "data_emissao": "", "data_nascimento": "", "validade": "",
          "primeira_habilitacao": "", "registro": "", "categoria": ""},
  "rg": {"nome_completo": "", "cpf": "", "rg": "", "orgao_expedidor": "", "data_emissao": "", "data_nascimento": ""},
  "crlv": {"placa": "", "chassi": "", "renavam": "", "marca": "", "modelo": "", "ano_fabricacao": "", "ano_modelo": "", "cor": "", "especie_tipo": "",
           "municipio": "", "uf": "", "combustivel": ""},
  "comprovante": {"nome_titular": "", "logradouro": "", "numero": "", "bairro": "", "cidade": "", "uf": "", "cep": ""},
  "pessoa_visivel": false, "sexo_aparente": "masculino|feminino|nao_da_para_saber", "telefones": [""]}],
 "observacao": ""}
Preencha "cnh" só se tipo = cnh, "rg" só se tipo = rg (carteira de identidade/RG, que não é CNH), "crlv" só se tipo = crlv, "comprovante" só se tipo = comprovante (senão deixe {}).
"pessoa_visivel": true só se há o rosto de uma pessoa na imagem; "sexo_aparente" só nesse caso (senão "nao_da_para_saber").
Nome: copie EXATAMENTE como está impresso, letra por letra. Não acrescente nem tire preposições (DE, DA, DO, DOS, DAS)
e não corrija a grafia: se no documento está "JOSE JOAO ALBUQUERQUE", responda isso, sem "DE".
Chassi com os 17 caracteres como impressos; renavam só os dígitos (com os zeros à esquerda).
Datas em dd/mm/aaaa. Categoria: só as letras do campo 9 CAT (ex.: AB). Órgão expedidor como "SSP GO"."""

VERSAO_DOCS = 5  # muda quando a pergunta ou a foto enviada muda (5: documento vai em pé): o cache antigo é refeito
DOCUMENTOS = re.compile(r"documento|cnh|crlv|comprovante|selfie|anexo", re.I)
NAO_DOCUMENTO = re.compile(r"chassi|assinatura|autoriza", re.I)
# tipo do veículo (CRLV/fotos) → opção do CRM
# caminhonete/camioneta (Strada, Hilux, S10...) vem antes: "CAMINH" pegava "CAMINHONETE" e toda picape saía como caminhão
TIPO_CRM = [(r"MOTO|CICLOMOTOR|MOTONETA", "Moto"), (r"CAMINHON|CAMION", "Carro ou utilitário pequeno"),
            (r"CAMINH|ONIBUS|MICRO|CARGA|TRATOR", "Caminhão ou micro-ônibus"),
            (r"AUTOMOVEL|CAMIONETA|CAMINHONETE|UTILIT|PASSAGEIRO|CARRO|PICK|VAN|MISTO", "Carro ou utilitário pequeno")]
CORES_CRM = ["Preto", "Branca", "Azul", "Vermelho", "Verde", "Cinza", "Bege", "Amarelo", "Prata", "Dourado", "Laranja", "Marrom",
             "Fantasia", "Roxo", "Rosa"]
# item da conferência → campo da tela em que ele aparece (aba Cotações)
ITEM_CAMPO = {"combustivel": ("vhclFuel", "Combustível"), "cambio": ("vhclShft", "Câmbio"),
              "valor_protegido": ("vhclFipeProtectedVl", "Valor protegido"), "dia_vencimento": ("vhclExprtnDay", "Dia de Vencimento"),
              "tabela": ("qttnPlansTableSelect", "Tabela"), "fipe": ("vhclFipeCode", "Código FIPE")}
SITUACAO_CAMPO = {"OK": "ok", "DIVERGENTE": "diverge", "ALERTA": "conferir", "NAO_VERIFICAVEL": "conferir"}

TRABALHOS = {}  # código → situação do trabalho (fila, rodando, pronto, erro, pulado)
_trava = threading.Lock()
# Vários cards ao mesmo tempo: cada analista tem a faixa dela (o card de uma não espera o da outra; os dela vão em
# ordem) e a análise automática é mais uma faixa, que só pega vaga quando nenhuma analista está esperando.
# No máximo config.SIMULTANEOS cards rodando. O OCR continua um documento por vez (robo/motor_ocr.py).
_vez = threading.Condition()  # protege RODANDO e a fila; quem espera vaga dorme aqui
RODANDO = {}  # pedido → faixa (nome do analista, ou FAIXA_AUTO)
FAIXA_AUTO = "automático"
_LENDO_LISTA = "\0lendo a lista do filtro"  # a faixa automática segura uma vaga enquanto lê a lista (abre navegador)
# (vaga de trabalho de fundo começa com "\0": não é card, não aparece na tela. Os evals usam "\0evals")


class _Fila:
    """Pedidos dos analistas esperando a vez, na ordem em que chegaram, cada um na faixa de quem pediu primeiro."""

    def __init__(self):
        self.pedidos = []  # (pedido, faixa)

    def put(self, pedido, faixa):
        with _vez:
            self.pedidos.append((pedido, faixa))
            _vez.notify_all()

    def tirar_todos(self):
        with _vez:
            tirados = [p for p, _ in self.pedidos]
            self.pedidos.clear()
            return tirados

    def empty(self):
        return not self.pedidos

    def livre(self):
        """O próximo pedido que pode começar já: há vaga e a faixa dele está parada. Chamar com _vez."""
        if len(RODANDO) >= config.SIMULTANEOS:
            return None
        ocupadas = set(RODANDO.values())
        return next(((p, f) for p, f in self.pedidos if f not in ocupadas), None)

    def analista_esperando(self):
        with _vez:
            return self.livre() is not None


FILA = _Fila()


def _gravar_indice():
    PASTA.mkdir(parents=True, exist_ok=True)
    INDICE.write_text(json.dumps(TRABALHOS, ensure_ascii=False, indent=1), encoding="utf-8")


def _atualizar(pedido, **dados):
    with _trava:
        TRABALHOS[pedido] = {**TRABALHOS.get(pedido, {}), **dados}
        _gravar_indice()


def documentos_ia(pasta_card, imagens):
    """Uma chamada da luna com TODAS as fotos que podem ser documento (vistoria + anexos das abas Atividades, Cotações e
    Contato): ela diz o que
    cada uma realmente é e lê só o que está nela. Grava em documentos_ia.json e não pergunta de novo."""
    # pelo espaço em que foi enviada OU porque a análise por foto viu um documento nela (CNH no espaço das chaves)
    vistas = _ler_json(pasta_card / "analise_fotos.json").get("fotos") or {}
    rotulos = [rot for rot in imagens if (DOCUMENTOS.search(rot) and not NAO_DOCUMENTO.search(rot))
               or (vistas.get(rot) or {}).get("tipo_real") in ("cnh", "crlv", "comprovante", "selfie")][:16]
    if not rotulos:
        return None
    cache = pasta_card / "documentos_ia.json"
    if cache.exists():
        dados = json.loads(cache.read_text(encoding="utf-8"))
        if dados.get("_versao") == VERSAO_DOCS and dados.get("_rotulos") == rotulos:
            return dados
    ordem = "\n".join(f"{i}) {rot}" for i, rot in enumerate(rotulos, 1))
    resposta = gpt.perguntar_gpt("Documentos · o que cada foto é + leitura", PERGUNTA_DOCS.replace("{n}", str(len(rotulos)))
                                 .replace("{ordem}", ordem), [imagens[r] for r in rotulos], modelo=gpt.MODELO, esforco="low")
    for item in resposta.get("imagens") or []:
        n = item.get("n")
        item["rotulo"] = rotulos[n - 1] if isinstance(n, int) and 0 < n <= len(rotulos) else ""
    resposta.update(_rotulos=rotulos, _versao=VERSAO_DOCS)
    cache.write_text(json.dumps(resposta, ensure_ascii=False, indent=1), encoding="utf-8")
    return resposta


def escolher_documentos(bruto, card, atuais, texto_de=lambda rotulo: ""):
    """Qual imagem vale para cada documento: CNH com o nome/CPF do card (ou a marcada "correta"), CRLV com a placa do card,
    comprovante legível, selfie só com pessoa visível. Devolve os campos lidos + avisos (CNHs de pessoas diferentes etc.).
    texto_de(rótulo) = o OCR da foto, só letras e números. É ele que evita descartar um documento bom porque a IA leu uma
    letra errada: se o CPF, o nome ou o chassi do card está escrito ali, o documento é deste card."""
    itens = [i for i in (bruto or {}).get("imagens") or [] if i.get("rotulo")]
    so_digitos = lambda t: re.sub(r"\D", "", str(t or ""))
    do_card = {k: "" if atuais.get(n) in VAZIOS else atuais.get(n) or "" for k, n in arbitro.CAMPOS.items()}
    nome_card, cpf_card = set(_palavras(do_card["nome"])), so_digitos(do_card["cpf"])
    avisos, fotos, saida = [], {}, {"cnh": {}, "crlv": {}, "comprovante": {}, "sexo": "", "telefones": [],
                                    "_cnhs": [], "_crlvs": [], "_de_outro": []}
    dado = lambda i: i.get(i["tipo"]) or {}  # a leitura do próprio tipo: "cnh" ou "rg"

    def da_pessoa(i):
        # nome incompleto no card ("lucas"): vale se TODAS as palavras do card estão no nome da CNH (vira incerteza mais abaixo)
        nome = set(_palavras(dado(i).get("nome_completo")))
        if (cpf_card and so_digitos(dado(i).get("cpf")) == cpf_card) or (nome_card and (len(nome & nome_card) >= 2 or nome_card <= nome)):
            return True
        escritos = [arbitro.letras(do_card[k]) for k in ("cpf", "cnh", "nome")]
        return any(len(v) >= 9 and v in texto_de(i["rotulo"]) for v in escritos)

    def so_pelo_nome_parcial(i):
        nome = set(_palavras(dado(i).get("nome_completo")))
        return not (cpf_card and so_digitos(dado(i).get("cpf")) == cpf_card) and len(nome & nome_card) < 2 and bool(nome_card) and nome_card <= nome

    lidos = [i for i in itens if i.get("tipo") in ("cnh", "rg") and any(dado(i).values())]
    saida["rgs_lidos"] = [so_digitos(dado(i).get("rg")) for i in lidos]
    cnhs = [i for i in lidos if i["tipo"] == "cnh"]
    if not cnhs and lidos:  # o associado mandou RG (identidade) em vez de CNH: nome, CPF, RG e datas saem dele
        cnhs = lidos
        saida["identidade"] = "RG"
    if cnhs:
        cnhs.sort(key=lambda i: (da_pessoa(i), "corret" in i["rotulo"].lower(), bool(i.get("legivel"))), reverse=True)
        certa = cnhs[0]
        saida["cnh"], fotos["CNH do associado"] = dado(certa), certa["rotulo"]
        nomes = {" ".join(_palavras(dado(i).get("nome_completo"))) for i in cnhs} - {""}
        if len(nomes) > 1:
            avisos.append(f"há CNHs de pessoas diferentes nos documentos ({'; '.join(sorted(nomes))}): usei a de '{certa['rotulo']}'")
        if arbitro.cnpj_valido(cpf_card):
            saida["empresa"] = True  # cadastro de empresa: a CNH é do responsável, não do "associado"
        elif (nome_card or cpf_card) and not da_pessoa(certa) and (dado(certa).get("nome_completo") or dado(certa).get("cpf")):
            saida["cnh_de_outra_pessoa"] = dado(certa).get("nome_completo") or f"CPF {dado(certa)['cpf']}"
        elif so_pelo_nome_parcial(certa):
            saida["cnh_pelo_nome_parcial"] = " ".join(sorted(nome_card)).title()
        if not saida.get("cnh_de_outra_pessoa"):  # todas as fotos da mesma pessoa contam (frente, verso, RG)
            nome, cpf = " ".join(_palavras(saida["cnh"].get("nome_completo"))), so_digitos(saida["cnh"].get("cpf"))
            saida["_cnhs"] = [i["rotulo"] for i in lidos if cpf and so_digitos(dado(i).get("cpf")) == cpf
                              or fuzz.token_sort_ratio(" ".join(_palavras(dado(i).get("nome_completo"))), nome) >= 75]
    placa = _so_letras(card.get("placa"))
    crlvs = [i for i in itens if i.get("tipo") == "crlv"]
    do_veiculo = {**do_card, "placa": placa or do_card["placa"]}
    outros = [i for i in crlvs if arbitro.de_outro_veiculo(dado(i).get("placa"), texto_de(i["rotulo"]), do_veiculo)]
    crlvs = [i for i in crlvs if i not in outros]
    crlvs.sort(key=lambda i: (any(dado(i).values()), _so_letras(dado(i).get("placa")) == placa, bool(i.get("legivel"))), reverse=True)
    if crlvs and any(dado(crlvs[0]).values()):
        saida["crlv"], fotos["CRLV do veículo"] = dado(crlvs[0]), crlvs[0]["rotulo"]
    elif outros:
        avisos.append(f"o CRLV enviado é de outra placa ({dado(outros[0]).get('placa')}): não usado")
    saida["_crlvs"], saida["_de_outro"] = [i["rotulo"] for i in crlvs], [i["rotulo"] for i in outros]
    comps = [i for i in itens if i.get("tipo") == "comprovante" and any((i.get("comprovante") or {}).values())]
    if comps:
        comps.sort(key=lambda i: bool(i.get("legivel")), reverse=True)
        saida["comprovante"], fotos["comprovante de endereço"] = comps[0]["comprovante"], comps[0]["rotulo"]
    pessoas = [i for i in itens if i.get("pessoa_visivel") and i.get("sexo_aparente") in ("masculino", "feminino")]
    if pessoas:
        pessoas.sort(key=lambda i: "selfie" in i["rotulo"].lower(), reverse=True)
        saida["sexo"], fotos["selfie do associado"] = pessoas[0]["sexo_aparente"], pessoas[0]["rotulo"]
        saida["sexo_em_duas_fotos"] = len(pessoas) > 1 and len({i["sexo_aparente"] for i in pessoas}) == 1
    o_que = {"veiculo": "uma foto do veículo", "outro": "outra coisa (ou está ilegível)"}
    avisos += [f"foto no lugar errado: o espaço '{i['rotulo']}' não tem o documento, tem {o_que[i['tipo']]}" for i in itens
               if re.search(r"cnh|crlv|documento do ve|comprovante", i["rotulo"], re.I) and i.get("tipo") in o_que]
    saida["telefones"] = [(so_digitos(t), i["rotulo"]) for i in itens for t in i.get("telefones") or [] if len(so_digitos(t)) >= 10]
    saida.update(_fotos=fotos, avisos=avisos)
    return saida


def _ler_json(arquivo):
    return json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}


def _origem(f):
    """De onde a imagem veio no CRM: fotos da vistoria ou anexo (aba Atividades ou Cotações)."""
    if f.get("anexo") or re.search(r"anexo", f["rotulo"], re.I):
        return f"Anexo · aba {f.get('aba') or ('Cotações' if re.search(r'cota', f['rotulo'], re.I) else 'Atividades')}"
    return "Vistoria · espaço da foto"


def _palavras(t):
    return regras.sem_acento(str(t or "")).upper().split()


def _so_letras(t):
    # sem acento: "Citroën" = "CITROEN" (antes o Ë ficava e a marca dava divergente)
    return re.sub(r"\W", "", regras.sem_acento(str(t or "")))


# marca escrita de outro jeito no CRLV/FIPE → nome no CRM. Ex.: CRLV "MMC/L200" = Mitsubishi; CRM "VW - VolksWagen"
MARCAS = {"MMC": "MITSUBISHI", "VW": "VOLKSWAGEN", "VOLKS": "VOLKSWAGEN", "GM": "CHEVROLET", "CHEV": "CHEVROLET",
          "MB": "MERCEDES", "MBENZ": "MERCEDES", "BENZ": "MERCEDES", "LR": "LANDROVER", "LAND": "LANDROVER",
          "ROVER": "LANDROVER", "HYUNDAI": "HYUNDAI", "CAOA": "", "IMP": "", "I": ""}


def marcas(t):
    """Nomes de marca de um texto, já traduzidos: "I/MMC" → {MITSUBISHI}; "VW - VolksWagen" → {VOLKSWAGEN}."""
    texto = regras.sem_acento(str(t or "")).replace(".", "")  # "M.BENZ" → "MBENZ"
    return {MARCAS.get(p, p) for p in re.split(r"[^A-Z0-9]+", texto) if p} - {""}


def mesma_marca(a, b):
    ma, mb = marcas(a), marcas(b)
    return bool(ma & mb) or _so_letras(a) in _so_letras(b) or _so_letras(b) in _so_letras(a)


# ---------------- telefone e e-mail: o consultor informa (não aparece em documento) ----------------

def fone_de_enfeite(numero):
    """Telefone que não é de verdade: (00) 00000-0000, 900000000, 99999-9999, DDD 00, número curto."""
    d = re.sub(r"\D", "", str(numero or ""))
    if not d:
        return False
    local = d[2:] if len(d) in (10, 11) else d
    return (len(d) not in (10, 11) or d.startswith("0") or len(set(local)) <= 1 or len(set(local[1:])) <= 1
            or local.lstrip("9").strip("0") == "")


DOMINIOS_EMAIL = {"gmail.com", "hotmail.com", "hotmail.com.br", "outlook.com", "outlook.com.br", "live.com", "msn.com",
                  "yahoo.com", "yahoo.com.br", "icloud.com", "me.com", "bol.com.br", "uol.com.br", "terra.com.br",
                  "ig.com.br", "globo.com", "globomail.com", "r7.com", "protonmail.com", "proton.me", "zipmail.com.br"}


def problema_email(email):
    """(problema, sugestão). problema "" = formato certo. Regras da Barbara: acento, espaço, falta de @, final do e-mail."""
    import difflib
    import unicodedata

    e = str(email or "")
    if not e.strip():
        return "e-mail vazio", ""
    limpo = unicodedata.normalize("NFKD", e).encode("ascii", "ignore").decode().replace(" ", "").lower()
    if " " in e:
        return "o e-mail tem espaço", limpo
    if limpo != e.lower():
        return "o e-mail tem acento ou cedilha", limpo
    if e.count("@") != 1:
        return ("falta o @" if "@" not in e else "tem mais de um @"), ""
    usuario, dominio = e.lower().split("@")
    if not usuario or not re.fullmatch(r"[a-z0-9._%+\-]+", usuario) or usuario[0] == "." or usuario[-1] == ".":
        return "a parte antes do @ tem caractere inválido", ""
    if not re.fullmatch(r"[a-z0-9\-]+(\.[a-z0-9\-]+)+", dominio):
        return f"o final do e-mail ('@{dominio}') está incompleto", ""
    if dominio in DOMINIOS_EMAIL:
        return "", ""
    parecido = difflib.get_close_matches(dominio, DOMINIOS_EMAIL, 1, 0.8)
    if parecido:
        return f"'@{dominio}' parece erro de digitação de '@{parecido[0]}'", f"{usuario}@{parecido[0]}"
    return "conferir", ""  # domínio que não é dos comuns (pode ser de empresa): só olhar


# ---------------- resultado campo a campo ----------------

PLACA_ANTIGA, PLACA_MERCOSUL = re.compile(r"[A-Z]{3}\d{4}"), re.compile(r"[A-Z]{3}\d[A-Z]\d{2}")


def placa_mercosul(p):
    """Placa antiga → a mesma placa no padrão Mercosul (o 2º número vira letra: 0=A ... 9=J). ROW7893 → ROW7I93."""
    p = _so_letras(p)
    return p[:4] + "ABCDEFGHIJ"[int(p[4])] + p[5:] if PLACA_ANTIGA.fullmatch(p) else p


def _chassi_lido(analise):
    """Só a sequência com cara de chassi: a IA às vezes junta comentário ("9BW... (alguns caracteres não estão nítidos)")."""
    import unicodedata

    texto = unicodedata.normalize("NFKD", str(analise.get("chassi_visivel") or "")).encode("ascii", "ignore").decode()
    # chassi vem em maiúsculas (às vezes em grupos: "9BW AB45U XT1234567"); o comentário da IA vem em minúsculas
    grupos = [g.replace(" ", "") for g in re.findall(r"[A-Z0-9]+(?: [A-Z0-9]+)*", texto)]
    return max((g for g in grupos if len(g) >= 6), key=len, default="")


def _ajustar(campo, chave, atual, fotos_chassi, vistas, avisos, placa_card, ocr=None):
    """Depois do campo criado: foto do chassi (só registro de incerteza) e placa física no padrão antigo."""
    if chave == "chassi":
        for rot, x in fotos_chassi.items():
            # o OCR local leu nessa foto um chassi igual ao do card (ou só com caracteres parecidos): a foto está boa;
            # a IA erra chassi gravado (ROP8F19: foto nítida e inteira, a IA leu "9BWAC5B?8P008796" e disse incompleta)
            pelo_ocr = [c for c in ((ocr or {}).get(rot) or {}).get("achados", {}).get("chassi", [])
                        if atual and (c == _so_letras(atual) or incertezas.iguais_parecidos(c, _so_letras(atual)))]
            if pelo_ocr:
                continue
            # a IA lendo chassi gravado ainda não é confiável (27/11: nas 3 fotos reais conferidas ela errou as 3, inclusive
            # dizendo "incompleto" em foto inteira e nítida): só vai para o registro de incertezas, não muda o campo
            visivel = _chassi_lido(x)
            if x.get("chassi_completo") is False or 0 < len(visivel) < 17:
                incertezas.anotar(placa_card, "Chassi (foto)", visivel, "a IA achou a foto do chassi incompleta (não confirmado)", rot)
            elif len(visivel) == 17 and atual and visivel != _so_letras(atual) and not incertezas.iguais_parecidos(visivel, _so_letras(atual)):
                incertezas.anotar(placa_card, "Chassi (foto)", visivel, f"a IA leu diferente do card {atual} (não confirmado)", rot)
    if chave == "placa" and atual and PLACA_MERCOSUL.fullmatch(_so_letras(atual)):
        for rot, x in vistas.items():
            v = x.get("veiculo") or {}
            lida = _so_letras(v.get("placa_visivel"))
            if "erro" in x or not lida or rot.startswith(("Documento", "Anexo")):
                continue
            # certeza: os caracteres lidos são do formato antigo (LLL9999) e convertidos dão a placa do card
            if PLACA_ANTIGA.fullmatch(lida) and placa_mercosul(lida) == _so_letras(atual):
                motivo = (f"o veículo ainda está com a placa no padrão antigo ({lida}, foto '{rot}') e o card/CRLV é Mercosul "
                          f"({atual}): a placa física precisa ser trocada")
                avisos.append(motivo)
                campo.update(status="diverge", prova=None, pode_preencher=False, pode_trocar=False, nota=" · ".join(filter(None, [campo["nota"], motivo])))
                break
            # a IA disse "padrão antigo" mas leu os caracteres no formato Mercosul: ela se contradiz, só olhar
            if v.get("placa_padrao") == "antiga" and incertezas.iguais_parecidos(placa_mercosul(lida), _so_letras(atual)):
                motivo = (f"na foto '{rot}' a IA achou a placa com cara de padrão antigo (cinza), mas leu {lida}: "
                          "confira se a placa física já é Mercosul")
                avisos.append(motivo)
                campo.update(status="conferir" if campo["status"] == "ok" else campo["status"], pode_preencher=False,
                             nota=" · ".join(filter(None, [campo["nota"], motivo])))
                incertezas.anotar(placa_card, "Placa física (foto)", lida, "IA: padrão antigo × caracteres Mercosul", rot)
                break


def montar(pasta_card, r, codigo, segundos=None, custo=None):
    """Junta conferência + propostas de preenchimento num resultado por campo da tela (o que a extensão mostra).
    `prova` de cada campo: True = o valor tem prova (duas leituras iguais, texto do PDF, dígito que fecha); False = uma leitura
    só; None = não é leitura (regra, planilha, FIPE). Sem prova não preenche nem acusa erro: `arbitro.validar`, no fim."""
    from . import lote
    from .analisar_fotos import e_documento, km_numero
    from .demo import ano_de_fabricacao, propor_preenchimento

    card, ocr, placa = r["card"], r.get("ocr") or {}, r["card"]["placa"]
    ler = lambda nome: json.loads((pasta_card / nome).read_text(encoding="utf-8")) if (pasta_card / nome).exists() else []
    atuais = {c["nome"]: c["valor"] for c in ler("card_cotacoes.json") + ler("card_contato.json") if c["nome"]}
    no_card = lambda nome: "" if atuais.get(nome) in VAZIOS else atuais[nome]
    fotos_json = next((Path(d["arquivo"]).parent / "fotos.json" for d in ocr.values()), None)
    fotos = json.loads(fotos_json.read_text(encoding="utf-8")) if fotos_json and fotos_json.exists() else []
    imagens = {f["rotulo"]: str(fotos_json.parent / f["arquivo"]) for f in fotos}
    imagens.update({rot: d.get("endireitada") or d["arquivo"] for rot, d in ocr.items()})  # documento de lado vai em pé
    pdfs = {f["rotulo"]: fotos_json.parent / f["pdf"] for f in fotos if f.get("pdf")}
    vistas = _ler_json(pasta_card / "analise_fotos.json").get("fotos") or {}
    so_digitos = arbitro.digitos
    campos, faltas, feitos = [], [], set()

    def foto_de(origem):  # "Documento do veículo - Aberto (dígito verificador OK)" → rótulo da foto
        # o rótulo mais longo que bate: "Anexo (Atividades): Cnh correta" não pode virar "Anexo (Atividades): Cnh"
        return max((rot for rot in imagens if origem and origem.startswith(rot)), key=len, default="")

    def novo(aba, nome, rotulo, encontrado, fonte, status, nota="", pode=True, atual=None, trocar=False, prova=None):
        atual = no_card(nome) if atual is None else "" if atual in VAZIOS else atual
        campos.append({"aba": aba, "nome": nome, "rotulo": rotulo, "atual": atual, "encontrado": encontrado, "fonte": fonte,
                       "foto": foto_de(fonte), "status": status, "nota": nota, "prova": prova,
                       "da_tela": bool(no_card(nome)),  # a extensão pode avisar se esse campo ficar vazio depois
                       "pode_preencher": pode and status == "sugerido" and nome != "vhclFipeCode",
                       # card com valor diferente do documento: a extensão oferece "usar o do documento" (o analista decide)
                       "pode_trocar": trocar and pode and status in ("conferir", "diverge") and bool(encontrado)
                                      and not str(encontrado).startswith("não encontrado")})
        feitos.add(nome)

    # 1) documentos: o que a IA leu em cada foto + o que o OCR local (e o texto do PDF) leu nas mesmas fotos
    try:
        bruto = documentos_ia(pasta_card, imagens)
    except (Exception, SystemExit) as e:  # SystemExit: a OpenAI recusou o pedido (ex.: sem crédito). O OCR ainda vale
        bruto = None
        faltas.append(f"IA nos documentos: {str(e)[:120]}")
    duvidosas = set()  # fotos que deixaram campo sem prova: ganham a segunda leitura, ampliada

    def linhas_de(rot):
        try:
            lidas = validar_docs.linhas_da_imagem(pasta_card, rot, imagens.get(rot), ocr)
            return lidas + (validar_docs.linhas_da_imagem(pasta_card, rot, imagens.get(rot), ocr, de_novo=True) if rot in duvidosas else [])
        except Exception as e:
            faltas.append(f"OCR de '{rot}': {str(e)[:120]}")
            return []

    pdf_de = lambda rot: arbitro.linhas_do_pdf(pdfs[rot]) if rot in pdfs else []
    # sem documento nenhum: tudo vira "não encontrado em nenhum documento"
    docs = escolher_documentos(bruto, card, atuais, lambda rot: arbitro.letras(" ".join(t for t, _ in linhas_de(rot))))
    do_card = {k: no_card(nome) for k, nome in arbitro.CAMPOS.items()}

    def decidir():
        lidas = arbitro.juntar(do_card, ocr, bruto, docs, linhas_de, pdf_de, vistas)
        return lidas, arbitro.julgar(do_card, lidas, card["veiculo"])

    leituras, decisoes = decidir()
    duvidosas.update(arbitro.em_duvida(decisoes, leituras))
    if duvidosas:
        leituras, decisoes = decidir()
    # os outros campos dos documentos: contas + segunda leitura do OCR
    checagem = validar_docs.checar(docs, linhas_de, no_card, regras.data_do_card(card))

    avisos, fotos_ia = list(docs["avisos"]), docs["_fotos"]
    avisos += [f"o anexo '{x['arquivo']}' (aba {x['aba']}) {x['motivo']}: o robô não leu, confira no card"
               for x in _ler_json(pasta_card / "anexos_nao_lidos.json") or []]
    fonte = lambda doc: f"{fotos_ia[doc]} (IA {gpt.MODELO})" if doc in fotos_ia else f"nenhum documento ({doc} não enviado)"
    sem = lambda doc: "" if doc in fotos_ia else f"não encontrado em nenhum documento: {doc} não foi enviado"
    digitos = lambda a, b: so_digitos(a) == so_digitos(b)

    def decidido(aba, chave, rotulo, doc, sem_doc):
        """Campo com todas as leituras julgadas pelo árbitro (robo/arbitro.py)."""
        nome, d = arbitro.CAMPOS[chave], decisoes[chave]
        if nome in feitos:
            return
        atual, achado, origem = no_card(nome), arbitro.texto(chave, d), arbitro.fonte(d["leituras"]) or fonte(doc)
        if d["st"] == "ok":
            novo(aba, nome, rotulo, atual, origem, "ok", d["por"])
        elif not achado:
            novo(aba, nome, rotulo, "não encontrado", origem, d["st"], d["por"] if d["por"] != "não encontrado" else sem_doc, pode=False)
        else:
            quem = "o chassi gravado no carro é" if {l["de"] for l in d["leituras"]} == {"gravado"} else "o documento diz"
            nota = " · ".join(filter(None, [f"{quem} {achado}; no card: {atual}" if atual else "", d["por"]]))
            # chassi de outro carro: não se sabe qual dos dois é o certo, então não há botão para trocar
            novo(aba, nome, rotulo, achado, origem, d["st"], nota, trocar=not d.get("outro_carro"), prova=d["st"] != "conferir")

    def avaliar(aba, nome, rotulo, achado, origem, atual=None, igual=None, nota_dif="", sem_doc="não encontrado no documento",
                dif="conferir", pode=True, enfeite=False, prova=None):
        """Card × documento: vazio no card → sugestão; igual → certo; diferente → precisa olhar, com o botão "usar o do
        documento" quando o valor tem prova. prova=None: quem diz é a segunda leitura (checagem).
        enfeite: "...", "-", "0", "S/N" no card contam como vazio (endereço; ali o botão aparece sempre)."""
        if nome in feitos:
            return
        atual = no_card(nome) if atual is None else "" if atual in VAZIOS else atual
        ch = checagem.get(nome) or {}
        if prova is None:
            prova = bool(ch.get("ocr")) and not ch.get("erro")
        placeholder = enfeite and atual and ENFEITE.match(str(atual))
        if not achado:
            novo(aba, nome, rotulo, "não encontrado", origem, "conferir", sem_doc, atual=atual)
            return
        bate = bool(atual) and not placeholder and (igual or (lambda a, b: _so_letras(a) == _so_letras(b)))(atual, achado)
        if "(IA " in origem:
            origem += (" · conta não fecha" if ch.get("erro") else " · OCR local confirma" if prova else " · card confere" if bate
                       else " · as leituras não batem" if ch.get("por") else " · só a IA leu")  # card igual à IA: duas leituras
        aviso = f"{ch['erro']}: a IA leu errado, confira no documento" if ch.get("erro") else \
            ch.get("por") or arbitro.SO_A_IA if not prova and not bate else ""
        if bate and ch.get("por") and not prova:  # a IA e o card dizem o mesmo, e a conta mostra que não pode ser
            novo(aba, nome, rotulo, achado, origem, "conferir", ch["por"], atual=atual, pode=False, prova=False)
        elif bate:
            novo(aba, nome, rotulo, achado, origem, "ok", atual=atual, pode=pode, prova=prova)
        elif not atual or placeholder:
            novo(aba, nome, rotulo, achado, origem, "sugerido", " · ".join(filter(None, [
                f"no card está só \"{atual}\"" if placeholder else "", aviso])), pode=pode, atual=atual, prova=prova)
        else:
            novo(aba, nome, rotulo, achado, origem, dif, " · ".join(filter(None, [nota_dif or f"no card: {atual}", aviso])),
                 pode=pode, atual=atual, trocar=prova or enfeite, prova=prova)

    # 2) aba Contato: CNH (ou RG), selfie e comprovante
    cnh, crlv_ia, comp = docs["cnh"], docs["crlv"], docs["comprovante"]
    f_cnh, sem_cnh = fonte("CNH do associado"), sem("CNH do associado") or "não encontrado na CNH"
    if docs.get("empresa"):
        avisos.append("o CPF do card é um CNPJ (empresa): RG, CNH, categoria e validade são os do responsável; confira o nome e a data de "
                      "abertura da empresa")
    elif docs.get("cnh_de_outra_pessoa"):  # nada dessa CNH é sugerido
        outra = docs["cnh_de_outra_pessoa"]
        avisos.append(f"a CNH enviada parece ser de outra pessoa ({outra}): campos da CNH não sugeridos")
        impressos = arbitro.nomes_no_documento(linhas_de(fotos_ia["CNH do associado"]))
        nitido = impressos.get("".join(arbitro.palavras(outra)), [(0, "")])[0][0]
        novo("Contato", "clntFullName", "Nome Completo", formatar.nome(outra), f_cnh, "diverge",
             "a CNH enviada tem outro nome: confira se é do associado", pode=False, prova=nitido >= arbitro.FORTE["nome"])
        cnh, sem_cnh = {}, "a CNH enviada é de outra pessoa"
    elif docs.get("cnh_pelo_nome_parcial"):
        parcial = docs["cnh_pelo_nome_parcial"]
        avisos.append(f"no card o nome está incompleto ('{parcial}'): usei a CNH de {cnh.get('nome_completo')} porque o nome bate "
                      "e não há CPF no card para confirmar. Confira se a CNH é mesmo do associado")
        incertezas.anotar(placa, "CNH do associado", cnh.get("nome_completo"),
                          f"CNH aceita só pelo nome incompleto do card ('{parcial}'), sem CPF para confirmar", f_cnh)
    decidido("Contato", "nome", "Nome Completo", "CNH do associado", sem_cnh)
    decidido("Contato", "cpf", "CPF", "CNH do associado", sem_cnh)
    contem = lambda a, b: _so_letras(a).startswith(_so_letras(b)) or _so_letras(b).startswith(_so_letras(a))
    # RG: o padrão novo é pôr o CPF; card com o número do RG (lido na CNH ou no RG enviado) também confere. Empresa: o RG do responsável
    cpf = so_digitos(decisoes["cpf"]["v"]) if cnh and not docs.get("empresa") else ""
    rgs = {x for x in [cpf, so_digitos(cnh.get("rg")), *(docs.get("rgs_lidos") or [])] if x}
    if docs.get("identidade") == "RG":
        avisos.append("o associado enviou RG (identidade) em vez de CNH: nome, CPF, RG e datas foram lidos do RG; "
                      "registro, validade e categoria da CNH não existem nele")
    rg_card = so_digitos(no_card("clntRG"))
    if cnh and len(rg_card) >= 6 and any(rg_card in so_digitos(t) for rot in docs["_cnhs"] for t, _ in linhas_de(rot)):
        rgs.add(rg_card)  # a IA leu outro número, mas o OCR achou no documento o que está no card
    avaliar("Contato", "clntRG", "RG", rg_card if rg_card in rgs else cpf or so_digitos(cnh.get("rg")), f_cnh, igual=digitos,
            sem_doc=sem_cnh, nota_dif=f"no card: {no_card('clntRG')} · " + ("o padrão é repetir o CPF" if cpf else "na CNH está outro"),
            prova=decisoes["cpf"]["st"] != "conferir" if cpf else None)
    decidido("Contato", "cnh", "CNH (nº registro)", "CNH do associado", sem_cnh)
    # verso da CNH nova: a faixa lida por máquina traz nascimento, validade e sexo com dígito de controle
    faixa = {k: v for rot in (docs["_cnhs"] if cnh else []) for k, v in arbitro.faixa_da_cnh(linhas_de(rot)).items()}
    for nome, rotulo, chave, na_faixa, igual in (
            ("clntExpdt", "Órgão Expedidor", "orgao_expedidor", "", contem),
            ("clntExpdtDate", "Data Expedição", "data_emissao", "", digitos),
            ("clntfrstQual", "Data 1ª habilitação", "primeira_habilitacao", "", digitos),
            ("clntCNHExpir", "Validade CNH", "validade", "validade", digitos),
            ("clntBirthdate", "Data Nascimento", "data_nascimento", "nascimento", digitos)):
        achado = faixa.get(na_faixa) or cnh and (checagem.get(nome) or {}).get("v") or (cnh.get(chave) or "").upper()
        if nome == "clntBirthdate" and docs.get("empresa"):  # é o que as analistas põem ali: FMF6F79, FML3E15
            novo("Contato", nome, rotulo, "não encontrado", f_cnh, "ok" if no_card(nome) else "conferir",
                 "cadastro de empresa (CNPJ): aqui vai a data de abertura da empresa, que não está na CNH", pode=False)
            continue
        avaliar("Contato", nome, rotulo, achado, f_cnh, igual=igual, sem_doc=sem_cnh, prova=True if faixa.get(na_faixa) else None,
                nota_dif=f"no card: {no_card(nome)} · na CNH: {achado}")
    # Categoria: seleção múltipla escondida (fSelect); o valor atual a extensão lê na tela e compara
    avaliar("Contato", "clntCNHCategory", "Categoria", re.sub(r"[^A-E]", "", (cnh.get("categoria") or "").upper()), f_cnh,
            atual="", sem_doc=sem_cnh)
    if not docs.get("empresa"):
        sexo = {"masculino": "Masculino", "feminino": "Feminino", "M": "Masculino", "F": "Feminino"}.get(faixa.get("sexo") or docs["sexo"], "")
        avaliar("Contato", "clntGender", "Sexo", sexo, f_cnh if faixa.get("sexo") else fonte("selfie do associado"),
                prova=bool(faixa.get("sexo") or docs.get("sexo_em_duas_fotos")),
                sem_doc="não encontrado: nenhuma foto mostra o associado", nota_dif="o card diz outro; confira pela foto")
    if not atuais.get("clntPhoneMobile2"):  # regra interna: sem segundo celular, preencher com zeros
        novo("Contato", "clntPhoneMobile2", "Telefone celular 2", "00000000000", "regra: sem 2º celular, tudo 0", "sugerido")

    # telefone principal: quem informa é o consultor (regra da Barbara: não aparece em documento). Só é divergente se for
    # número de enfeite (900000000, (00) 00000-0000...): aí é preciso pedir outro
    textos = " ".join(" ".join(d.get("texto") or []) for d in ocr.values())
    fones = list(docs["telefones"])
    fones += [(m, "OCR dos documentos") for m in re.findall(r"\d{10,11}", re.sub(r"[\s().-]", "", textos))]
    celular = so_digitos(atuais.get("clntPhoneMobile1"))
    achado = next(((n, doc) for n, doc in fones if celular and len(n) >= 8 and (n.endswith(celular[-8:]))), None)
    if celular and fone_de_enfeite(celular):
        novo("Contato", "clntPhoneMobile1", "Telefone celular", "número de enfeite", "regra: telefone informado pelo consultor",
             "diverge", f"o número do card ({atuais['clntPhoneMobile1']}) não é um telefone de verdade: peça o número ao consultor")
    elif celular:
        novo("Contato", "clntPhoneMobile1", "Telefone celular", atuais["clntPhoneMobile1"],
             f"{achado[1]} (IA/OCR)" if achado else "informado pelo consultor (telefone não aparece em documento)", "ok")
    elif fones:
        novo("Contato", "clntPhoneMobile1", "Telefone celular", fones[0][0], f"{fones[0][1]} (IA/OCR)", "sugerido",
             "número escrito num documento: pode não ser o do associado", prova=False)
    else:
        novo("Contato", "clntPhoneMobile1", "Telefone celular", "não encontrado", "informado pelo consultor", "conferir",
             "celular vazio no card: peça o número ao consultor")
    problema, correto = problema_email(atuais.get("clntEmail"))
    email = atuais.get("clntEmail") or ""
    if problema == "":
        novo("Contato", "clntEmail", "E-mail", email, "conferência do formato (e-mail não aparece em documento)", "ok")
    elif problema == "conferir":
        novo("Contato", "clntEmail", "E-mail", email, "conferência do formato", "conferir",
             "o final do e-mail não é dos comuns (gmail, hotmail, outlook...): confira se está certo")
    else:
        novo("Contato", "clntEmail", "E-mail", correto or problema, "conferência do formato",
             "conferir" if problema == "e-mail vazio" else "diverge",
             f"{problema}" + (f": o certo seria {correto}" if correto else "") + " · peça a correção ao consultor",
             pode=False, atual=email)
    f_comp = fonte("comprovante de endereço")
    sem_comp = sem("comprovante de endereço") or "não encontrado no comprovante"
    # endereço do comprovante: "..."/"0"/"S/N" no card vira sugestão; diferente → conferir com "usar o do documento"
    numero = lambda a, b: so_digitos(a).lstrip("0") == so_digitos(b).lstrip("0")  # "00115" = "115"
    end = dict(sem_doc=sem_comp, enfeite=True)
    avaliar("Contato", "clntAddressZipcode", "CEP", so_digitos(comp.get("cep")), f_comp, igual=digitos, **end)
    avaliar("Contato", "clntAddress", "Endereço", (comp.get("logradouro") or "").upper(), f_comp,
            igual=lambda a, b: len(set(_palavras(a)) & set(_palavras(b))) >= 2, **end)
    # só o número da casa: juntar todos os dígitos fazia de "6 Nr. C-2 Casa-2" o número 622
    escrito, no_campo = str(comp.get("numero") or "").strip(), no_card("clntAddressNumber")
    if formatar.sem_numero(escrito) and formatar.sem_numero(no_campo):  # comprovante "S/N" e card "00": os dois dizem o mesmo
        novo("Contato", "clntAddressNumber", "Número", no_campo, f_comp, "ok", f'casa sem número também no comprovante ("{escrito}")', pode=False)
    avaliar("Contato", "clntAddressNumber", "Número", formatar.numero_da_casa(escrito), f_comp, igual=numero, **{**end, "sem_doc":
            f'no comprovante está "{escrito}"' if escrito else sem("comprovante de endereço") or "não encontrado em nenhum documento"})
    avaliar("Contato", "clntAddressNeighborhood", "Bairro", (comp.get("bairro") or "").upper(), f_comp,
            igual=lambda a, b: _palavras(a) == _palavras(b), **end)

    # 3) aba Cotações: placa, chassi e renavam SEMPRE na tela (antes só se o OCR reconhecesse a foto como CRLV: ROP8F19)
    doc_veiculo = leituras["_fotos"]["veiculo"]
    # nota fiscal (zero km) no espaço do documento: o "RENAVAM.: 41900" dela é o código do MODELO e ela não tem placa (UUP4G67)
    e_nota = any(arbitro.NOTA_FISCAL.search(arbitro.letras(" ".join(t for t, _ in linhas_de(rot)))) for rot in doc_veiculo)
    fotos_chassi = {rot: x for rot, x in vistas.items() if rot.startswith("Número do chassi") and "erro" not in x}
    for chave, rotulo in (("placa", "Placa"), ("chassi", "Chassi"), ("renavam", "Renavam")):
        motivo = ("o documento do veículo é nota fiscal (zero km): ela não traz " + ("placa" if chave == "placa" else
                  "o renavam do veículo (o RENAVAM da nota é o código do modelo)") + "; confira no CRLV" if e_nota and chave != "chassi"
                  else "nenhum documento enviado mostrou esse número legível: confira na foto")
        decidido("Cotações", chave, rotulo, "CRLV do veículo", motivo)
        _ajustar(campos[-1], chave, do_card[chave], fotos_chassi, vistas, avisos, placa, ocr)

    # câmbio, vazio ou preenchido: o nome na FIPE (e no CRLV) contra o que a IA viu nas fotos do painel e da alavanca
    fp = r.get("fipe") or {}
    nome_fipe = f"{(fp.get('oficial') or {}).get('Modelo') or card['veiculo']} {(fp.get('provas') or {}).get('crlv_modelo') or ''}"
    alavanca = {rot: x["painel"]["cambio_automatico"] for rot, x in vistas.items()
                if "erro" not in x and not e_documento(rot, x) and (x.get("painel") or {}).get("cambio_automatico") is not None}
    cambio = arbitro.decidir_cambio(no_card("vhclShft"), nome_fipe, alavanca)
    if cambio:
        novo("Cotações", "vhclShft", "Câmbio", cambio["v"], next(iter(alavanca), "nome do modelo na FIPE"), cambio["st"], cambio["por"],
             trocar=True, prova=cambio["prova"])

    # o que o CRLV diz (as mesmas regras do --preencher): motor e vencimento
    try:
        propostas, f = propor_preenchimento(card, pasta_card, ocr)
        faltas += f
        for aba, nome, rotulo, _, valor, origem in propostas:
            if nome in ("vhclFuel", "vhclFbrctnYr") or nome in feitos:
                continue  # combustível e ano são comparados com a leitura da IA mais abaixo
            prova = None
            if nome == "vhclEngnNmbr":  # o motor não tem dígito para conferir: só vale lido com nitidez, ou do texto do PDF
                rot, motor = foto_de(origem), arbitro.letras(valor)
                prova = any(conf >= arbitro.FORTE["chassi"] and motor in arbitro.letras(t) for t, conf in linhas_de(rot) + pdf_de(rot))
            novo(aba, nome, rotulo, valor, origem, "sugerido", "" if prova is not False else arbitro.LEITURA_FRACA, prova=prova)
    except Exception as e:
        faltas.append(f"CRLV: {str(e)[:120]}")

    # veículo: CRLV + FIPE oficial + fotos
    f_crlv = fonte("CRLV do veículo")
    marca_card, _, resto = card["veiculo"].partition(",")
    ano_card = (re.search(r"(19|20)\d{2}$", card["veiculo"]) or [""])[0]
    modelo_card = resto.strip()[: -len(ano_card)].strip() if ano_card else resto.strip()
    vist = (r.get("vistoria_ia") or {}).get("veiculo") or {}
    especie = regras.sem_acento(f"{crlv_ia.get('especie_tipo', '')} {vist.get('tipo', '')}").upper()
    tipo = next((op for padrao, op in TIPO_CRM if re.search(padrao, especie)), "")
    avaliar("Cotações", "vhclType", "Tipo de veículo", tipo, f_crlv if crlv_ia.get("especie_tipo") else "fotos da vistoria (IA)",
            atual=card.get("tipo_veiculo", ""), igual=lambda a, b: _palavras(a)[:1] == _palavras(b)[:1])
    oficial = (r.get("fipe") or {}).get("oficial") or {}
    marca_doc = crlv_ia.get("marca") or oficial.get("Marca", "")
    avaliar("Cotações", "vhclBrand", "Marca", marca_doc.upper(), f_crlv if crlv_ia.get("marca") else "FIPE oficial",
            atual=marca_card.strip(), pode=False, igual=mesma_marca, dif="diverge", prova=None if crlv_ia.get("marca") else True)
    ano_chassi = (r.get("fipe") or {}).get("ano_pelo_chassi")
    ano_doc = so_digitos(crlv_ia.get("ano_modelo"))[-4:]
    ano_fab = so_digitos(crlv_ia.get("ano_fabricacao"))[-4:]
    # leitura da IA ou dedução pelo chassi: diferença é "conferir" (a IA pode ter lido o ano de fabricação, e há
    # fabricante que grava no 10º caractere do chassi o ano de fabricação, não o do modelo)
    nota_ano = (f"no CRLV (leitura da IA): fabricação {ano_fab or '?'} / modelo {ano_doc} · no card: {ano_card}" if ano_doc else
                f"só pelo chassi (10º caractere = {ano_chassi}); alguns fabricantes usam o ano de fabricação: confira no CRLV")
    avaliar("Cotações", "vhclFbrctnYrMdl", "Ano modelo", ano_doc or (str(ano_chassi) if ano_chassi else ""),
            f_crlv + (f" · chassi indica {ano_chassi}" if ano_chassi else ""), atual=ano_card, pode=False, nota_dif=nota_ano)
    # combustível e ano de fabricação: a IA e o OCR local lendo o mesmo CRLV (ou o texto do PDF)
    rot_crlv = fotos_ia.get("CRLV do veículo") or next(iter(doc_veiculo), "")
    origem = f"{rot_crlv} (IA {gpt.MODELO})" if rot_crlv in fotos_ia.values() else f"{rot_crlv} (OCR local)"
    do_ocr, do_pdf = " ".join(t for t, _ in linhas_de(rot_crlv)) if rot_crlv else "", " ".join(t for t, _ in pdf_de(rot_crlv))
    lidos = [formatar.opcao_combustivel(t) for t in (do_pdf, do_ocr, crlv_ia.get("combustivel"))]
    opcao = next(filter(None, lidos), "")
    if opcao:
        avaliar("Cotações", "vhclFuel", "Combustível", opcao, origem, igual=lambda a, b: formatar.combustivel(a) == b, dif="diverge",
                prova=bool(lidos[0]) or lidos.count(opcao) > 1, nota_dif=f"no CRLV: {opcao} · no card: {no_card('vhclFuel')}")
    ano_ocr = ano_de_fabricacao(f"{do_pdf} {do_ocr}", int(ano_card)) if ano_card else None
    ano = ano_fab if ano_fab and ano_card and int(ano_card) - int(ano_fab) in (0, 1) else str(ano_ocr or "")
    if ano:
        avaliar("Cotações", "vhclFbrctnYr", "Ano Fabricação", ano, origem, prova=ano == ano_fab == str(ano_ocr),
                nota_dif=f"no CRLV: fabricação {ano} / modelo {ano_doc or ano_card} · no card: {no_card('vhclFbrctnYr')}")
    if "vhclModel" not in feitos:
        fp = r.get("fipe") or {}
        versao = (fp.get("ia") or {}).get("versao") or ""
        st = {"OK": "ok", "DIVERGENTE": "diverge"}.get(fp.get("status"), "conferir")
        nota_modelo = "" if st == "ok" else (fp.get("detalhe") or "")[:400]
        # o modelo do card é o nome da FIPE do código do card e a IA escolheu essa mesma versão: confere.
        # A dúvida da FIPE (versão, valor) continua na nota e no campo Código FIPE
        from .fipe import _norm as norm_fipe
        nome_oficial = ((fp.get("oficial") or {}).get("Modelo") or "")
        # (vale também com a FIPE "divergente" por outro motivo, ex.: ano pelo chassi: o problema não é o modelo)
        if st != "ok" and modelo_card and norm_fipe(modelo_card) == norm_fipe(nome_oficial) \
                and (norm_fipe(versao) == norm_fipe(modelo_card) if versao else st == "conferir"):
            st, nota_modelo = "ok", "o modelo do card é o mesmo da FIPE e da versão que a IA escolheu · " + nota_modelo
        novo("Cotações", "vhclModel", "Modelo", " · ".join(filter(None, [crlv_ia.get("modelo") and f"CRLV: {crlv_ia['modelo']}",
                                                                          versao and f"IA/FIPE: {versao}"])) or "não encontrado",
             f"{f_crlv} + FIPE oficial {fp.get('mes', '')}", st, nota_modelo, pode=False, atual=modelo_card)
    igual_cor = lambda a, b: regras.sem_acento(a).upper()[:4] == regras.sem_acento(b).upper()[:4]
    cor_doc = (crlv_ia.get("cor") or vist.get("cor") or "").upper()
    cor = next((c for c in CORES_CRM if igual_cor(cor_doc, c)), cor_doc.title())
    duas = bool(vist.get("cor") and crlv_ia.get("cor"))
    avaliar("Cotações", "vhclClr", "Cor", cor, f_crlv if crlv_ia.get("cor") else "fotos da vistoria (IA)", atual="",
            prova=True if duas and igual_cor(vist["cor"], crlv_ia["cor"]) else None)
    if duas and not igual_cor(vist["cor"], crlv_ia["cor"]) and campos[-1]["nome"] == "vhclClr":
        campos[-1]["nota"] = f"nas fotos a IA viu {vist['cor']}"
    uf_nome = {sigla: nome for nome, sigla in regras.UF.items()}
    locais = [(uf_nome.get((crlv_ia.get("uf") or "").upper(), crlv_ia.get("uf") or ""), crlv_ia.get("municipio") or "", "CRLV"),
              (uf_nome.get((comp.get("uf") or "").upper(), comp.get("uf") or ""), comp.get("cidade") or "", "comprovante")]
    locais = [x for x in locais if x[0] or x[1]]
    for nome, rotulo, atual, i in (("qttnClientState", "Estado de circulação", card.get("estado_circulacao", ""), 0),
                                   ("qttnClientCity", "Cidade de circulação", card.get("cidade_circulacao", ""), 1)):
        achados = [(x[i], x[2]) for x in locais if x[i]]
        bate = next((a for a in achados if _palavras(a[0]) == _palavras(atual)), None)
        if not achados:
            novo("Cotações", nome, rotulo, "não encontrado", "CRLV e comprovante", "conferir", "não encontrado em nenhum documento",
                 pode=False, atual=atual)
        else:
            novo("Cotações", nome, rotulo, " · ".join(f"{a} ({doc})" for a, doc in achados), f_crlv,
                 "ok" if bate else "conferir", "" if bate else "circulação diferente do registro/endereço: confira", pode=False, atual=atual)

    # 4) km do painel (IA nas fotos): só vira sugestão um NÚMERO claro do hodômetro total. Texto livre da IA
    #    ("Aproximadamente...", "0 km/h; há também uma leitura...") ia direto para o campo do CRM
    painel = (r.get("vistoria_ia") or {}).get("painel") or {}
    if not atuais.get("vhclKmtr") and (painel.get("km") or painel.get("km_numeros")):
        numeros = sorted(set(painel.get("km_numeros") or [n for n in map(km_numero, painel.get("km") or []) if n is not None]))
        foto_painel = (painel.get("fotos") or [""])[0]
        if len(numeros) == 1:
            km = numeros[0]
            com_km = [rot for rot, v in vistas.items() for p in [v.get("painel") or {}] if (km_numero(p.get("km_total")) or km_numero(p.get("km"))) == km]
            # prova: o mesmo número em duas fotos, ou o OCR lendo na foto exatamente esses dígitos
            no_painel = lambda rot: any(d.lstrip("0") == str(km) for t, _ in linhas_de(rot) for d in re.findall(r"\d+", re.sub(r"[.\s]", "", t)))
            prova = len(com_km) > 1 or km >= 1000 and any(no_painel(rot) for rot in com_km[:2])
            novo("Cotações", "vhclKmtr", "Km", str(km), (com_km or [foto_painel])[0], "sugerido",
                 "o mesmo número em duas fotos" if len(com_km) > 1 else "a IA e o OCR local leram o mesmo número na foto" if prova else
                 "só a IA leu: confira olhando a foto do painel", prova=prova)
        else:
            lido = "; ".join(painel.get("km") or map(str, numeros))
            novo("Cotações", "vhclKmtr", "Km", "não lido com segurança", foto_painel, "conferir",
                 f"a IA não leu um número claro do hodômetro total ({lido[:200]}): leia na foto do painel", pode=False)
            incertezas.anotar(placa, "Km", lido[:200], "a IA não leu um número claro do hodômetro total", foto_painel)

    # 5) FIPE oficial do mês da cotação
    if oficial.get("Valor"):
        bate = _so_letras(oficial["Valor"]) == _so_letras(atuais.get("vhclFipeVl"))
        depois = fp.get("valor_atualizado")  # o CRM atualizou o valor num mês seguinte ao da cotação
        if not bate and depois and _so_letras(depois["valor"]) == _so_letras(atuais.get("vhclFipeVl")):
            novo("Cotações", "vhclFipeVl", "Valor FIPE", depois["valor"], f"FIPE oficial {depois['mes']}", "ok",
                 f"valor da tabela de {depois['mes']} (cotação de {fp.get('mes', '')}, que era {oficial['Valor']}): o CRM atualizou")
        else:
            novo("Cotações", "vhclFipeVl", "Valor FIPE", oficial["Valor"], f"FIPE oficial {fp.get('mes', '')}",
                 "ok" if bate else "diverge", "" if bate else f"FIPE oficial: {oficial['Valor']}")
    escolhida = ((fp.get("ia") or {}).get("versao") or "")
    if fp:
        cand = next((c for c in fp.get("candidatas") or [] if c.get("modelo") == escolhida), {})
        outra = escolhida and cand.get("codigo_fipe") and cand["codigo_fipe"] != atuais.get("vhclFipeCode")
        igual = not outra and oficial.get("CodigoFipe") and oficial["CodigoFipe"] == atuais.get("vhclFipeCode")
        # código igual ao do card e só dúvida entre versões: é "conferir" (laranja), não divergência; o texto diz isso
        nota = ("o código e o valor do card são os mesmos que o robô achou; a dúvida é só se a versão é essa mesmo · "
                if igual and fp.get("status") != "OK" else "") + fp.get("detalhe", "")[:400]
        novo("Cotações", "vhclFipeCode", "Código FIPE",
             f"{cand['codigo_fipe']} · {escolhida} · {cand.get('valor', '')}" if outra else oficial.get("CodigoFipe", ""),
             f"FIPE oficial {fp.get('mes', '')} + IA ({(fp.get('ia') or {}).get('certeza', '?')} certeza)"
             + (" · igual ao card" if igual else ""),
             "ok" if fp.get("status") == "OK" else "diverge" if fp.get("status") == "DIVERGENTE" else "conferir",
             nota + (" · o robô não troca o código FIPE: só sugere" if outra else ""), pode=False)

    # dia de vencimento vazio: o último liberado da planilha (antes só saía se houvesse CRLV lido pelo OCR)
    if not no_card("vhclExprtnDay") and "vhclExprtnDay" not in feitos:
        liberado = regras.vencimento_liberado(card.get("cooperativa", ""), regras.data_do_card(card))
        if liberado:
            novo("Cotações", "vhclExprtnDay", "Dia de Vencimento", liberado[0],
                 f"planilha VENCIMENTOS ({card.get('cooperativa')}): liberação desde {liberado[2]:%d/%m/%Y} → 1º boleto {liberado[1]}",
                 "sugerido", liberado[3] if len(liberado) > 3 else "")
    for c in campos:  # outro dia escolhido pelo analista: laranja (pode ser antecipação autorizada), nunca vermelho
        if c["nome"] == "vhclExprtnDay" and c["status"] == "sugerido":
            c["outro_valor"] = "conferir"

    # 6) o resto da conferência que tem campo na tela. Documento × card já foi julgado campo a campo, com a IA junto: aqui
    #    fica só se as fotos dos documentos dão para ler
    itens = {**r["itens"], "fotos_documento": lote.legibilidade(ocr)}
    for chave, (status, detalhe) in itens.items():
        if chave in ITEM_CAMPO and ITEM_CAMPO[chave][0] not in feitos:
            nome, rotulo = ITEM_CAMPO[chave]
            novo("Cotações", nome, rotulo, "", NOMES.get(chave, chave), SITUACAO_CAMPO.get(status, "conferir"), detalhe)

    vistoria = r.get("vistoria_ia") or {}
    fora = {x["foto"]: x["e"] for x in vistoria.get("fora_do_lugar") or []}
    avisos += [f"foto no lugar errado: o espaço '{rot}' recebeu {e}" for rot, e in fora.items()]
    avisos += [f"vidro aberto: {v['vidro'] or 'vidro'} na foto '{v['foto']}' (certeza {v.get('certeza') or '?'}): a vistoria pede os vidros fechados"
               for v in vistoria.get("vidros_abertos") or []]
    # central de fotos da extensão: cada imagem com a origem, o que a IA viu nela e o documento que ela virou
    usada = {rot: doc for doc, rot in fotos_ia.items()}
    lida = {i["rotulo"]: i.get("tipo") for i in (bruto or {}).get("imagens") or [] if i.get("rotulo")}
    galeria = [{"rotulo": f["rotulo"], "origem": _origem(f), "data": f.get("data") or "", "analise": vistas.get(f["rotulo"]),
                "lida_como": lida.get(f["rotulo"], ""), "usada_como": usada.get(f["rotulo"], ""), "fora_do_lugar": fora.get(f["rotulo"], "")}
               for f in fotos if f["rotulo"] in imagens]
    arbitro.validar(campos, placa)  # última porta: formato certo, vazio nunca é "certo", sem prova não preenche nem acusa
    _contornar(pasta_card, campos, imagens, {rot for doc, rot in fotos_ia.items() if doc != "selfie do associado"} | set(ocr)
               | set(leituras["_fotos"]["pessoa"]) | set(doc_veiculo))
    estados = {c["status"] for c in campos}
    geral = "DIVERGENTE" if "diverge" in estados else situacao(itens)
    return {
        "codigo": codigo, "placa": placa, "veiculo": card["veiculo"], "regras": arbitro.VERSAO,
        "situacao": "VERIFICAR" if geral == "OK" and "conferir" in estados else geral,
        "analisado_em": f"{datetime.now():%d/%m/%Y %H:%M}", "segundos": segundos, "custo_rs": custo,
        "campos": campos, "faltas": list(dict.fromkeys(faltas)), "avisos": avisos,
        "conferencia": [{"nome": NOMES.get(k, k), "status": s, "detalhe": d, "no_campo": k in ITEM_CAMPO} for k, (s, d) in itens.items()],
        "fipe": {"status": fp.get("status"), "detalhe": fp.get("detalhe"), "mes": fp.get("mes"), "valor": oficial.get("Valor"),
                 "modelo": oficial.get("Modelo"), "codigo": oficial.get("CodigoFipe"), "autenticacao": oficial.get("Autenticacao"),
                 "fonte": oficial.get("Fonte") or ("site da FIPE" if oficial else "")},
        "vistoria": {"estado_geral": max((k for k in vistoria.get("estado_geral") or {} if k != "nao_da_para_avaliar"),
                                     key=vistoria["estado_geral"].get, default=""), "km": painel.get("km"), "luzes": painel.get("luzes"),
                     "vidros": vistoria.get("vidros_danos", []), "vidros_abertos": vistoria.get("vidros_abertos", []), "fotos_com_problema": vistoria.get("fotos_com_problema", []),
                     "avarias": [a for a in vistoria.get("avarias", []) if a.get("gravidade") != "leve"],
                     "leves": sum(a.get("gravidade") == "leve" for a in vistoria.get("avarias", [])),
                     "fora_do_lugar": vistoria.get("fora_do_lugar", [])} if vistoria else None,
        "fotos": galeria,
        "incertezas": [x for x in incertezas.ANOTADAS if x["card"] == placa],
        "_imagens": imagens,
    }


def _contornar(pasta_card, campos, imagens, documentos):
    """Põe em cada campo lido de um documento a `caixa` de onde o valor está na foto (fração 0-1), para a extensão
    contornar. Usa o OCR local (de graça), uma foto por vez; guarda em contornos.json para não reler. Falhar aqui
    nunca derruba o card: o campo só fica sem contorno."""
    from . import contorno

    cache_arq = pasta_card / "contornos.json"
    cache = _ler_json(cache_arq)
    por_foto = {}
    for c in campos:
        valor = str(c.get("encontrado") or "")
        if c.get("foto") in documentos and valor and not valor.startswith("não encontrado"):
            por_foto.setdefault(c["foto"], {})[c["nome"]] = valor
    mudou = False
    for rot, valores in por_foto.items():
        chave = f"{rot}\n{imagens.get(rot)}\n{json.dumps(valores, sort_keys=True, ensure_ascii=False)}"
        if chave not in cache:
            try:
                cache[chave] = contorno.localizar(imagens[rot], valores)
            except Exception as e:
                print(f"⚠️ contorno de '{rot}' não saiu: {str(e)[:120]}")
                cache[chave] = {}
            mudou = True
        for c in campos:
            if c.get("foto") == rot and c["nome"] in cache[chave]:
                c["caixa"] = cache[chave][c["nome"]]
    if mudou:
        try:
            cache_arq.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


def _codigo_do_card(pasta_card):
    texto = (pasta_card / "card_atividades.txt").read_text(encoding="utf-8") if (pasta_card / "card_atividades.txt").exists() else ""
    m = re.search(r"ID:\s*(\w+)", texto)
    return m.group(1) if m else ""


def guardar(pasta_exec, res, pedido):
    """Salva resultado.json e registra o trabalho (a extensão acha pelo código do card ou pela placa)."""
    (pasta_exec / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    incertezas.salvar(pasta_exec)
    incertezas.ANOTADAS.clear()
    dados = {"estado": "pronto", "placa": res["placa"], "veiculo": res["veiculo"], "situacao": res["situacao"],
             "pasta": str(pasta_exec), "fim": time.time(), "campos": len(res["campos"]),
             "sugeridos": sum(c["status"] == "sugerido" for c in res["campos"]), "custo_rs": res["custo_rs"]}
    _atualizar(pedido, codigo=res["codigo"], **dados)


def carregar_indice():
    if INDICE.exists() and not TRABALHOS:
        TRABALHOS.update(json.loads(INDICE.read_text(encoding="utf-8")))


def importar(pasta_demo):
    """Monta o resultado de uma demo já rodada (sem abrir o CRM; a IA só lê os documentos se ainda não leu)."""
    carregar_indice()
    pasta_demo = Path(pasta_demo)
    r = json.loads((pasta_demo / "relatorio.json").read_text(encoding="utf-8"))[0]
    pasta_card = next(p for p in pasta_demo.iterdir() if p.is_dir() and (p / "card_cotacoes.json").exists())
    codigo = _codigo_do_card(pasta_card) or r["card"]["placa"]
    res = montar(pasta_card, r, codigo)
    guardar(pasta_demo, res, codigo)
    print(f"importado {codigo} · {res['placa']} · {len(res['campos'])} campo(s), "
          f"{sum(c['status'] == 'sugerido' for c in res['campos'])} sugerido(s)")
    return res


# ---------------- análise (uma de cada vez, navegador próprio, só leitura) ----------------

def _acrescentar(pedido, chave, valor):
    """Lista ao vivo do trabalho (chega de várias threads: fotos analisadas em paralelo)."""
    with _trava:
        TRABALHOS.setdefault(pedido, {})
        TRABALHOS[pedido][chave] = TRABALHOS[pedido].get(chave, []) + [valor]


_GANCHOS = {}


def _acompanhar(pedido):
    """Durante a conferência o lote avisa o painel (etapa, documento lido, foto vista). Aqui esses avisos vão para o
    trabalho do card da thread que avisou (por_card.pedido(): vários cards rodam ao mesmo tempo), e a página do
    assistente anima o card. Os ganchos são instalados uma vez; fora de um card, vai para o painel original.
    Devolve uma função que não desfaz nada (fica por compatibilidade)."""
    from . import painel

    with _trava:
        if not _GANCHOS:
            _GANCHOS.update(etapa=painel.etapa, passo=painel.passo, documento=painel.documento,
                            vistoria_foto=painel.vistoria_foto)

            def gancho(nome, no_card):
                def chamar(*args, **kwargs):
                    atual = por_card.pedido()
                    return no_card(atual, *args, **kwargs) if atual else _GANCHOS[nome](*args, **kwargs)
                return chamar
            painel.etapa = gancho("etapa", lambda pd, n, titulo: _atualizar(pd, etapa=titulo[:90], detalhe=""))
            # texto None = a etapa terminou (a FIPE manda passo(None, "confirmado")): mostra o resultado
            painel.passo = gancho("passo", lambda pd, grupo, texto, feito="": _atualizar(pd, detalhe=(texto or feito or "")[:90]))
            painel.documento = gancho("documento", lambda pd, rotulo, dados, arquivo: _acrescentar(pd, "lidos", rotulo))
            painel.vistoria_foto = gancho("vistoria_foto", lambda pd, rotulo, resposta: _acrescentar(pd, "vistas", rotulo))
    return lambda: None


def miniatura(pedido, i):
    """Foto reduzida (260 px) do card em análise, para a animação da página."""
    import cv2

    from .ocr import ler_imagem

    t = TRABALHOS.get(pedido) or {}
    arquivos = t.get("arquivos") or []
    if not t.get("pasta_fotos") or not 0 <= i < len(arquivos):
        return None
    chave = (t["pasta_fotos"], i)
    if chave not in _MINIATURAS:
        try:
            img = ler_imagem(Path(t["pasta_fotos"]) / arquivos[i])
        except Exception:
            return None
        if img is None:
            return None
        recente = time.time() - (Path(t["pasta_fotos"]) / arquivos[i]).stat().st_mtime < 1.5
        escala = 260 / max(img.shape[1], 1)
        img = cv2.resize(img, (260, max(1, int(img.shape[0] * escala))), interpolation=cv2.INTER_AREA)
        foto = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 72])[1].tobytes()
        if recente:
            return foto
        _guardar_miniatura(chave, foto)
        return foto
    return _MINIATURAS[chave]


_MINIATURAS = {}
LIMITE_MINIATURAS = 600  # ~15 MB; passou disso, começa de novo (as fotos são refeitas quando alguém pedir)


def _guardar_miniatura(chave, foto):
    if len(_MINIATURAS) >= LIMITE_MINIATURAS:
        _MINIATURAS.clear()
    _MINIATURAS[chave] = foto


def reduzida(caminho, largura=220):
    """Foto do resultado reduzida (miniatura da central de fotos). Guarda na memória: a faixa pede todas de uma vez."""
    import cv2

    from .ocr import ler_imagem

    if caminho not in _MINIATURAS:
        img = ler_imagem(caminho)
        if img is None:
            return None
        escala = largura / max(img.shape[1], 1)
        img = cv2.resize(img, (largura, max(1, int(img.shape[0] * escala))), interpolation=cv2.INTER_AREA)
        foto = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
        _guardar_miniatura(caminho, foto)
        return foto
    return _MINIATURAS[caminho]


TITULOS_TELA = {"01_crm": "PowerCRM aberto", "02_busca": "Buscando o card no funil", "card_contato": "Aba Contato",
                "card_cotacoes": "Aba Cotações", "card_vistoria": "Aba Vistoria"}
FOTO_BAIXADA = re.compile(r"^(\d{2})_(.+)\.(jpe?g|png|webp)$", re.I)


def _foto_tela(page, pasta_exec, nome):
    """Foto temporária da tela do CRM para a página mostrar o robô andando (se travar, segue sem ela)."""
    try:
        (pasta_exec / "telas").mkdir(exist_ok=True)
        page.screenshot(path=str(pasta_exec / "telas" / f"{nome}.png"), timeout=8000, animations="disabled")
    except Exception:
        pass


def _vigiar(pedido, inicio, parar):
    """Enquanto o robô está no CRM: as telas que ele salva e as fotos que vão sendo baixadas entram no trabalho, uma a uma."""
    while not parar.wait(0.7):
        with _trava:
            t = dict(TRABALHOS.get(pedido) or {})
        if t.get("estado") != "rodando":
            break
        pasta = Path(t.get("pasta") or ".")
        telas = sorted((f for f in list(pasta.glob("telas/*.png")) + list(pasta.glob("*/card_*.png")) if f.stem in TITULOS_TELA),
                       key=lambda f: f.stat().st_mtime)
        if len(telas) != len(t.get("telas") or []):
            _atualizar(pedido, telas=[{"titulo": TITULOS_TELA[f.stem], "arquivo": str(f)} for f in telas])
        if not (t.get("amostras") or t.get("placa")):  # card sem placa: as fotos ficam na pasta com o código do card
            continue
        amostras = config.PASTA_AMOSTRAS / (t.get("amostras") or t["placa"])
        try:
            novas = sorted(f.name for f in amostras.iterdir() if FOTO_BAIXADA.match(f.name) and f.stat().st_mtime >= inicio - 1)
        except OSError:
            continue
        if novas != (t.get("arquivos") or []):
            rotulo = lambda n: FOTO_BAIXADA.match(n).group(2).replace("___", " - ").replace("_", " ").capitalize()
            _atualizar(pedido, pasta_fotos=str(amostras), arquivos=novas, fotos=[rotulo(n) for n in novas])


def tela(pedido, i):
    """Tela do CRM reduzida (só o topo), para a janelinha da página."""
    import cv2

    from .ocr import ler_imagem

    telas = (TRABALHOS.get(pedido) or {}).get("telas") or []
    if not 0 <= i < len(telas):
        return None
    img = ler_imagem(telas[i]["arquivo"])
    img = img[: int(img.shape[1] * 0.62)]  # recorte 16:10 do topo (as abas do card são páginas compridas)
    escala = 720 / max(img.shape[1], 1)
    img = cv2.resize(img, (720, max(1, int(img.shape[0] * escala))), interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()


def analisar(pedido):
    from playwright.sync_api import sync_playwright

    from .explorar import buscar_card, gravar_rede, identificador, ler_card, salvar
    from .lote import conferir_card
    from .sessao import SessaoExpirada, abrir, esquecer_sessao, proteger

    incertezas.ANOTADAS.clear()  # o card anterior pode ter parado no meio, antes de guardar(): começa limpo
    inicio, chamadas = time.time(), len(custo_ia.DESTA_EXECUCAO)  # listas deste card (por_card.comecar em _rodar)
    limpo = re.sub(r"\W", "", pedido)
    pasta_exec = PASTA / f"{datetime.now():%Y%m%d-%H%M%S}-{limpo}"
    pasta_exec.mkdir(parents=True, exist_ok=True)
    _atualizar(pedido, estado="rodando", etapa="abrindo o PowerCRM (só leitura)", inicio=inicio, pasta=str(pasta_exec),
               fotos=[], arquivos=[], lidos=[], vistas=[], telas=[], detalhe="", fase="crm", placa="", veiculo="")
    parar = threading.Event()
    vigia = threading.Thread(target=_vigiar, args=(pedido, inicio, parar), daemon=True)
    vigia.start()
    with sync_playwright() as p:
        browser, ctx, page = abrir(p, login_automatico=True)
        try:
            proteger(ctx)
            rede = gravar_rede(ctx)
            _foto_tela(page, pasta_exec, "01_crm")
            _atualizar(pedido, etapa="buscando o card no funil")
            try:
                achados = buscar_card(page, pedido)
            except SessaoExpirada:  # a sessão salva venceu: apaga e abre a janela para o login (uma vez)
                browser.close()
                esquecer_sessao(carregada_em=inicio)  # outro card já entrou de novo depois disso? usa a dele
                _atualizar(pedido, etapa="sessão do PowerCRM vencida: entrando de novo com o login do .env")
                browser, ctx, page = abrir(p, login_automatico=True)
                proteger(ctx)
                rede = gravar_rede(ctx)
                _atualizar(pedido, etapa="buscando o card no funil")
                achados = buscar_card(page, pedido)
            _foto_tela(page, pasta_exec, "02_busca")
            if not achados:
                return _atualizar(pedido, estado="erro", etapa="", erro="nenhum card encontrado com essa busca")
            # teste oficial: só abre card com a tag da BARBARA (config.ANALISTAS_LIBERADAS), a não ser que o pedido seja
            # de quem está em config.IGNORAM_TAGS (Patrik): aí abre qualquer card, com ou sem tag (continua só lendo)
            with _trava:
                por = list((TRABALHOS.get(pedido) or {}).get("por") or [])
            sem_trava = [q for q in por if config.ignora_tags(q)]
            if sem_trava:
                print(f"{datetime.now():%H:%M:%S} · {pedido}: pedido de {', '.join(sem_trava)}, tags de analista ignoradas")
            livres = achados if sem_trava else [c for c in achados if config.card_liberado(c["analistas"])]
            if not livres:
                tags = ", ".join(achados[0]["analistas"]) or "sem tag de analista"
                return _atualizar(pedido, estado="pulado", etapa="",
                                  erro=f"card não está com a tag {'/'.join(sorted(config.ANALISTAS_LIBERADAS))} ({tags}): não foi aberto")
            alvo = livres[0]
            pasta_card = pasta_exec / identificador(alvo)
            pasta_card.mkdir(parents=True, exist_ok=True)
            salvar(pasta_card, "cards_filtro.json", [alvo])
            _atualizar(pedido, placa=alvo["placa"], amostras=identificador(alvo), veiculo=alvo["veiculo"],
                       etapa="lendo o card e baixando as fotos")
            pasta_fotos, _ = ler_card(page, ctx, alvo, pasta_card, rede, busca=pedido, liberadas=True,
                                      ignorar_tags=bool(sem_trava))
        finally:
            browser.close()
            parar.set()
            vigia.join(3)
    fotos = json.loads((pasta_fotos / "fotos.json").read_text(encoding="utf-8"))
    _atualizar(pedido, etapa="lendo os arquivos (OCR local)", fase="analise", pasta_fotos=str(pasta_fotos),
               fotos=[f["rotulo"] for f in fotos], arquivos=[f["arquivo"] for f in fotos])
    desfazer = _acompanhar(pedido)
    try:
        r = conferir_card(pasta_card, pasta_fotos, decidir_tabela.montar_regras())
    finally:
        desfazer()
    salvar(pasta_card, "conferencia.json", r)
    _atualizar(pedido, etapa="IA lendo os documentos (CNH, CRLV, comprovante) e montando o resultado", fase="documentos")
    custo = sum(d or 0 for _, _, d in custo_ia.DESTA_EXECUCAO[chamadas:]) * custo_ia.DOLAR
    res = montar(pasta_card, r, _codigo_do_card(pasta_card) or pedido, round(time.time() - inicio), round(custo, 4))
    guardar(pasta_exec, res, pedido)


# ---------------- análise automática ----------------
# Quando ninguém pediu nada, o robô lê a lista do filtro das analistas (o mesmo do lote: só lê o funil, não põe tag),
# analisa um card novo por vez e, ao acabar a lista, lê de novo. Pedido de analista passa sempre na frente.

ARQ_AUTO = PASTA / "auto.json"  # ligado/desligado (a tela /admin muda)
INTERVALO_AUTO = 60  # s entre um ciclo e outro: lê a lista, analisa todos os novos, e só 1 min DEPOIS de acabar lê de novo
ESPERA_ERRO_LISTA = 300  # s até tentar de novo quando não deu para ler a lista
TENTATIVAS_AUTO = 2  # card que deu erro é tentado de novo só até aqui (não fica em loop)
AUTO = {"pendentes": [], "proxima": 0.0, "ultima_lista": None, "na_lista": 0, "novos": 0, "erro": "",
        "tentativas": {}, "lendo": False}


def _ler_auto():
    try:
        return json.loads(ARQ_AUTO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _gravar_auto(**dados):
    ARQ_AUTO.parent.mkdir(parents=True, exist_ok=True)
    ARQ_AUTO.write_text(json.dumps({**_ler_auto(), **dados}), encoding="utf-8")


def auto_ligado():
    estado = _ler_auto()
    if "ligado" in estado:
        return bool(estado["ligado"])
    return config.ENV.get("auto", "1") != "0"


def refazer_desde():
    """Análise pronta antes deste instante (botão "reanalisar tudo" do /admin) não conta: o card é analisado de novo."""
    return float(_ler_auto().get("refazer_desde") or 0)


def reanalisar_tudo():
    """Limpa a fila (o card que está rodando termina) e faz a análise automática começar do zero."""
    cancelados = 0
    for pedido in FILA.tirar_todos():
        cancelados += 1
        _atualizar(pedido, estado="cancelado", etapa="", erro="fila limpa pelo admin (reanalisar tudo)")
    _gravar_auto(refazer_desde=time.time())
    AUTO.update(pendentes=[], tentativas={}, proxima=0.0, erro="")
    print(f"{datetime.now():%H:%M:%S} · admin mandou reanalisar tudo: fila limpa ({cancelados} pedido(s)), lendo a lista de novo")
    return cancelados


def limpar_fila():
    """Tira da fila os pedidos e os cards do lote automático (o que está rodando termina). Os cards tirados ficam
    "cancelado" e o automático não pega de novo: só voltam com pedido de analista ou "reanalisar tudo"."""
    agora = time.time()
    tirados = FILA.tirar_todos() + AUTO["pendentes"]
    AUTO["pendentes"] = []
    for pedido in dict.fromkeys(tirados):
        _atualizar(pedido, estado="cancelado", etapa="", erro="fila limpa pelo admin", fim=agora)
    AUTO["proxima"] = agora + INTERVALO_AUTO
    print(f"{datetime.now():%H:%M:%S} · admin limpou a fila: {len(set(tirados))} card(s) tirado(s)")
    return len(set(tirados))


def ligar_auto(ligado):
    _gravar_auto(ligado=bool(ligado))
    if ligado:
        AUTO["proxima"] = 0.0  # lê a lista já
    print(f"{datetime.now():%H:%M:%S} · análise automática {'ligada' if ligado else 'desligada'}")


def _ja_resolvido(codigo):
    """Já analisado (ou na fila/rodando) por código, qualquer que tenha sido a forma de pedir."""
    desde = refazer_desde()
    with _trava:
        for k, v in TRABALHOS.items():
            # "pulado" não conta: card pulado por tag de analista que depois foi liberada entra de novo
            if codigo not in (k, v.get("codigo")):
                continue
            if v.get("estado") in ("fila", "rodando"):
                return True
            if v.get("estado") in ("pronto", "cancelado") and (v.get("fim") or 0) >= desde:  # antes do "reanalisar tudo" não vale
                return True  # cancelado = tirado no "limpar fila": o automático não pega de novo
    return AUTO["tentativas"].get(codigo, 0) >= TENTATIVAS_AUTO


def _ler_lista_do_filtro():
    from playwright.sync_api import sync_playwright

    from .lote import listar, resumo
    from .sessao import abrir, esquecer_sessao, proteger

    with sync_playwright() as p:
        browser, ctx, page = abrir(p, login_automatico=True)
        try:
            proteger(ctx)
            itens, total, _ = listar(page, None, None)
        finally:
            browser.close()
    if total is None:  # não veio a contagem do funil: sessão vencida ou CRM fora; a próxima tentativa entra de novo
        esquecer_sessao()
        raise RuntimeError("não deu para ler a lista do filtro (sessão do CRM vencida ou CRM fora do ar)")
    return [resumo(i) for i in itens]


def _proximo_automatico():
    """Código do próximo card para a análise automática, ou None (desligada, esperando ou nada novo)."""
    if not auto_ligado():
        return None
    while AUTO["pendentes"]:
        codigo = AUTO["pendentes"].pop(0)
        if not _ja_resolvido(codigo):
            AUTO["tentativas"][codigo] = AUTO["tentativas"].get(codigo, 0) + 1
            _atualizar(codigo, estado="fila", etapa="", erro="", inicio=time.time(), por=["automático"])
            return codigo
    if time.time() < AUTO["proxima"]:
        return None
    AUTO["lendo"] = True
    try:
        cards = _ler_lista_do_filtro()
    except BaseException as e:  # SystemExit do login também: o servidor continua
        AUTO.update(erro=str(e)[:200] or type(e).__name__, proxima=time.time() + ESPERA_ERRO_LISTA)
        print(f"{datetime.now():%H:%M:%S} · análise automática: {AUTO['erro']}")
        return None
    finally:
        AUTO["lendo"] = False
    # teste oficial: só os cards com a tag da BARBARA (config.ANALISTAS_LIBERADAS)
    livres = [c["codigo"] for c in cards if config.card_liberado(c["analistas"])]  # sem placa (zero km) também
    novos = [c for c in livres if not _ja_resolvido(c)]
    AUTO["lista"] = [{k: c.get(k) for k in ("codigo", "placa", "veiculo", "analistas", "vistoria")} for c in cards]
    AUTO.update(pendentes=novos, ultima_lista=time.time(), na_lista=len(cards), novos=len(novos), erro="",
                proxima=time.time() + INTERVALO_AUTO)  # com novos, a hora certa é marcada quando o lote acabar
    print(f"{datetime.now():%H:%M:%S} · análise automática: {len(cards)} card(s) no filtro, {len(livres)} com a tag ({', '.join(sorted(config.ANALISTAS_LIBERADAS)) or 'nenhuma'}), "
          f"{len(novos)} novo(s) para analisar")
    return _proximo_automatico() if novos and not FILA.analista_esperando() else None  # analista esperando vai primeiro


def _ultimo_por_codigo():
    """código (e o que foi digitado no pedido) → último trabalho daquele card. Chamar com _trava."""
    por_codigo = {}
    for k, v in TRABALHOS.items():
        for chave in {k, v.get("codigo")} - {None, ""}:
            atual = por_codigo.get(chave)
            if not atual or (v.get("inicio") or 0) >= (atual.get("inicio") or 0):
                por_codigo[chave] = v
    return por_codigo


def situacoes(codigos):
    """Para o selo em cima de cada card no funil (extensão): só o necessário, dos códigos pedidos."""
    with _trava:
        por_codigo = _ultimo_por_codigo()
        return {c: {k: t.get(k) for k in ("estado", "fim", "situacao", "sugeridos", "etapa")}
                for c in codigos if (t := por_codigo.get(c))}


def situacao_auto():
    """Inclui a lista da última leitura do filtro, cada card com a situação do último trabalho dele."""
    with _trava:
        por_codigo = _ultimo_por_codigo()
        cards = []
        for c in AUTO.get("lista") or []:
            t = por_codigo.get(c["codigo"]) or {}
            cards.append({**c, **{k: t.get(k) for k in ("estado", "etapa", "erro", "inicio", "fim", "custo_rs", "situacao", "por")},
                          "esperando": c["codigo"] in AUTO["pendentes"]})
        da_lista = {c["codigo"]: c for c in AUTO.get("lista") or []}
        esperando = [{"codigo": k, **{c: (da_lista.get(k) or {}).get(c) for c in ("placa", "veiculo", "analistas")}}
                     for k in AUTO["pendentes"]]
    return {"ligado": auto_ligado(), "lendo_lista": AUTO["lendo"], "pendentes": len(AUTO["pendentes"]),
            "esperando": esperando, "agora": time.time(),
            "na_lista": AUTO["na_lista"], "novos_na_ultima": AUTO["novos"], "erro": AUTO["erro"],
            "ultima_lista": AUTO["ultima_lista"], "proxima": AUTO["proxima"] or None, "cards": cards}


def _rodar(pedido):
    """Um card, do começo ao fim, na thread que o pegou. Ao terminar, devolve a vaga."""
    por_card.comecar(pedido)  # custo e incertezas deste card numa lista só dele
    try:
        analisar(pedido)
    except BaseException as e:  # SystemExit do login, erro de rede...: o servidor continua de pé
        _atualizar(pedido, estado="erro", etapa="", erro=str(e)[:200] or type(e).__name__)
        traceback.print_exc()
    finally:
        incertezas.ANOTADAS.clear()
        del custo_ia.DESTA_EXECUCAO[:]  # o custo de cada card já foi para o resultado e para custos_ia.csv
        if TRABALHOS.get(pedido, {}).get("estado") == "rodando":
            _atualizar(pedido, estado="erro", etapa="", erro="parou sem resultado")
        with _vez:
            RODANDO.pop(pedido, None)
            _vez.notify_all()


def _despachante():
    """Pedidos dos analistas: começa cada um assim que a faixa do analista e uma vaga estiverem livres."""
    while True:
        with _vez:
            while not (item := FILA.livre()):
                _vez.wait(3)
            FILA.pedidos.remove(item)
            RODANDO[item[0]] = item[1]
        threading.Thread(target=_rodar, args=(item[0],), daemon=True, name=f"card-{item[0]}").start()


def _faixa_automatica():
    """Análise automática: um card por vez, só quando sobra vaga e nenhuma analista está esperando."""
    while True:
        with _vez:
            while (len(RODANDO) >= config.SIMULTANEOS or FAIXA_AUTO in RODANDO.values() or AUTO.get("dar_a_vez")  # evals esperando
                   or FILA.livre() is not None):
                _vez.wait(3)
            RODANDO[_LENDO_LISTA] = FAIXA_AUTO  # ler a lista abre um navegador: ocupa uma vaga
        try:
            pedido = _proximo_automatico()
        except BaseException:
            pedido = None
            traceback.print_exc()
        with _vez:
            RODANDO.pop(_LENDO_LISTA, None)
            if pedido:
                RODANDO[pedido] = FAIXA_AUTO
            _vez.notify_all()
        if not pedido:
            time.sleep(3)
            continue
        _rodar(pedido)
        if not AUTO["pendentes"]:
            AUTO["proxima"] = time.time() + INTERVALO_AUTO  # lote acabou: espera 1 min antes de ler a lista de novo


def _trabalho(chave):
    """O último trabalho pronto do card, pelo código ou pela placa (com ou sem hífen)."""
    with _trava:
        prontos = [dict(x) for x in TRABALHOS.values() if x.get("estado") == "pronto"]
    t = next((x for x in sorted(prontos, key=lambda x: -x.get("fim", 0))
              if chave in (x.get("codigo"), x.get("placa")) or _so_letras(x.get("placa")) == _so_letras(chave)), None)
    return t


def fipe_igual_confere(res):
    """Código FIPE igual ao do card e Valor FIPE batendo: "confere", mesmo com a IA em dúvida só entre versões.
    A dúvida não some: fica escrita na nota do item (e nas incertezas). Vale também para resultados já gravados."""
    campos = res.get("campos") or []
    valor_ok = any(c["nome"] == "vhclFipeVl" and c["status"] == "ok" for c in campos)
    # só a dúvida de versão ("IA sem certeza"); IA × regras discordando do MODELO continua "conferir"
    so_versao = str((res.get("fipe") or {}).get("detalhe") or "").startswith("IA sem certeza")
    for c in campos:
        if (c["nome"] == "vhclFipeCode" and c["status"] == "conferir" and valor_ok and so_versao and c.get("atual")
                and _so_letras(c["atual"]) == _so_letras(c.get("encontrado"))):
            c["status"] = "ok"
            if not c.get("nota", "").startswith("código e valor iguais ao card"):
                c["nota"] = ("código e valor iguais ao card; a IA só não teve certeza da versão (confira se quiser) · "
                             + re.sub(r"^o código e o valor do card são os mesmos.*?· ", "", c.get("nota") or ""))
            if (res.get("fipe") or {}).get("status") == "ALERTA":  # o quadro "FIPE oficial" do painel segue o campo
                res["fipe"]["status"] = "OK"
    # Modelo: o do card é o nome oficial da FIPE do código do card e a IA não apontou outra versão → confere
    from .fipe import _norm as norm_fipe

    codigo_ok = any(c["nome"] == "vhclFipeCode" and c["status"] == "ok" for c in campos)
    oficial = norm_fipe((res.get("fipe") or {}).get("modelo"))
    for c in campos:
        if c["nome"] != "vhclModel" or c["status"] != "conferir" or not c.get("atual") or norm_fipe(c["atual"]) != oficial:
            continue
        versao = re.search(r"IA/FIPE: (.+)$", str(c.get("encontrado") or ""))
        if (codigo_ok or so_versao) and (not versao or norm_fipe(versao.group(1)) == oficial):
            c["status"] = "ok"
            if not c.get("nota", "").startswith("o modelo do card é o mesmo"):
                c["nota"] = "o modelo do card é o mesmo da FIPE e da versão que a IA escolheu · " + (c.get("nota") or "")
    return res


def resultado(chave):
    t = _trabalho(chave)
    if not t:
        return None
    res = json.loads((Path(t["pasta"]) / "resultado.json").read_text(encoding="utf-8"))
    fipe_igual_confere(res)
    arbitro.validar(res["campos"])  # vale também para o resultado gravado antes de 28/12/2026 (Flex, nome, sem prova)
    obs = Path(t["pasta"]) / "observacoes.json"
    res["observacoes"] = json.loads(obs.read_text(encoding="utf-8")) if obs.exists() else []
    return res


def analistas():
    """chave → nome. Lido a cada pedido: chave nova vale sem reiniciar o servidor."""
    try:
        return json.loads(ANALISTAS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def nova_chave(nome):
    import secrets

    chave = secrets.token_urlsafe(12)
    with _trava:
        todas = analistas()
        todas[chave] = nome.strip()[:60]
        ANALISTAS.parent.mkdir(parents=True, exist_ok=True)
        ANALISTAS.write_text(json.dumps(todas, ensure_ascii=False, indent=1), encoding="utf-8")
    return chave


def ips_da_rede():
    import socket

    try:
        return sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {"127.0.0.1"})
    except OSError:
        return []


def posicao(pedido):
    """Lugar do pedido na faixa de quem pediu (1 = o próximo) e o card que está rodando nessa faixa.
    Sem pedido (/api/quem): o total na fila e um dos cards rodando."""
    with _vez:
        pedidos = list(FILA.pedidos)
        rodando = dict(RODANDO)
    faixa = next((f for p, f in pedidos if p == pedido), None)
    da_faixa = [p for p, f in pedidos if f == faixa] if faixa else []
    na_frente = [p for p, f in rodando.items() if not p.startswith("\0") and (f == faixa or not faixa)]
    with _trava:
        def resumo(k):
            v = TRABALHOS.get(k) or {}
            return {"pedido": k, "placa": v.get("placa"), "por": v.get("por") or []}
        agora = resumo(na_frente[0]) if na_frente else None
    return {"posicao": da_faixa.index(pedido) + 1 if pedido in da_faixa else None, "na_fila": len(pedidos),
            "rodando_agora": agora, "rodando": len([p for p in rodando if not p.startswith("\0")]),
            "simultaneos": config.SIMULTANEOS}


BANCO = PASTA / "assistente.db"  # SQLite: as observações dos analistas (a tela /admin lê daqui)


def _banco():
    """Conexão nova a cada uso (o servidor atende em várias threads). Cria a tabela e, na primeira vez,
    traz o que já estava no observacoes.csv."""
    import sqlite3
    from contextlib import closing, contextmanager

    @contextmanager
    def abrir():
        BANCO.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(BANCO, timeout=10)) as db:
            with db:  # commit no fim (rollback se der erro)
                yield db

    return abrir()


def preparar_banco():
    with _banco() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS observacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, data_hora TEXT, codigo TEXT, placa TEXT, analista TEXT, texto TEXT,
            campos_errados TEXT, preenchidos TEXT, pasta TEXT)""")
        if db.execute("SELECT COUNT(*) FROM observacoes").fetchone()[0] or not OBSERVACOES.exists():
            return
        with OBSERVACOES.open(encoding="utf-8-sig", newline="") as f:
            linhas = list(csv.DictReader(f, delimiter=";"))
        db.executemany("INSERT INTO observacoes (data_hora, codigo, placa, analista, texto, campos_errados, preenchidos, pasta) "
                       "VALUES (?,?,?,?,?,?,?,?)",
                       [(l.get("data_hora"), l.get("codigo"), l.get("placa"), l.get("analista"), l.get("observacao"),
                         json.dumps(l.get("campos_errados") or "", ensure_ascii=False),
                         json.dumps(l.get("preenchidos_pela_ia") or "", ensure_ascii=False), l.get("pasta")) for l in linhas])
        print(f"   banco: {len(linhas)} observação(ões) antigas trazidas do observacoes.csv")


def _gravar_no_banco(obs, pasta):
    with _banco() as db:
        db.execute("INSERT INTO observacoes (data_hora, codigo, placa, analista, texto, campos_errados, preenchidos, pasta) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (obs["data_hora"], obs["codigo"], obs["placa"], obs["analista"], obs["texto"],
                    json.dumps(obs["campos_errados"], ensure_ascii=False), json.dumps(obs["preenchidos"], ensure_ascii=False), str(pasta)))


def observar(dados, quem=""):
    """Observação do analista: o que estava errado no card ou o que a IA sugeriu/preencheu errado.
    quem: nome da chave (pela rede o nome vem da chave, não do que foi digitado)."""
    t = _trabalho(str(dados.get("codigo", "")))
    if not t:
        raise ValueError("card não analisado")
    corta = lambda v, n: str(v or "")[:n]
    obs = {"data_hora": f"{datetime.now():%d/%m/%Y %H:%M:%S}", "codigo": t["codigo"], "placa": t["placa"],
           "analista": corta(quem if quem and quem != "local" else (dados.get("analista") or quem), 60),
           "texto": corta(dados.get("texto"), 4000),
           # quem: "robo" (o robô errou) ou "card" (o robô acertou, o card é que estava errado). Extensão antiga não manda
           "campos_errados": [{k: corta(c.get(k), 300) for k in ("nome", "rotulo", "status", "sugerido", "no_card", "quem")}
                              for c in (dados.get("campos_errados") or [])[:40]],
           "preenchidos": {corta(k, 40): corta(v, 300) for k, v in list((dados.get("preenchidos") or {}).items())[:40]}}
    arquivo = Path(t["pasta"]) / "observacoes.json"
    _gravar_no_banco(obs, t["pasta"])
    with _trava:
        todas = (json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else []) + [obs]
        arquivo.write_text(json.dumps(todas, ensure_ascii=False, indent=1), encoding="utf-8")
        novo = not OBSERVACOES.exists()
        with OBSERVACOES.open("a", encoding="utf-8-sig" if novo else "utf-8", newline="") as f:
            w = csv.writer(f, delimiter=";")
            if novo:
                w.writerow(["data_hora", "codigo", "placa", "analista", "observacao", "campos_errados", "preenchidos_pela_ia", "pasta"])
            w.writerow([obs["data_hora"], obs["codigo"], obs["placa"], obs["analista"], obs["texto"],
                        " | ".join(f"{c['rotulo']}: sugerido {c['sugerido'] or '-'} (card {c['no_card'] or '-'})"
                                   + (" o card estava errado" if c["quem"] == "card" else "") for c in obs["campos_errados"]),
                        " | ".join(f"{k}={v}" for k, v in obs["preenchidos"].items()), t["pasta"]])
    return todas


# ---------------- administração (/admin) ----------------
# Senha em admin_senha= no .env (lida a cada pedido). Sem ela a administração fica desligada.

FOTO_LOGIN = re.compile(r"^login_falhou-\d{8}-\d{6}\.png$")


def _senha_admin():
    return config._ler_env().get("admin_senha", "")


def revogar_chave(chave):
    with _trava:
        todas = analistas()
        nome = todas.pop(chave, None)
        ANALISTAS.write_text(json.dumps(todas, ensure_ascii=False, indent=1), encoding="utf-8")
    return nome


def _custo_do_dia():
    """R$ gastos com IA hoje (custos_ia.csv) e quantas chamadas."""
    hoje, total, n = f"{datetime.now():%d/%m/%Y}", 0.0, 0
    try:
        with custo_ia.ARQUIVO.open(encoding="utf-8-sig", newline="") as f:
            for linha in csv.DictReader(f, delimiter=";"):
                if (linha.get("data_hora") or "").startswith(hoje):
                    n += 1
                    try:
                        total += float((linha.get("custo_brl") or "0").replace(",", "."))
                    except ValueError:
                        pass
    except OSError:
        pass
    return {"reais": round(total, 4), "chamadas": n}


def situacao_admin():
    from . import evals

    with _trava:
        trabalhos = [{"pedido": k, **{c: v.get(c) for c in ("estado", "etapa", "erro", "placa", "codigo", "por", "inicio", "fim")}}
                     for k, v in TRABALHOS.items()]
    from . import sessao

    hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    sessao_arq = sessao.arquivo_sessao()
    fotos = sorted((f.name for f in LOGS.glob("login_falhou-*.png")), reverse=True)[:5] if LOGS.exists() else []
    return {
        "versao": VERSAO,
        "analistas": [{"nome": n, "chave": c} for c, n in sorted(analistas().items(), key=lambda x: x[1].lower())],
        "fila": sorted((t for t in trabalhos if t["estado"] == "fila"), key=lambda t: t.get("inicio") or 0),
        "rodando": next((t for t in trabalhos if t["estado"] == "rodando"), None),
        "prontos_hoje": sum(1 for t in trabalhos if t["estado"] == "pronto" and (t.get("fim") or 0) >= hoje),
        "erros": sorted((t for t in trabalhos if t["estado"] == "erro"), key=lambda t: -(t.get("fim") or t.get("inicio") or 0))[:20],
        "custo_hoje": _custo_do_dia(),
        "sessao_crm": {"existe": sessao_arq.exists(),
                       "salva_em": f"{datetime.fromtimestamp(sessao_arq.stat().st_mtime):%d/%m/%Y %H:%M}" if sessao_arq.exists() else None,
                       "empresa": sessao.EMPRESA, "login_automatico": sessao.tem_credenciais(), "sem_tela": sessao.SEM_TELA},
        "fotos_login": fotos,
        "empresa": config.EMPRESA_VISUAL,
        "auto": situacao_auto(),
        "evals": {"alertas": evals.alertas(), "rodando": evals.ANDAMENTO["rodando"]},
        "automaticos_hoje": sum(1 for t in trabalhos if t["estado"] == "pronto" and (t.get("fim") or 0) >= hoje
                                and "automático" in (t.get("por") or [])),
    }


def analises_admin(limite=1000):
    """Histórico para a página Análises do /admin: cada card analisado (pedido ou automático), o mais recente primeiro."""
    campos = ("estado", "etapa", "erro", "placa", "codigo", "veiculo", "por", "inicio", "fim", "situacao", "sugeridos", "custo_rs")
    with _trava:
        lista = [{"pedido": k, **{c: v.get(c) for c in campos}} for k, v in TRABALHOS.items()]
    lista.sort(key=lambda t: -(t.get("fim") or t.get("inicio") or 0))
    return lista[:limite]


def observacoes_admin(limite=500):
    """As observações mais recentes primeiro, do banco."""
    with _banco() as db:
        linhas = db.execute("SELECT data_hora, codigo, placa, analista, texto, campos_errados, preenchidos FROM observacoes "
                            "ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
    resumo_campos = lambda cs: " | ".join(f"{c.get('rotulo')}: sugerido {c.get('sugerido') or '-'} (card {c.get('no_card') or '-'})" for c in cs)
    saida = []
    for data_hora, codigo, placa, analista, texto, campos, preench in linhas:
        try:
            campos, preench = json.loads(campos or "[]"), json.loads(preench or "{}")
        except ValueError:
            campos, preench = [], {}
        lista = campos if isinstance(campos, list) else []
        saida.append({"data_hora": data_hora, "codigo": codigo, "placa": placa, "analista": analista, "observacao": texto,
                      "campos_errados": resumo_campos([c for c in lista if c.get("quem") != "card"]) if lista else str(campos or ""),
                      "card_errado": resumo_campos([c for c in lista if c.get("quem") == "card"]),  # o robô acertou: o card é que estava errado
                      "preenchidos_pela_ia": " | ".join(f"{k}={v}" for k, v in preench.items()) if isinstance(preench, dict) else str(preench)})
    return saida


def log_admin(desde=None, linhas=400):
    """Terminal da tela /admin. Sem `desde`: as últimas linhas. Com `desde` (posição em bytes devolvida antes): só o que
    entrou depois. `arquivo` muda à meia-noite: a página recomeça quando ele muda."""
    nome = f"assistente-{datetime.now():%Y%m%d}.log"
    try:
        with (LOGS / nome).open("rb") as f:
            f.seek(0, 2)
            fim = f.tell()
            inicio = desde if desde is not None and 0 <= desde <= fim and fim - desde <= 400_000 else max(0, fim - 200_000)
            f.seek(inicio)
            bruto = f.read(fim - inicio)
    except OSError:
        return {"arquivo": nome, "pos": 0, "texto": "", "novo": True}
    corte = bruto.rfind(b"\n") + 1  # só linhas inteiras; o resto vem na próxima
    texto = bruto[:corte].decode("utf-8", errors="replace")
    novo = inicio != desde
    if novo:
        texto = "\n".join(texto.splitlines()[-linhas:]) + ("\n" if texto else "")
    return {"arquivo": nome, "pos": inicio + corte, "texto": texto, "novo": novo}


# ---------------- servidor ----------------

class Pedido(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _enviar(self, corpo, tipo="application/json", status=200):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", tipo + ("; charset=utf-8" if tipo.startswith(("text", "application/json")) else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Versao", str(VERSAO))
        self.end_headers()
        self.wfile.write(dados)

    def _quem(self):
        """Nome de quem chama, ou None (proibido). Sempre exige o cabeçalho do assistente (outro site não manda sem CORS).
        Pela rede: só com chave válida. No próprio PC (127.0.0.1, Host local contra outro domínio apontado para cá):
        a chave é opcional e, sem ela, o nome é "local"."""
        if self.headers.get(CABECALHO) != "1":
            return None
        nome = analistas().get(self.headers.get(CHAVE) or "")
        if nome:
            return nome
        host = (self.headers.get("Host") or "").split(":")[0]
        local = self.client_address[0] in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost")
        return "local" if local else None

    def _proibido(self):
        motivo = ("chave do analista ausente ou inválida: abra as opções da extensão e cole a sua chave"
                  if self.headers.get(CABECALHO) == "1" else "proibido")
        return self._enviar({"erro": motivo, "proibido": True}, status=403)

    def _admin_ok(self):
        """A senha vem no cabeçalho X-Admin (cabeçalho próprio: outro site não consegue mandar sem CORS).
        Senha errada espera 1 s, para não dar para chutar rápido."""
        import hmac

        senha = _senha_admin()
        if not senha:
            self._enviar({"erro": "administração desligada: coloque admin_senha= no .env do servidor", "desligada": True}, status=503)
            return False
        if not hmac.compare_digest((self.headers.get("X-Admin") or "").encode(), senha.encode()):
            time.sleep(1)
            self._enviar({"erro": "senha errada", "proibido": True}, status=403)
            return False
        return True

    def _admin_get(self, caminho, q):
        if not self._admin_ok():
            return
        if caminho == "/api/admin/situacao":
            return self._enviar(situacao_admin())
        if caminho == "/api/admin/observacoes":
            return self._enviar(observacoes_admin())
        if caminho == "/api/admin/analises":
            return self._enviar(analises_admin())
        if caminho == "/api/admin/evals":  # ?rodada=N: só aquela; sem isso, a versão atual das regras
            from . import evals

            m = re.fullmatch(r"rodada=(\d+)", q)
            return self._enviar(evals.painel(int(m.group(1)) if m else None))
        if caminho == "/api/admin/log":
            from urllib.parse import parse_qs

            pq = parse_qs(q)
            desde = (pq.get("desde") or [""])[0]
            mesmo_dia = (pq.get("arquivo") or [""])[0] == f"assistente-{datetime.now():%Y%m%d}.log"
            return self._enviar(log_admin(int(desde) if desde.isdigit() and mesmo_dia else None))
        m = re.match(r"^/api/admin/foto/(.+)$", caminho)
        if m and FOTO_LOGIN.match(m.group(1)) and (LOGS / m.group(1)).exists():
            return self._enviar((LOGS / m.group(1)).read_bytes(), "image/png")
        return self._enviar({"erro": "não encontrado"}, status=404)

    def _admin_post(self, caminho, corpo):
        if not self._admin_ok():
            return
        try:
            dados = json.loads(corpo or b"{}")
        except ValueError:
            return self._enviar({"erro": "JSON inválido"}, status=400)
        if caminho == "/api/admin/chave":
            nome = str(dados.get("nome") or "").strip()
            if not nome:
                return self._enviar({"erro": "escreva o nome do analista"}, status=400)
            chave = nova_chave(nome)
            print(f"{datetime.now():%H:%M:%S} · admin criou a chave de {nome}")
            return self._enviar({"ok": True, "nome": nome[:60], "chave": chave})
        if caminho == "/api/admin/auto":
            ligar_auto(bool(dados.get("ligado")))
            return self._enviar({"ok": True, "auto": situacao_auto()})
        if caminho == "/api/admin/reanalisar":
            cancelados = reanalisar_tudo()
            return self._enviar({"ok": True, "cancelados": cancelados, "auto": situacao_auto()})
        if caminho == "/api/admin/evals":
            from . import evals

            return self._enviar({"ok": evals.rodar_agora(), "andamento": evals.ANDAMENTO})
        if caminho == "/api/admin/limpar":
            return self._enviar({"ok": True, "cancelados": limpar_fila(), "auto": situacao_auto()})
        if caminho == "/api/admin/revogar":
            nome = revogar_chave(str(dados.get("chave") or ""))
            if nome is None:
                return self._enviar({"erro": "chave não existe"}, status=404)
            print(f"{datetime.now():%H:%M:%S} · admin revogou a chave de {nome}")
            return self._enviar({"ok": True, "nome": nome})
        return self._enviar({"erro": "não encontrado"}, status=404)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._enviar((Path(__file__).parent / "assistente.html").read_bytes(), "text/html")
        if self.path in ("/admin", "/admin/"):
            return self._enviar((Path(__file__).parent / "admin.html").read_bytes(), "text/html")
        if self.path.split("?")[0] in ("/revisao", "/revisao/"):  # mesa de revisão: a página pede a chave da analista
            return self._enviar((Path(__file__).parent / "revisao.html").read_bytes(), "text/html")
        if self.path.startswith("/api/admin/"):
            caminho, _, q = self.path.partition("?")
            return self._admin_get(caminho, q)
        quem = self._quem()
        if not quem:
            return self._proibido()
        if self.path == "/api/quem":  # a tela de opções da extensão testa a conexão aqui
            return self._enviar({"analista": quem, "versao": VERSAO, "empresa": config.EMPRESA_VISUAL, **posicao(None)})
        m = re.match(r"^/api/situacoes\?c=([\w,-]*)$", self.path)
        if m:  # selos no funil: até 300 códigos por vez
            return self._enviar(situacoes([c for c in m.group(1).split(",") if c][:300]))
        if self.path == "/api/fila":
            with _trava:
                return self._enviar(sorted(({"pedido": k, **v} for k, v in TRABALHOS.items()), key=lambda x: -x.get("inicio", 0)))
        m = re.match(r"^/api/resultado/([\w-]+)$", self.path)
        if m:
            res = resultado(m.group(1))
            if not res:
                chave = m.group(1)  # ainda na fila/rodando? a extensão mostra "analisando..."
                with _trava:
                    pedido, t = next(((k, dict(v)) for k, v in TRABALHOS.items() if chave in (k, v.get("codigo"), v.get("placa"))),
                                     (None, {}))
                # nomes das fotos e telas: a extensão mostra as imagens do card sendo analisadas (/api/miniatura e /api/tela)
                # motivo: por que foi pulado (tag de outra analista) ou deu erro, para o painel dizer em vez de só "não analisado"
                return self._enviar({"erro": "card não analisado", "estado": t.get("estado"), "etapa": t.get("etapa"),
                                     "motivo": t.get("erro") if t.get("estado") in ("pulado", "erro", "cancelado") else None,
                                     "fotos": len(t.get("fotos") or []), "vistas": len(t.get("vistas") or []),
                                     "lidos": len(t.get("lidos") or []), "pedido": pedido, "inicio": t.get("inicio"),
                                     "fase": t.get("fase"), "nomes_fotos": t.get("fotos") or [], "nomes_vistos": t.get("vistas") or [],
                                     "nomes_lidos": t.get("lidos") or [], "telas": [x["titulo"] for x in t.get("telas") or []],
                                     "por": t.get("por") or [], "empresa": config.EMPRESA_VISUAL, **posicao(pedido)},
                                    status=404)
            res.pop("_imagens", None)
            return self._enviar({**res, "empresa": config.EMPRESA_VISUAL})
        if self.path.startswith("/api/revisao/"):
            return self._revisao_get(self.path)
        m = re.match(r"^/api/tela/([\w-]+)/(\d+)$", self.path)
        if m:
            try:
                foto = tela(m.group(1), int(m.group(2)))
            except Exception:
                foto = None
            if foto:
                return self._enviar(foto, "image/jpeg")
        m = re.match(r"^/api/miniatura/([\w-]+)/(\d+)$", self.path)
        if m:
            foto = miniatura(m.group(1), int(m.group(2)))
            if foto:
                return self._enviar(foto, "image/jpeg")
        m = re.match(r"^/api/imagem/([\w-]+)\?(.+)$", self.path)
        if m:  # só fotos que fazem parte do resultado daquele card (mini=1: reduzida, para a faixa da central de fotos)
            from urllib.parse import parse_qs

            q = parse_qs(m.group(2))
            res = resultado(m.group(1))
            caminho = (res or {}).get("_imagens", {}).get((q.get("r") or [""])[0])
            if caminho and Path(caminho).exists():
                # c=<campo>: a foto com o contorno de onde o valor daquele campo foi lido
                campo = next((c for c in (res or {}).get("campos") or [] if c.get("nome") == (q.get("c") or [""])[0]
                              and c.get("foto") == q["r"][0] and c.get("caixa")), None)
                if campo and not q.get("mini"):
                    from . import contorno

                    foto = (contorno.recorte(caminho, campo["caixa"]) if q.get("recorte") else
                            contorno.desenhar(caminho, campo["caixa"], campo.get("rotulo") or ""))
                    if foto:
                        return self._enviar(foto, "image/jpeg")
                if q.get("mini"):
                    foto = reduzida(caminho)
                    if foto:
                        return self._enviar(foto, "image/jpeg")
                return self._enviar(Path(caminho).read_bytes(), "image/jpeg" if caminho.lower().endswith((".jpg", ".jpeg")) else "image/png")
        return self._enviar({"erro": "não encontrado"}, status=404)

    def _gravacao_post(self, caminho, corpo, quem):
        """Fase 2: login da analista no CRM e gravação dos campos aprovados. A senha só passa por gravar_crm.entrar."""
        from . import gravar_crm

        try:
            dados = json.loads(corpo or b"{}")
            if caminho == "/api/revisao/crm/entrar":
                return self._enviar({"ok": True, **gravar_crm.entrar(quem, dados.get("email"), dados.get("senha"))})
            if caminho == "/api/revisao/crm/sair":
                gravar_crm.sair(quem)
                return self._enviar({"ok": True, **gravar_crm.situacao(quem)})
            codigo = re.sub(r"[^\w-]", "", str(dados.get("codigo") or ""))[:30]
            return self._enviar({"ok": True, **gravar_crm.gravar(codigo, quem)})
        except PermissionError as e:
            return self._enviar({"erro": str(e)[:300], "precisa_login": "senha" in str(e)}, status=403)
        except (ValueError, AttributeError, TypeError) as e:
            return self._enviar({"erro": str(e)[:300]}, status=400)
        except Exception as e:  # PowerCRM fora do ar, tela mudou...
            return self._enviar({"erro": f"não deu certo: {str(e).splitlines()[0][:250] if str(e) else type(e).__name__}"}, status=502)

    def _revisao_get(self, caminho):
        from . import gravar_crm, revisao

        quem = self._quem()
        if caminho == "/api/revisao/crm":
            return self._enviar(gravar_crm.situacao(quem))
        m = re.match(r"^/api/revisao/gravacao/([\w-]+)$", caminho)
        if m:
            try:
                res, _t, itens, pulados = gravar_crm.plano(m.group(1))
            except ValueError as e:
                return self._enviar({"erro": str(e)}, status=404)
            return self._enviar({"plano": itens, "pulados": pulados, "liberado": gravar_crm.liberado(res["codigo"]),
                                 "andamento": gravar_crm.andamento(res["codigo"])})

        if caminho == "/api/revisao/cards":
            return self._enviar({"empresa": config.EMPRESA_VISUAL, "cards": revisao.cards()})
        if caminho == "/api/revisao/acuracia":
            return self._enviar(revisao.acuracia())
        if caminho == "/api/revisao/pendencias":
            return self._enviar({"empresa": config.EMPRESA_VISUAL, "pendencias": revisao.pendencias()})
        if caminho == "/api/revisao/exportar":
            return self._enviar(revisao.exportar_csv(), "text/csv")
        m = re.match(r"^/api/revisao/card/([\w-]+)$", caminho)
        if m:
            res = revisao.card(m.group(1))
            return self._enviar(res) if res else self._enviar({"erro": "card não analisado"}, status=404)
        return self._enviar({"erro": "não encontrado"}, status=404)

    def do_POST(self):
        if self.path.startswith("/api/admin/"):
            tamanho = int(self.headers.get("Content-Length", 0))
            if tamanho < 0 or tamanho > 10_000:
                return self._enviar({"erro": "grande demais"}, status=413)
            return self._admin_post(self.path, self.rfile.read(tamanho))
        quem = self._quem()
        if not quem:
            return self._proibido()
        if self.path not in ("/api/analisar", "/api/observacao", "/api/revisao/marcar", "/api/revisao/crm/entrar",
                             "/api/revisao/crm/sair", "/api/revisao/gravar"):
            return self._enviar({"erro": "não encontrado"}, status=404)
        tamanho = int(self.headers.get("Content-Length", 0))
        if tamanho < 0 or tamanho > 200_000:
            return self._enviar({"erro": "grande demais"}, status=413)
        corpo = self.rfile.read(tamanho)
        if self.path.startswith(("/api/revisao/crm/", "/api/revisao/gravar")):
            return self._gravacao_post(self.path, corpo, quem)
        if self.path == "/api/revisao/marcar":
            from . import revisao

            try:
                return self._enviar({"ok": True, "marcas": revisao.marcar(json.loads(corpo), quem)})
            except (ValueError, AttributeError, TypeError) as e:
                return self._enviar({"erro": str(e)[:200]}, status=400)
        if self.path == "/api/observacao":
            try:
                return self._enviar({"ok": True, "observacoes": observar(json.loads(corpo), quem)})
            except (ValueError, AttributeError, TypeError) as e:
                return self._enviar({"erro": str(e)[:200]}, status=400)
        try:
            pedido = re.sub(r"[^\w-]", "", json.loads(corpo)["codigo"])[:20]
        except (ValueError, KeyError, TypeError):
            return self._enviar({"erro": "mande {\"codigo\": \"...\"}"}, status=400)
        if not pedido:
            return self._enviar({"erro": "código vazio"}, status=400)
        with _trava:
            t = TRABALHOS.get(pedido, {})
            ja_estava = t.get("estado") in ("fila", "rodando")
            por = (t.get("por") or []) if ja_estava else []
        if ja_estava:  # outro analista já pediu o mesmo card: roda uma vez só e os dois veem
            if quem not in por:
                _atualizar(pedido, por=por + [quem])
            return self._enviar({"ok": True, "ja_estava": True, **posicao(pedido)})
        _atualizar(pedido, estado="fila", etapa="", erro="", inicio=time.time(), por=[quem])
        FILA.put(pedido, quem)
        print(f"{datetime.now():%H:%M:%S} · {quem} pediu {pedido}")
        return self._enviar({"ok": True, **posicao(pedido)})


LOGS = config.PASTA_SAIDA / "logs"


class _Log:
    """Copia o terminal para robo/saida/logs/assistente-AAAAMMDD.log (um arquivo por dia, com hora em cada linha)."""

    def __init__(self, original):
        self.original, self.inicio_linha, self._trava = original, True, threading.Lock()

    def write(self, texto):
        try:
            self.original.write(texto)
        except (OSError, ValueError, AttributeError):  # servidor sem terminal (Agendador de Tarefas): só o arquivo
            pass
        with self._trava:
            agora = datetime.now()
            linhas = texto.splitlines(keepends=True)
            saida = "".join((f"{agora:%H:%M:%S} " if self.inicio_linha or i else "") + l for i, l in enumerate(linhas))
            if linhas:
                self.inicio_linha = linhas[-1].endswith(("\n", "\r"))
            try:
                LOGS.mkdir(parents=True, exist_ok=True)
                with (LOGS / f"assistente-{agora:%Y%m%d}.log").open("a", encoding="utf-8") as f:
                    f.write(saida)
            except OSError:
                pass
        return len(texto)

    def flush(self):
        try:
            self.original.flush()
        except (OSError, ValueError, AttributeError):
            pass

    def __getattr__(self, nome):
        return getattr(self.original, nome)


def main():
    for fluxo in (sys.stdout, sys.stderr):  # saída redirecionada no Windows usa cp1252 e quebra com "→"/acentos
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.stdout, sys.stderr = _Log(sys.stdout), _Log(sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--empresa", metavar="SLUG", help="servidor desta empresa (padrao/empresas/SLUG/config.yaml): nome no CRM, "
                    "funil, tags, analistas, porta e pasta de saída próprios. Sem ela: a empresa do .env, como antes")
    ap.add_argument("--importar", nargs="+", help="pasta(s) de demo já rodada: vira resultado sem abrir o CRM")
    ap.add_argument("--sem-navegador", action="store_true", help="não abre a página do assistente")
    ap.add_argument("--porta", type=int, default=PORTA, help=f"porta do servidor (padrão {PORTA}; a extensão usa {PORTA})")
    ap.add_argument("--rede", action="store_true", help="(padrão; mantido por compatibilidade) atende as outras máquinas da rede")
    ap.add_argument("--local", action="store_true", help="atende só este PC (127.0.0.1), sem a rede")
    ap.add_argument("--nova-chave", metavar="NOME", help="cria a chave de um analista, mostra e sai")
    ap.add_argument("--chaves", action="store_true", help="lista os analistas com chave e sai")
    args = ap.parse_args()
    if args.nova_chave:
        print(f"Chave de {args.nova_chave}: {nova_chave(args.nova_chave)}")
        print("Cole nas opções da extensão (chrome://extensions → Assistente → Detalhes → Opções da extensão).")
        return
    if args.chaves:
        for chave, nome in analistas().items():
            print(f"{nome}: {chave}")
        return
    carregar_indice()
    preparar_banco()
    from . import gravar_crm, revisao

    revisao.ligar(sys.modules[__name__])
    revisao.preparar()
    gravar_crm.preparar_banco()
    if TRABALHOS:
        for t in TRABALHOS.values():  # o que estava rodando quando o servidor caiu
            if t.get("estado") in ("fila", "rodando"):
                t.update(estado="erro", etapa="", erro="servidor reiniciado: analise de novo")
    for pasta in args.importar or []:
        importar(pasta)
    ThreadingHTTPServer.allow_reuse_address = False  # no Windows duas instâncias na mesma porta não dão erro sem isto
    rede = not args.local
    servidor = ThreadingHTTPServer(("0.0.0.0" if rede else "127.0.0.1", args.porta), Pedido)
    threading.Thread(target=_despachante, daemon=True, name="despachante").start()
    threading.Thread(target=_faixa_automatica, daemon=True, name="automatico").start()
    from . import evals, limpeza

    marcados = evals.ligar_automatico(agendar=rede)  # com --local só roda no botão da administração
    dias_limpeza = limpeza.ligar_automatico()  # limpeza_dias= no .env: apaga fotos/documentos antigos uma vez por dia
    print(f"Assistente da {config.EMPRESA_VISUAL['nome']} em http://127.0.0.1:{args.porta} · SÓ LEITURA no CRM · Ctrl+C para encerrar")
    print(f"   saída em {config.PASTA_SAIDA} · regras: {config.ENV.get('regras_fonte', 'auto')} · analistas liberadas: "
          f"{', '.join(sorted(config.ANALISTAS_LIBERADAS)) or 'nenhuma'}")
    print("   limpeza de fotos e documentos: " + (f"os com mais de {dias_limpeza} dias, uma vez por dia" if dias_limpeza
          else "desligada (limpeza_dias= no .env)"))
    print("   evals: " + (f"às {' e '.join(marcados)} (agora são {datetime.now():%H:%M})" if marcados else
          "sem horário marcado, só no botão da administração"))
    if rede:
        print("Na rede: " + (" · ".join(f"http://{ip}:{args.porta}" for ip in ips_da_rede()) or "(IP não encontrado)"))
        print(f"   {len(analistas())} analista(s) com chave · crie na administração ou com --nova-chave \"Nome\"")
        print(f"   se as outras máquinas não conectarem: libere a porta {args.porta} no firewall desta máquina")
    print(f"Administração: http://{(ips_da_rede() or ['127.0.0.1'])[0] if rede else '127.0.0.1'}:{args.porta}/admin"
          + ("" if _senha_admin() else "  (DESLIGADA: coloque admin_senha= no .env)"))
    print(f"Revisão (analistas): http://{(ips_da_rede() or ['127.0.0.1'])[0] if rede else '127.0.0.1'}:{args.porta}/revisao")
    print("Extensão: chrome://extensions → Modo do desenvolvedor → Carregar sem compactação → pasta extensao/")
    if not args.sem_navegador:
        webbrowser.open(f"http://127.0.0.1:{args.porta}")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
