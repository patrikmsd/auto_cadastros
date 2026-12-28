"""Casos fixos: as observações das analistas de dezembro/2026 e erros de digitação plantados. Sem IA, sem CRM e sem gastar.

Só dados INVENTADOS (o repositório é público): os nomes não são de ninguém, e CPF, CNH e renavam são gerados aqui com o dígito
verificador certo. Os evals (robo/evals.py) rodam estes mesmos casos a cada rodada: se um deles quebrar, alguma mudança no
código trouxe de volta um erro que as analistas já tinham apontado.

Uso:  python -m robo.testar_arbitro
"""
import random
import string
import sys
from datetime import date

from . import arbitro, formatar, incertezas, regras, validar_docs
from .ocr import cpf_valido

CNH, CRLV = "Documento CNH do associado", "Documento do veículo - Aberto"


def ia(v, doc=CNH):
    return {"v": v, "de": "ia", "conf": 0, "doc": doc}


def ocr(v, conf=.99, doc=CNH):
    return {"v": v, "de": "ocr", "conf": conf, "doc": doc}


def pdf(v):
    return {"v": v, "de": "pdf", "conf": 1, "doc": CRLV}


def impresso(*linhas, conf=.99):
    """O texto de uma CNH, como o OCR devolve."""
    return [("\f", CNH)] + [(t, conf) for t in ("REPUBLICA FEDERATIVA DO BRASIL", "NOME E SOBRENOME", *linhas)]


def campo(nome, atual="", encontrado="", status="ok", **mais):
    return {"nome": nome, "rotulo": nome, "atual": atual, "encontrado": encontrado, "status": status, "fonte": "", "nota": "", "prova": None,
            "pode_preencher": status == "sugerido", "pode_trocar": False, **mais}


def na_tela(*args, **mais):
    return arbitro.validar([campo(*args, **mais)])[0]


DATAS = dict(zip(arbitro.DATAS_CNH, ("05/03/1985", "10/08/2004", "12/06/2023", "11/06/2033")))


def datas(chave, lidas=None, card=None, escritas=tuple(DATAS.values())):
    """O que sai para uma das 4 datas da CNH: (valor, tem prova?). lidas = onde a IA leu diferente do documento."""
    x = arbitro.datas_da_cnh({**DATAS, **(lidas or {})}, [(t, .99) for t in escritas], card or {}, date(2026, 12, 28)).get(chave)
    return x and (x["v"], x["prova"])


# ---------------- as observações das analistas ----------------

def casos():
    """(o que é, o que saiu, o que tem de sair). Cada linha é uma reclamação de verdade, com dados inventados."""
    st = lambda d: d["st"]
    cpf, cnh, chassi = numero("cpf", "123456789"), numero("cnh", "045678912"), "9BWAB45U9J4000123"

    # 1) combustível: o sistema só exporta com "Flex"
    for escrito in ("Alcool/Gasolina", "ALCOOL/GASOLINA", "Gasolina/Álcool", "ALCO/GASOL", "Etanol/Gasolina", "Flex"):
        yield f"Flex: {escrito}", formatar.combustivel(escrito), "Flex"
    for escrito in ("Gasolina", "Etanol", "Diesel", "Elétrico", "Gasolina/Elétrico", "GNV"):
        yield f"Flex: {escrito} não muda", formatar.combustivel(escrito), escrito
    x = na_tela("vhclFuel", "Alcool/Gasolina", "", "ok")
    yield "Flex: card com Alcool/Gasolina entra no Preencher tudo", (x["encontrado"], x["pode_preencher"], x.get("substitui")), ("Flex", True, True)

    # 4 e 5) nome sempre em CAIXA ALTA e sem acento
    yield "nome: José da Conceição Araújo", formatar.nome("José  da Conceição Araújo "), "JOSE DA CONCEICAO ARAUJO"
    yield "nome: D’Ávila Muñoz", formatar.nome("Zulmira D’Ávila Muñoz"), "ZULMIRA D'AVILA MUNOZ"
    x = na_tela("clntFullName", "Otávio Brandão Teste", "OTAVIO BRANDAO TESTE", "ok")
    yield "nome certo, só fora do formato: sugere trocar", (x["encontrado"], x["status"], x["pode_preencher"]), ("OTAVIO BRANDAO TESTE", "sugerido", True)
    yield "nome já no formato: certo", na_tela("clntFullName", "OTAVIO BRANDAO TESTE", "OTAVIO BRANDAO TESTE")["status"], "ok"
    yield "o robô nunca põe nome com acento", na_tela("clntFullName", "", "Otávio Brandão", "sugerido", prova=True)["encontrado"], "OTAVIO BRANDAO"

    # 6) campo vazio nunca é "certo"
    yield "e-mail vazio não é certo", na_tela("clntEmail", "", "", "ok")["status"], "conferir"
    yield "qualquer campo vazio não é certo", na_tela("vhclRenavam", "", "", "ok")["status"], "conferir"

    # 2) acusou erro com o card certo
    texto = impresso("OTAVIO BRANDAO TESTE", cpf)
    yield "nome: a IA dobrou uma letra, o documento está como no card", st(arbitro.decidir_nome("OTAVIO BRANDAO TESTE", [ia("OTTAVIO BRANDAO TESTE")], texto)), "ok"
    yield "nome: a IA inventou um DE", st(arbitro.decidir_nome("OTAVIO BRANDAO TESTE", [ia("OTAVIO DE BRANDAO TESTE")], texto)), "ok"
    yield "nome: documento no plástico, só a IA leu diferente", st(arbitro.decidir_nome("OTAVIO BRANDAO TESTE", [ia("OTAVIO BRANDAO TESTA")], [])), "conferir"
    yield "CPF: a IA leu um número que não fecha a conta", st(arbitro.decidir("cpf", cpf, [ia(trocar(cpf, 4))])), "ok"
    yield "CNH: a IA leu um número que não fecha a conta", st(arbitro.decidir("cnh", cnh, [ia(trocar(cnh, 4))])), "ok"
    yield "chassi: letra trocada pelo OCR numa foto ruim", st(arbitro.decidir("chassi", chassi, [ocr("9BWAB45U9J4000128", .7)], 2018)), "conferir"
    yield "chassi: igual ao documento", st(arbitro.decidir("chassi", chassi, [ia(chassi, CRLV), ocr(chassi, .8)], 2018)), "ok"
    yield "chassi: 9BW lido como 9BV num Volkswagen", st(arbitro.decidir("chassi", chassi, [ocr("9BV" + chassi[3:], .7)], 2018, marca="VW - VolksWagen")), "ok"
    yield "chassi: 9BV digitado errado no card de um Volkswagen", st(arbitro.decidir("chassi", "9BV" + chassi[3:], [ocr(chassi, .7)], 2018, marca="VW - VolksWagen")), "conferir"
    yield "PDF legível: vale o texto do PDF, não a IA", arbitro.decidir("chassi", "", [ia("9BWAB45U9J4000128", CRLV), pdf(chassi)], 2018)["v"], chassi

    # 3) valor inventado nunca entra no "Preencher tudo"
    x = arbitro.decidir("chassi", "", [ia(chassi, CRLV)], 2018)
    yield "chassi vazio e só a IA leu: precisa olhar", st(x), "conferir"
    x = na_tela("vhclChassi", "", chassi, "sugerido", prova=False)
    yield "sem prova: botão próprio, fora do Preencher tudo", (x["status"], x["pode_preencher"], x["pode_trocar"]), ("conferir", False, True)
    yield "chassi vazio, IA e OCR iguais: sugere", st(arbitro.decidir("chassi", "", [ia(chassi, CRLV), ocr(chassi, .8)], 2018)), "sugerido"
    x = na_tela("clntRegistration", "", trocar(cpf, 4), "sugerido", prova=True)
    yield "CPF impossível nunca entra no Preencher tudo", x["pode_preencher"], False
    yield "impossível: chassi com letra O", arbitro.possivel("chassi", "9BWAB45UOJ4000123"), False

    # o robô estava certo, e o card errado
    x = arbitro.decidir_nome("OTAVIO BRANDAO TEST", [ia("OTAVIO BRANDAO TESTE")], texto)
    yield "nome errado no card: acusa e mostra o certo", (st(x), x["v"]), ("diverge", "OTAVIO BRANDAO TESTE")
    x = arbitro.decidir("cnh", trocar(cnh, 7), [ia(cnh)])
    yield "CNH errada no card: acusa e mostra a certa", (st(x), x["v"]), ("diverge", cnh)
    x = arbitro.decidir("chassi", "9BWCD45U9J4777888", [{**ocr(chassi, .8), "de": "gravado"}], 2018)
    yield "chassi gravado de outro carro: acusa", (st(x), x["v"]), ("diverge", chassi)

    # câmbio: o nome na FIPE e a foto
    cambio = lambda *a: (arbitro.decidir_cambio(*a) or {}).get("st")
    yield "Sandero Authentique não é automático", arbitro.cambio_do_nome("SANDERO Authentique Hi-Flex 1.0 16V 5p"), ""
    yield "câmbio: card Manual, FIPE e foto automático", cambio("Manual", "TRACKER Premier 1.2 Turbo Flex Aut.", {"Painel": True}), "diverge"
    yield "câmbio: card Automático, FIPE Mec. e foto manual", cambio("Automático", "VIRTUS Sense 1.0 Flex Mec.", {"Painel": False}), "diverge"
    yield "câmbio: igual nas duas fontes", cambio("Manual", "KWID Zen 1.0 Flex 12V 5p Mec.", {"Painel": False}), "ok"
    yield "câmbio: FIPE e foto discordam", cambio("", "COROLLA XEi 2.0 Flex 16V Aut.", {"Painel": False}), "conferir"
    yield "câmbio: uma foto só mostra automático", arbitro.decidir_cambio("", "HB20 Comf. 1.0 Flex 12V", {"Painel": True})["prova"], False

    # datas da CNH: a data está mesmo no documento, mas pode ser a de outro campo
    nasc, primeira, emissao, validade = DATAS.values()
    yield "datas: IA e OCR iguais", [datas(k) for k in DATAS], [(v, True) for v in DATAS.values()]
    yield "datas: a IA pôs a 1ª habilitação na expedição", datas("data_emissao", {"data_emissao": primeira}), (emissao, False)
    yield "datas: a IA pôs a expedição na 1ª habilitação", datas("primeira_habilitacao", {"primeira_habilitacao": emissao}), (primeira, False)
    yield "datas: repetida, e o OCR não leu a certa", datas("data_emissao", {"data_emissao": primeira}, escritas=(nasc, primeira, validade)), (primeira, False)
    yield "datas: a IA repetiu a do nascimento", datas("primeira_habilitacao", {"primeira_habilitacao": nasc}, escritas=(nasc, emissao, validade)), (nasc, False)
    yield "datas: sobrou no documento uma que a IA não usou", datas("primeira_habilitacao", {"primeira_habilitacao": "15/09/2014"},
                                                                  escritas=(nasc, primeira, "15/09/2014", emissao, validade)), ("15/09/2014", False)
    yield "datas: permissão (1ª habilitação = expedição, vale 1 ano)", datas("data_emissao", {"primeira_habilitacao": emissao, "validade": "11/06/2024"},
                                                                            escritas=(nasc, emissao, emissao, "11/06/2024")), (emissao, True)
    yield "datas: a IA errou um número, o card e o OCR estão iguais", datas("data_emissao", {"data_emissao": "12/08/2023"}, {"data_emissao": emissao}), (emissao, True)
    yield "datas: a repetida também está no card: não confirma", datas("data_emissao", {"data_emissao": primeira}, {**DATAS, "data_emissao": primeira},
                                                                     escritas=(nasc, primeira, validade)), (primeira, False)
    yield "datas: carimbo do dia da impressão não atrapalha", datas("data_emissao", escritas=(*DATAS.values(), "28/12/2026")), (emissao, True)
    yield "datas: só a IA leu", datas("validade", escritas=()), (validade, False)

    # a IA às vezes escreve com letras do alfabeto russo, iguais na tela
    russo = "OTAVIO BRANDAO TESTE".replace("O", "\u041e").replace("A", "\u0410")
    x = arbitro.decidir_nome("", [ia(russo)], texto)
    yield "nome com letras russas: vale o impresso", (st(x), arbitro.texto("nome", x)), ("sugerido", "OTAVIO BRANDAO TESTE")
    yield "nome com letras russas, e o OCR não leu: não sugere", arbitro.decidir_nome("", [ia(russo)], [])["v"], ""
    yield "sem acento não engole a letra russa", regras.sem_acento(russo), "OTAVIO BRANDAO TESTE"

    # o OCR gruda as palavras: o endereço inteiro numa linha é prova; pedaço dele, não
    yield "endereço grudado pelo OCR confirma", validar_docs.no_ocr("RUA DAS PALMEIRAS", ["RUADASPALMEIRAS,115"]), True
    yield "endereço com uma letra diferente não confirma", validar_docs.no_ocr("RUA DOS PALMARES", ["RUADASPALMEIRAS,115"]), False
    yield "RUA 10 não é RUA 100", validar_docs.no_ocr("RUA B 10", ["RUAB100,QD5"]), False
    yield "órgão curto não é pedaço de outra palavra", [validar_docs.no_ocr("PC GO", [t]) for t in ("1234567PC-GO 10/10/2020", "SPCGOIANIA")], [True, False]
    yield "RUA 5 não é confirmada só pela palavra RUA", [validar_docs.no_ocr("RUA 5", [t]) for t in ("RUA 6, QD 10", "RUA 5, QD 10")], [False, True]
    yield "RG com um dígito diferente não confirma", [validar_docs.no_ocr("1.234.567", [t]) for t in ("RG 1234568 SSP", "RG 1234567 SSP")], [False, True]

    # número da casa: "6 Nr. C-2 Casa-2" virava 622, e "S/N, CASA - 01" virava 1
    for escrito, certo in (("6 Nr. C-2 Casa-2", "6"), ("656 AP 1", "656"), ("23A", "23"), ("Nº 00115", "115"), ("1.250", "1250"), ("80,0", "80"),
                           ("S/N, CASA - 01", ""), ("QD 10 LT 22", ""), ("C22", ""), ("", "")):
        yield f'número da casa: "{escrito}"', formatar.numero_da_casa(escrito), certo
    yield "casa sem número", [formatar.sem_numero(t) for t in ("S/N", "S/Nº", "s/n, casa 01", "SN", "00", "...", "", None, "115", "SANTA 5")], [True] * 6 + [False] * 4
    na_rua = lambda n, *linhas: validar_docs.numero_no_ocr(n, "Rua das Palmeiras", linhas)
    yield "número da casa na linha da rua: prova", na_rua("115", "RUADASPALMEIRAS,00115QD3"), True
    yield "número da casa, com o nome da rua repetido no condomínio", na_rua("6", "RUA DAS PALMEIRAS.6NR.C-2 RES.PALMEIRAS"), True
    yield "número solto (12 de uma data) não prova nada", na_rua("12", "RUA DAS PALMEIRAS, 112", "VENCIMENTO 12/10/2026"), False

    # empresa: a CNH é do responsável, e as analistas usam os dados dela, menos o nome e o CPF
    cnpj = "11222333000181"
    L = {k: [] for k in (*arbitro.CAMPOS, "_nome", "_carro")} | {"nome": [ia("OTAVIO BRANDAO TESTE")], "cnh": [ia(cnh)], "_nome": texto}
    x = arbitro.julgar({"nome": "EMPRESA DE TESTE LTDA", "cpf": cnpj, "cnh": "", "placa": "", "chassi": "", "renavam": ""}, L)
    yield "CNPJ no card: sugere a CNH do responsável, nunca o nome dele", (x["nome"]["v"], x["cnh"]["v"], x["cpf"]["st"]), ("", cnh, "conferir")


# ---------------- erros de digitação plantados ----------------

def numero(chave, comeco):
    """Número inventado que fecha o dígito verificador."""
    conta = {"cpf": cpf_valido, "cnh": incertezas.cnh_valida, "renavam": incertezas.renavam_valido}[chave]
    finais = [str(i) for i in range(10)] if len(comeco) == 10 else [f"{i:02d}" for i in range(100)]
    return next((comeco + f for f in finais if conta(comeco + f)), "")


def trocar(v, i, por=None):
    novo = por or ("5" if v[i] != "5" else "6")
    return v[:i] + novo + v[i + 1:]


def digitar_errado(v, sorte):
    """Um erro de quem digita: troca um caractere, engole um, repete um ou inverte dois vizinhos."""
    while True:
        i = sorte.randrange(len(v) - 1)
        troca = sorte.choice(string.digits if v[i].isdigit() else string.ascii_uppercase)
        errado = sorte.choice([v[:i] + troca + v[i + 1:], v[:i] + v[i + 1:], v[:i] + v[i] + v[i:], v[:i] + v[i + 1] + v[i] + v[i + 2:]])
        if " ".join(errado.split()) != v:
            return errado


def plantados(quantos=40):
    """Cards inventados com um erro de digitação em cada campo. O documento está certo: nenhum erro pode sair como "certo",
    e com prova o robô tem de mostrar o valor certo."""
    sorte = random.Random(20261228)
    letras = "ABCDEFGHJKLMNPRSTUVWXYZ"
    nomes = ("OTAVIO", "ZULMIRA", "BRENO", "JACIRA", "NIVALDO", "TARSILA"), ("BRANDAO", "QUEIROGA", "SARMENTO", "VILHENA"), ("TESTE", "PADILHA", "NORONHA")
    passou, sem_certo, total = [], [], 0
    for _ in range(quantos):
        certos = {"nome": " ".join(map(sorte.choice, nomes)),
                  "placa": "".join(sorte.choices(letras, k=3)) + f"{sorte.randrange(10)}{sorte.choice('ABCDEFGHIJ')}{sorte.randrange(100):02d}",
                  "chassi": "9BW" + "".join(sorte.choices(letras, k=2)) + f"{sorte.randrange(10, 99)}U9J4{sorte.randrange(10**6):06d}",
                  **{k: numero(k, "".join(sorte.choices(string.digits, k=n))) for k, n in (("cpf", 9), ("cnh", 9), ("renavam", 10))}}
        for chave, certo in certos.items():
            if not certo:  # começo sorteado que nenhum dígito fecha
                continue
            for provado in (True, False):
                errado = digitar_errado(certo, sorte)
                if arbitro.do_card(chave, errado) == certo or chave == "placa" and arbitro.mercosul(errado) == arbitro.mercosul(certo):
                    continue
                total += 1
                if chave == "nome":
                    x = arbitro.decidir_nome(errado, [ia(certo)], impresso(certo) if provado else [])
                else:
                    x = arbitro.decidir(chave, errado, [ia(certo)] + ([ocr(certo)] if provado else []), 2018, marca="VW - VolksWagen")
                (passou.append((chave, certo, errado)) if x["st"] == "ok" else sem_certo.append((chave, certo, errado, x["v"])) if provado and x["v"] != certo else None)
    return total, passou, sem_certo


def rodar():
    """[(caso, passou?, detalhe)], sem imprimir nada. Os evals usam isto."""
    saida = [(nome, obtido == esperado, "" if obtido == esperado else f"saiu {obtido!r}, o certo é {esperado!r}") for nome, obtido, esperado in casos()]
    total, passou, sem_certo = plantados()
    saida.append((f"{total} erros de digitação plantados: nenhum sai como certo", not passou, f"passaram {len(passou)}: {passou[:3]}" if passou else ""))
    saida.append(("erros plantados com prova: mostra sempre o valor certo", not sem_certo, f"falharam {len(sem_certo)}: {sem_certo[:3]}" if sem_certo else ""))
    return saida


def main():
    feitos = rodar()
    for nome, certo, detalhe in feitos:
        print(f"{'✅' if certo else '❌'} {nome}" + (f"\n      {detalhe}" if detalhe else ""))
    certos = sum(c for _, c, _ in feitos)
    print(f"\n{certos}/{len(feitos)} certos")
    sys.exit(0 if certos == len(feitos) else 1)


if __name__ == "__main__":
    main()
