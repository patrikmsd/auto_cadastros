"""Teste da limpeza de fotos e documentos antigos, numa pasta temporária (nada do projeto é tocado).

Uso: python -m robo.testar_limpeza
"""
import os
import sys
import tempfile
import time
from pathlib import Path

from . import config, limpeza

DIA = 86400


def main():
    falhas = []

    def confere(nome, ok):
        print(f"  [{'ok' if ok else 'FALHOU'}] {nome}")
        if not ok:
            falhas.append(nome)

    raiz_real, amostras_real = config.RAIZ, config.PASTA_AMOSTRAS
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        config.RAIZ, config.PASTA_AMOSTRAS = raiz, raiz / "testes" / "amostras"
        agora = time.time()

        def arquivo(rel, dias, conteudo=b"x" * 100):
            f = raiz / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(conteudo)
            os.utime(f, (agora - dias * DIA, agora - dias * DIA))
            return f

        velho_foto = arquivo("testes/amostras/ABC1D23/02_documento_cnh.jpg", 100)
        velho_pdf = arquivo("testes/amostras/ABC1D23/40_anexo.pdf", 100)
        novo_foto = arquivo("testes/amostras/ABC1D23/03_documento_do_veiculo.jpg", 5)
        velho_json = arquivo("testes/amostras/ABC1D23/fotos.json", 100)
        gabarito_foto = arquivo("testes/amostras/IUA-1295/01_selfie.jpg", 100)
        arquivo("testes/amostras/IUA-1295/gabarito.json", 100)
        pkd = arquivo("testes/amostras/PKD6E70/01_selfie.jpg", 100)
        tela = arquivo("robo/saida/assistente/20261030-133316-62qVR7BlEy/PKD6E70/card_contato.png", 100)
        resultado = arquivo("robo/saida/assistente/20261030-133316-62qVR7BlEy/resultado.json", 100)
        valle = arquivo("robo/saida/empresas/valle/assistente/20261101-1-x/card.png", 100)
        manter = arquivo("robo/saida/prints-feedback/print1.png", 100)
        arquivo("robo/saida/prints-feedback/.manter", 100, b"")
        manter_fundo = arquivo("robo/saida/prints-feedback/sub/print2.png", 100)

        r = limpeza.limpar(90, apagar=False)
        confere("simulação conta 4 arquivos (2 da amostra, 1 do assistente, 1 da Valle)", r["arquivos"] == 4)
        confere("simulação não apaga nada", velho_foto.exists() and tela.exists())

        r = limpeza.limpar(90, apagar=True)
        confere("apagou foto e PDF antigos do card", not velho_foto.exists() and not velho_pdf.exists())
        confere("apagou print antigo do assistente e da Valle", not tela.exists() and not valle.exists())
        confere("manteve a foto recente", novo_foto.exists())
        confere("manteve textos (fotos.json, resultado.json)", velho_json.exists() and resultado.exists())
        confere("manteve amostra com gabarito.json e a PKD6E70", gabarito_foto.exists() and pkd.exists())
        confere("manteve pasta com .manter e as de baixo", manter.exists() and manter_fundo.exists())
        confere("segunda passada não acha mais nada", limpeza.limpar(90, apagar=True)["arquivos"] == 0)
        try:
            limpeza.limpar(3)
            confere("recusa menos de 7 dias", False)
        except ValueError:
            confere("recusa menos de 7 dias", True)
    config.RAIZ, config.PASTA_AMOSTRAS = raiz_real, amostras_real
    print(f"\n{'Tudo certo' if not falhas else f'{len(falhas)} falha(s)'}.")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
