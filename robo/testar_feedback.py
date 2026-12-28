"""Regressão do feedback da Barbara (docs/diagnostico-feedback-barbara.md): um teste por caso, sem IA e sem CRM.

Funções puras (comparações e regras) + o resultado gravado do ROP8F19 refeito pelo montar (usa só o que já está na pasta).

Uso:  python -m robo.testar_feedback
"""
import json
import sys
from datetime import date

from . import arbitro, assistente, config, incertezas, regras
from .analisar_fotos import km_numero

OK, FALHA = "✅", "❌"
resultados = []


def caso(n, descricao, obtido, esperado):
    certo = obtido == esperado
    resultados.append(certo)
    print(f"{OK if certo else FALHA} #{n:<6} {descricao}" + ("" if certo else f"\n          obtido {obtido!r} · esperado {esperado!r}"))


def main():
    a = assistente
    print("— Marca (G1)")
    caso("3", "JHZ6H62 · MMC × Mitsubishi", a.mesma_marca("Mitsubishi", "MMC"), True)
    caso("8", "FLK6D15 · CITROEN × Citroën", a.mesma_marca("Citroën", "CITROEN"), True)
    caso("3b", "VW - VolksWagen × VW/GOL", a.mesma_marca("VW - VolksWagen", "VW"), True)
    caso("3c", "Fiat × Mitsubishi continua diferente", a.mesma_marca("Fiat", "MMC"), False)

    print("— Telefone e e-mail (G4)")
    caso("12", "JKB1389 · (61) 99123-4567 é telefone de verdade", a.fone_de_enfeite("(61) 99123-4567"), False)
    for f in ("900000000", "(00) 00000-0000", "(61) 90000-0000", "00000000000", "(62) 99999-9999"):
        caso("12b", f"{f} é enfeite", a.fone_de_enfeite(f), True)
    caso("7", "FHQ6J70 · e-mail com espaço", a.problema_email("joao @gmail.com")[0], "o e-mail tem espaço")
    caso("11", "JKB1389 · e-mail com acento", a.problema_email("joão@gmail.com")[0], "o e-mail tem acento ou cedilha")
    caso("11b", "JKB1389 · sem @", a.problema_email("joaogmail.com")[0], "falta o @")
    caso("11c", "JKB1389 · final errado gmail.con", a.problema_email("joao@gmail.con")[1], "joao@gmail.com")
    caso("19", "TNU2G01 · e-mail certo", a.problema_email("joao.silva@hotmail.com")[0], "")
    caso("19b", "domínio de empresa → conferir", a.problema_email("joao@ancore.com.br")[0], "conferir")

    print("— Vencimento (G3)")
    v = regras.vencimento_liberado("ANCORE PROTEÇÃO VEICULAR", date(2026, 11, 19))
    caso("10/18", "FNO7D88/FGS6A56 · 19/11/2026 → dia 25 (25/12)", (v or ("",))[0:2], ("25", "25/12"))
    caso("10b", "planilha vencida avisa", "Atualize a planilha" in (v[3] if v and len(v) > 3 else ""), True)
    caso("10c", "25/10/2026 continua 10 (linha da planilha)", regras.vencimento_liberado("ANCORE", date(2026, 10, 25))[0:2], ("10", "10/12"))

    print("— Placa, chassi, renavam (G5)")
    caso("21", "ROW7I93 × OCR RQW7193 = só caracteres parecidos", incertezas.iguais_parecidos("RQW7193", "ROW7I93"), True)
    caso("9", "renavam 062074440 = 00062074440", arbitro.do_card("renavam", "062074440"), arbitro.do_card("renavam", "00062074440"))
    caso("9b", "renavam 41900 não fecha o dígito", incertezas.renavam_valido("41900"), False)
    caso("17", "placa antiga ROW7893 = Mercosul ROW7I93", a.placa_mercosul("ROW7893"), "ROW7I93")

    print("— Nome (G7)")
    texto = [(t, .99) for t in ("REPUBLICA FEDERATIVA DO BRASIL", "CARTEIRA NACIONAL DE HABILITACAO", "NOME", "JOSE JOAO ALBUQUERQUE CHAVES JUNIOR")]
    impresso, ia = "JOSE JOAO ALBUQUERQUE CHAVES JUNIOR", [{"v": "JOSE JOAO DE ALBUQUERQUE CHAVES JUNIOR", "de": "ia", "conf": 0, "doc": "CNH"}]
    caso("22", "RQC6C25 · 'DE' inventado pela IA não acusa o card", arbitro.decidir_nome(impresso, ia, texto)["st"], "ok")
    caso("22b", "RQC6C25 · vale o nome impresso", arbitro.decidir_nome("", ia, texto)["v"], impresso)
    caso("22c", "nome igual ao impresso confirma", arbitro.decidir_nome("", [{**ia[0], "v": impresso}], texto)["st"], "sugerido")

    print("— Km (logs 'A IA preencheu')")
    caso("km1", "Aproximadamente 279.703 km", km_numero("Aproximadamente 279.703 km"), 279703)
    caso("km2", "0 km/h; há também uma leitura...", km_numero("0 km/h; há também uma leitura pequena de 16, mas não é possível"), None)
    caso("km3", "256 km exibidos; não é possível...", km_numero("256 km exibidos; não é possível confirmar"), None)

    print("— ROP8F19 gravado (#25 chassi, #20)")
    pasta = config.PASTA_SAIDA / "assistente" / "20261118-152741-JE8xVn8QEz"
    if (pasta / "ROP8F19" / "conferencia.json").exists():
        r = json.loads((pasta / "ROP8F19" / "conferencia.json").read_text(encoding="utf-8"))
        res = a.montar(pasta / "ROP8F19", r, "JE8xVn8QEz")
        campos = {c["nome"]: c for c in res["campos"]}
        for nome in ("vhclPlates", "vhclChassi", "vhclRenavam"):
            caso("25", f"ROP8F19 · campo {nome} aparece", nome in campos, True)
        caso("25b", "ROP8F19 · placa confere", campos.get("vhclPlates", {}).get("status"), "ok")
        caso("12c", "ROP8F19 · telefone ok (informado pelo consultor)", campos.get("clntPhoneMobile1", {}).get("status"), "ok")
        caso("19c", "ROP8F19 · e-mail conferido", "clntEmail" in campos, True)
        caso("km4", "ROP8F19 · km sugerido só número", campos.get("vhclKmtr", {}).get("encontrado"), "106683")
        for n in ("vhclPlates", "vhclChassi", "vhclRenavam", "clntPhoneMobile1", "clntEmail", "vhclKmtr", "vhclExprtnDay"):
            c = campos.get(n, {})
            print(f"          {n}: {c.get('status')} · {str(c.get('encontrado'))[:40]} · {c.get('fonte', '')[:70]} · {c.get('nota', '')[:90]}")
    else:
        print("   (pasta do ROP8F19 não está neste PC: pulado)")

    print(f"\n{sum(resultados)}/{len(resultados)} certos")
    sys.exit(0 if all(resultados) else 1)


if __name__ == "__main__":
    main()
