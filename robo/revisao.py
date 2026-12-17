"""Mesa de revisão (/revisao): a analista confere o card fora do CRM, campo por campo.

Para cada campo do resultado: antes (o que está no card) → de onde veio (recorte do documento com o contorno) →
depois (o que o robô achou). A analista marca ✓ certo, ✎ corrigido (com o valor certo) ou ⚠ pendência (com o motivo).
Cada marca vai para a tabela `revisoes` do assistente.db, com quem e quando; a marca que vale é a mais recente daquele
campo naquela análise (pasta). Daí sai a acurácia do robô por campo, por documento e por empresa.

Gravar no CRM os campos aprovados (fase 2) fica em robo/gravar_crm.py, com o login da própria analista.
"""
import json
from datetime import datetime

ACOES = {"certo", "corrigido", "pendencia", "desfeito"}
CARD = "_card"  # pendência do card inteiro (ex.: "não mandou o CRLV"), não de um campo


_MODULO = None


def ligar(modulo):
    """O servidor roda como `python -m robo.assistente` (módulo __main__): um `import robo.assistente` aqui criaria uma
    segunda cópia, com a fila e o índice vazios. O servidor se entrega aqui ao subir."""
    global _MODULO
    _MODULO = modulo


def _a():
    if _MODULO is None:
        from . import assistente  # fora do servidor (testes, linha de comando)

        return assistente
    return _MODULO


def preparar():
    with _a()._banco() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS revisoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, data_hora TEXT, codigo TEXT, placa TEXT, pasta TEXT,
            campo TEXT, rotulo TEXT, aba TEXT, foto TEXT, documento TEXT, status_robo TEXT,
            valor_card TEXT, valor_robo TEXT, acao TEXT, valor_certo TEXT, motivo TEXT, analista TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS revisoes_card ON revisoes (codigo, pasta)")


def _marcas(db, codigo=None, pasta=None):
    """A marca que vale (a mais recente) de cada campo. Sem codigo: de todos os cards, só da análise atual de cada um."""
    sql = ("SELECT r.* FROM revisoes r JOIN (SELECT MAX(id) id FROM revisoes {onde} GROUP BY codigo, pasta, campo) u "
           "ON r.id = u.id")
    if codigo:
        cur = db.execute(sql.format(onde="WHERE codigo = ? AND pasta = ?"), (codigo, pasta))
    else:
        cur = db.execute(sql.format(onde=""))
    nomes = [d[0] for d in cur.description]
    return [dict(zip(nomes, linha)) for linha in cur.fetchall() if dict(zip(nomes, linha))["acao"] != "desfeito"]


def _atuais():
    """codigo → pasta da análise atual (a que está no índice). Marca de análise antiga não conta mais."""
    a = _a()
    with a._trava:
        return {(v.get("codigo") or k): v.get("pasta") for k, v in a.TRABALHOS.items() if v.get("estado") == "pronto"}


def _documento(res, foto):
    """Qual documento a foto virou ("CNH do associado"), pela galeria do resultado."""
    for f in res.get("fotos") or []:
        if f.get("rotulo") == foto:
            return f.get("usada_como") or f.get("lida_como") or ""
    return ""


def cards():
    """Cards prontos, o mais recente primeiro, com quantos campos já foram revisados e quantas pendências há."""
    a = _a()
    with a._banco() as db:
        marcas = _marcas(db)
    atuais = _atuais()
    por_card = {}
    for m in marcas:
        if atuais.get(m["codigo"]) == m["pasta"]:
            por_card.setdefault(m["codigo"], []).append(m)
    lista = []
    for t in a.analises_admin():
        if t.get("estado") != "pronto":
            continue
        codigo = t.get("codigo") or t["pedido"]
        ms = por_card.get(codigo, [])
        with a._trava:
            total = (a.TRABALHOS.get(t["pedido"]) or {}).get("campos") or 0
        feitos = sum(m["campo"] != CARD for m in ms)
        lista.append({**t, "codigo": codigo, "campos": total, "revisados": feitos,
                      "corrigidos": sum(m["acao"] == "corrigido" for m in ms),
                      "pendencias": sum(m["acao"] == "pendencia" for m in ms),
                      "revisado_por": sorted({m["analista"] for m in ms}),
                      "completo": bool(total) and feitos >= total})
    return lista


def card(codigo):
    a = _a()
    res = a.resultado(codigo)
    if not res:
        return None
    t = a._trabalho(codigo) or {}
    with a._banco() as db:
        marcas = _marcas(db, res["codigo"], t.get("pasta"))
    res.pop("_imagens", None)
    return {**res, "empresa": a.config.EMPRESA_VISUAL, "marcas": {m["campo"]: m for m in marcas}}


def marcar(dados, quem):
    """Grava a marca de um campo. acao: certo | corrigido (valor_certo obrigatório) | pendencia (motivo obrigatório) |
    desfeito (tira a marca). campo "_card" = pendência do card inteiro."""
    a = _a()
    corta = lambda v, n: str(v or "").strip()[:n]
    codigo, campo, acao = corta(dados.get("codigo"), 30), corta(dados.get("campo"), 60), corta(dados.get("acao"), 20)
    if acao not in ACOES:
        raise ValueError("ação inválida")
    res = a.resultado(codigo)
    t = a._trabalho(codigo)
    if not res or not t:
        raise ValueError("card não analisado")
    c = next((x for x in res["campos"] if x["nome"] == campo), None)
    if not c and campo != CARD:
        raise ValueError("campo não existe neste resultado")
    c = c or {"rotulo": "Card inteiro"}
    valor_certo, motivo = corta(dados.get("valor_certo"), 300), corta(dados.get("motivo"), 1000)
    if acao == "corrigido" and not valor_certo:
        raise ValueError("escreva o valor certo")
    if acao == "pendencia" and not motivo:
        raise ValueError("escreva o motivo da pendência")
    linha = {"data_hora": f"{datetime.now():%d/%m/%Y %H:%M:%S}", "codigo": res["codigo"], "placa": res.get("placa"),
             "pasta": t.get("pasta"), "campo": campo, "rotulo": c.get("rotulo"), "aba": c.get("aba"), "foto": c.get("foto"),
             "documento": _documento(res, c.get("foto")), "status_robo": c.get("status"), "valor_card": corta(c.get("atual"), 300),
             "valor_robo": corta(c.get("encontrado"), 300), "acao": acao, "valor_certo": valor_certo, "motivo": motivo,
             "analista": corta(quem, 60)}
    with a._banco() as db:
        db.execute(f"INSERT INTO revisoes ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})", tuple(linha.values()))
        marcas = _marcas(db, res["codigo"], t.get("pasta"))
    print(f"{datetime.now():%H:%M:%S} · {quem} revisou {res.get('placa') or codigo} · {c.get('rotulo')}: {acao}")
    return {m["campo"]: m for m in marcas}


def acuracia():
    """Acerto do robô = certos ÷ (certos + corrigidos), só nas análises atuais. Pendência não entra na conta (não diz
    se o robô leu certo: diz que falta algo no card ou no documento)."""
    a = _a()
    atuais = _atuais()
    with a._banco() as db:
        marcas = [m for m in _marcas(db) if atuais.get(m["codigo"]) == m["pasta"] and m["campo"] != CARD]

    def grupo(chave):
        g = {}
        for m in marcas:
            k = chave(m) or "(sem)"
            d = g.setdefault(k, {"certos": 0, "corrigidos": 0, "pendencias": 0, "erros": []})
            d[{"certo": "certos", "corrigido": "corrigidos", "pendencia": "pendencias"}[m["acao"]]] += 1
            if m["acao"] == "corrigido" and len(d["erros"]) < 8:
                d["erros"].append({"placa": m["placa"], "codigo": m["codigo"], "robo": m["valor_robo"], "certo": m["valor_certo"],
                                   "analista": m["analista"]})
        for d in g.values():
            n = d["certos"] + d["corrigidos"]
            d["acerto"] = round(100 * d["certos"] / n, 1) if n else None
        return sorted(({"nome": k, **v} for k, v in g.items()), key=lambda x: (x["acerto"] is None, x["acerto"] or 0))

    geral = grupo(lambda m: "geral")
    return {"empresa": a.config.EMPRESA_VISUAL, "geral": geral[0] if geral else None,
            "cards": len({m["codigo"] for m in marcas}),
            "por_campo": grupo(lambda m: m["rotulo"]), "por_documento": grupo(lambda m: m["documento"]),
            "por_situacao_do_robo": grupo(lambda m: m["status_robo"]), "por_analista": grupo(lambda m: m["analista"])}


def pendencias():
    """Pendências em aberto (marca mais recente = pendência), da análise atual de cada card."""
    a = _a()
    atuais = _atuais()
    with a._banco() as db:
        marcas = [m for m in _marcas(db) if m["acao"] == "pendencia" and atuais.get(m["codigo"]) == m["pasta"]]
    return sorted(marcas, key=lambda m: -m["id"])


def exportar_csv():
    """Todas as marcas (inclusive as antigas), para abrir no Excel."""
    import csv
    import io

    with _a()._banco() as db:
        cur = db.execute("SELECT * FROM revisoes ORDER BY id")
        nomes = [d[0] for d in cur.description]
        linhas = cur.fetchall()
    f = io.StringIO()
    w = csv.writer(f, delimiter=";")
    w.writerow(nomes)
    w.writerows(linhas)
    return ("﻿" + f.getvalue()).encode("utf-8")


if __name__ == "__main__":  # conferência rápida: python -m robo.revisao
    preparar()
    print(json.dumps(acuracia(), ensure_ascii=False, indent=1)[:2000])
