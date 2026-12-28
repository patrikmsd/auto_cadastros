"""Testes dos evals: cada tipo de resultado com um card inventado, os horários e uma rodada inteira com um CRM de mentira.

Uso:  python -m robo.testar_evals
"""
import json
import sys
import tempfile
import threading
import time
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path

from . import arbitro, assistente, config, evals, lote, revisao, sessao
from .testar_arbitro import numero, trocar

resultados = []


def caso(descricao, obtido, esperado):
    certo = obtido == esperado
    resultados.append(certo)
    print(f"{'✅' if certo else '❌'} {descricao}" + ("" if certo else f"\n      saiu {obtido!r}, o certo é {esperado!r}"))


def campo(nome, atual, encontrado, status, **mais):
    return {"nome": nome, "rotulo": nome, "aba": "Contato" if nome.startswith("clnt") else "Cotações", "atual": atual, "encontrado": encontrado,
            "status": status, "fonte": "CNH", "nota": "", "prova": True, "pode_preencher": status == "sugerido", **mais}


CPF, OUTRO_CPF, CNH = numero("cpf", "123456789"), numero("cpf", "987654321"), numero("cnh", "045678912")
# (campo do resultado, o que ficou salvo no CRM, classe esperada)
TIPOS = [
    (campo("clntRegistration", "", CPF, "sugerido"), CPF, evals.CERTO),
    (campo("vhclKmtr", "", "84443", "conferir", prova=False), "84443", evals.SEM_PROVA),
    (campo("vhclChassi", "", "9BWAB45U9J4000123", "sugerido", prova=None), "9BWAB45U9J4000999", evals.INVENTOU),
    (campo("clntFullName", "OTAVIO BRANDAO TESTE", "OTAVIO BRANDAO TESTA", "diverge", prova=None), "OTAVIO BRANDAO TESTE", evals.A_TOA),
    (campo("vhclRenavam", "01234567890", "01234567890", "ok"), "01234567899", evals.PASSOU),
    (campo("clntCNH", "", "não encontrado", "conferir"), CNH, evals.NAO_ACHOU),
    (campo("clntExpdtDate", "", "18/05/2021", "sugerido"), "15/05/2021", evals.DIFERE),
]
NEUTROS = [
    ("ela deixou o campo vazio", campo("vhclEngnNmbr", "", "ABC123", "sugerido"), ""),
    ("só pediu para olhar, e o card estava certo", campo("clntExpdt", "SSP GO", "PC GO", "conferir", prova=False), "SSP GO"),
    ("não usou a troca para Flex", campo("vhclFuel", "Alcool/Gasolina", "Flex", "sugerido", substitui=True), "Alcool/Gasolina"),
    ("a FIPE muda sozinha todo mês", campo("vhclFipeVl", "R$ 50.000,00", "R$ 50.000,00", "ok"), "R$ 51.000,00"),
    ("trocar o telefone não é erro do robô", campo("clntPhoneMobile1", "(61) 98888-1234", "(61) 98888-1234", "ok"), "(61) 97777-4321"),
    ("placa física antiga: o aviso não é sobre o valor", campo("vhclPlates", "ABC1C34", "ABC1C34", "diverge"), "ABC1C34"),
    ("ela manteve uma CNH impossível", campo("clntCNH", trocar(CNH, 3), CNH, "diverge"), trocar(CNH, 3)),
    ("o campo não foi lido no CRM", campo("vhclClr", "", "Branca", "sugerido"), None),
    ("Km = 1 é valor de enfeite das analistas", campo("vhclKmtr", "", "84443", "sugerido"), "1"),
    ("a lista ficou em \"Selecione a cor\"", campo("vhclClr", "", "Branca", "sugerido"), "Selecione a cor"),
    ("endereço pode ser diferente do comprovante", campo("clntAddress", "RUA ALPHA", "RUA BETA", "conferir"), "RUA ALPHA"),
    ("ela manteve o card, e o robô não tinha prova", campo("clntExpdtDate", "15/05/2021", "18/05/2021", "conferir", prova=False), "15/05/2021"),
]
# como o robô tem de julgar casos que os cards reais mostraram: (o que é, campo do resultado, valor salvo, classe esperada)
REAIS = [
    ("com prova, e ela pôs outro valor", campo("clntCNH", trocar(CNH, 3), CNH, "diverge"), numero("cnh", "111222333"), evals.DIFERE),
    ("sem prova, e ela pôs outro valor", campo("clntCNH", trocar(CNH, 3), CNH, "diverge", prova=None), numero("cnh", "111222333"), evals.INVENTOU),
    ("ela manteve a data do card, e o documento diz outra", campo("clntExpdtDate", "15/05/2021", "18/05/2021", "conferir"), "15/05/2021", evals.DIFERE),
    ("ela manteve o nome do card, e o documento diz outro", campo("clntFullName", "OTAVIO BRANDAO TEST", "OTAVIO BRANDAO TESTE", "diverge"),
     "OTAVIO BRANDAO TEST", evals.DIFERE),
    ("RG do documento estava certo, e ela trocou pelo CPF que o robô mostrava", campo("clntRG", "1234567", CPF, "ok"), CPF, evals.CERTO),
    ("2º celular: os zeros do robô não são leitura", campo("clntPhoneMobile2", "", "00000000000", "sugerido", prova=None), "(61) 97777-4321", evals.NAO_ACHOU),
]


def rodada_de_mentira():
    """Uma rodada inteira: banco e pasta temporários, CRM trocado por um dicionário, uma analista chegando no meio."""
    pasta = Path(tempfile.mkdtemp())
    assistente.BANCO, assistente.INDICE = pasta / "teste.db", pasta / "indice.json"
    salvo = {x["nome"]: valor for x, valor, _ in TIPOS}
    assistente.TRABALHOS.clear()
    for i in range(1, 6):
        d = pasta / f"card{i}"
        d.mkdir()
        (d / "resultado.json").write_text(json.dumps({"regras": arbitro.VERSAO, "campos": [x for x, _, _ in TIPOS]}), encoding="utf-8")
        assistente.TRABALHOS[f"COD{i}"] = {"estado": "pronto", "codigo": f"COD{i}", "placa": f"TST{i}A00", "pasta": str(d), "fim": time.time() - i * 60}
    assistente.TRABALHOS["VELHO"] = {**assistente.TRABALHOS["COD5"], "codigo": "VELHO", "fim": time.time() - 40 * 86400}
    aberturas, fechados = [], []

    class Navegador:
        def close(self):
            fechados.append(1)

    def ler(page, codigo, campos):
        if codigo == "COD3":
            raise RuntimeError("o card COD3 não apareceu na busca do funil")
        if codigo == "COD2" and len(aberturas) == 1:  # uma analista pede um card e não há vaga: os evals têm de sair da frente
            with assistente._vez:
                assistente.RODANDO.update({"A": "ANA", "B": "BIA", "C": "CIDA"})
                assistente.FILA.pedidos.append(("D", "DORA"))

            def analistas_terminam():
                with assistente._vez:
                    assistente.FILA.pedidos.clear()
                    assistente.RODANDO.clear()
                    assistente._vez.notify_all()

            threading.Timer(.5, analistas_terminam).start()
        return salvo

    import playwright.sync_api as pw

    antigos = pw.sync_playwright, sessao.abrir, sessao.proteger, lote.listar, evals._ler_card, config.SIMULTANEOS
    pw.sync_playwright, sessao.proteger, evals._ler_card, config.SIMULTANEOS = nullcontext, lambda ctx: None, ler, 4
    sessao.abrir = lambda *a, **k: aberturas.append(1) or (Navegador(), None, None)
    lote.listar = lambda *a: ([{"code": "COD4"}], 1, "")  # o COD4 ainda está no filtro das analistas
    try:
        revisao.preparar()
        evals.preparar()
        n = evals.rodada("teste", dizer=lambda t: None)
        x = evals.painel(n)
        caso("rodada: conferiu os 3 que dava (1 está no filtro, 1 não abriu, 1 é antigo)", x["ultima"]["cards"], 3)
        caso("rodada: conta cada tipo de resultado", x["ultima"]["contas"], {classe: 3 for _, _, classe in TIPOS})
        caso("rodada: acerto = certo ÷ (certo + erros)", x["ultima"]["acerto"], 25.0)
        caso("rodada: o card que não abriu aparece", len(x["ultima"]["nao_abriram"]), 1)
        caso("rodada: saiu da frente da analista e voltou depois", (len(aberturas), len(fechados), assistente.RODANDO), (2, 2, {}))
        caso("rodada: avisa o que inventou no Preencher tudo", sum("inventou" in t for t in x["alertas"]), 3)
        caso("rodada: casos fixos", x["ultima"]["fixos_certos"], x["ultima"]["fixos_total"])
        classes = [e["classe"] for e in x["erros"]]
        caso("rodada: a tela recebe os que diferem do documento", classes.count(evals.DIFERE), 3)
        caso("rodada: \"não achou\" vem no fim da lista", classes.index(evals.NAO_ACHOU), len(classes) - 3)
        caso("rodada: guarda o que estava salvo, para julgar de novo sem abrir o CRM",
             json.loads((pasta / "card1" / "salvo_no_crm.json").read_text(encoding="utf-8")), salvo)
        caso("rodada seguinte: não confere os mesmos de novo", evals.painel(evals.rodada("teste", dizer=lambda t: None))["ultima"]["cards"], 0)
        with revisao._a()._banco() as db:
            db.execute("INSERT INTO revisoes (codigo, pasta, campo, acao, valor_certo) VALUES (?,?,?,?,?)",
                       ("COD1", assistente.TRABALHOS["COD1"]["pasta"], "vhclChassi", "certo", ""))
        x = evals.painel(evals.rodada("teste", so=("COD1",), dizer=lambda t: None))
        caso("a marca da mesa de revisão vale mais que o CRM", x["ultima"]["contas"].get(evals.INVENTOU, 0), 0)
    finally:
        pw.sync_playwright, sessao.abrir, sessao.proteger, lote.listar, evals._ler_card, config.SIMULTANEOS = antigos


def main():
    for x, salvo, classe in TIPOS:
        caso(f"{classe}: {x['nome']}", (evals.classificar(x, salvo) or [None])[0], classe)
    for nome, x, salvo in NEUTROS:
        caso(f"não conta: {nome}", evals.classificar(x, salvo), None)
    for nome, x, salvo, classe in REAIS:
        caso(nome, (evals.classificar(x, salvo) or [None])[0], classe)
    caso("nome certo que ela trocou por outro: deixou passar", evals.classificar(
        campo("clntFullName", "Otávio Brandão", "OTAVIO BRANDAO", "sugerido", substitui=True), "BRENO SARMENTO")[0], evals.PASSOU)
    caso("José × JOSE é o mesmo nome", evals.bate("clntFullName", "José Conceição", "JOSE CONCEICAO"), True)
    caso("endereço abreviado é o mesmo", evals.bate("clntAddress", "R DO CAMPO II", "Rua do Campo II, casa 3"), True)
    caso("endereço diferente", evals.bate("clntAddress", "RUA ALPHA", "Rua Beta"), False)
    caso("órgão com e sem o estado", evals.bate("clntExpdt", "SSP", "SSP GO"), True)
    caso("CPF com e sem pontos", evals.bate("clntRegistration", CPF, f"{CPF[:3]}.{CPF[3:6]}.{CPF[6:9]}-{CPF[9:]}"), True)
    caso("CPF diferente", evals.bate("clntRegistration", CPF, OUTRO_CPF), False)

    caso("horários: texto do .env", evals.horarios("19:00, 12:30"), ["12:30", "19:00"])
    caso("horários: lista do config.yaml sem aspas (12:30 vira 750)", evals.horarios([750, 1140]), ["12:30", "19:00"])
    caso("horários: \"não\" desliga", evals.horarios("não"), [])
    dia = datetime(2026, 12, 28)
    caso("próxima: às 14h é às 19h", evals.proxima(["12:30", "19:00"], dia.replace(hour=14)), dia.replace(hour=19))
    caso("próxima: às 20h é amanhã 12:30", evals.proxima(["12:30", "19:00"], dia.replace(hour=20)), dia + timedelta(days=1, hours=12, minutes=30))
    caso("servidor ligou às 13h sem ter rodado a das 12:30: roda", evals.perdida(["12:30"], dia - timedelta(days=1), dia.replace(hour=13)), dia.replace(hour=12, minute=30))
    caso("já rodou a das 12:30: não repete", evals.perdida(["12:30"], dia.replace(hour=12, minute=30, second=5), dia.replace(hour=13)), None)
    caso("servidor ligou 5 horas depois: espera a próxima", evals.perdida(["12:30"], None, dia.replace(hour=17, minute=31)), None)
    rodada_de_mentira()

    print(f"\n{sum(resultados)}/{len(resultados)} certos")
    sys.exit(0 if all(resultados) else 1)


if __name__ == "__main__":
    main()
