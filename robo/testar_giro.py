"""Teste do lado do documento: um documento inventado chega em pé, deitado para os dois lados e de cabeça para baixo. O robô tem de
deixá-lo em pé nos quatro casos, porque deitado a IA lê errado. E o que já estava em pé tem de ficar como veio: contrato, selfie
espelhada. Também confere o print de iPhone (PNG de 16 bits). OCR local, sem IA e sem CRM (uns 20 segundos).

Uso:  python -m robo.testar_giro
"""
import base64
import shutil
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import gpt
from .motor_ocr import ler_girando
from .ocr import ler_imagem

LINHAS = ("REPUBLICA FEDERATIVA DO BRASIL", "CARTEIRA NACIONAL DE HABILITACAO", "NOME E SOBRENOME", "OTAVIO BRANDAO TESTE",
          "DATA DE NASCIMENTO", "05/03/1985", "DOC IDENTIDADE ORGAO EMISSOR", "1234567 SSP GO", "FILIACAO", "ZULMIRA QUEIROGA TESTE")
CHEGOU = {"em pé": None, "deitado para a direita": cv2.ROTATE_90_CLOCKWISE, "deitado para a esquerda": cv2.ROTATE_90_COUNTERCLOCKWISE,
          "de cabeça para baixo": cv2.ROTATE_180}


CONTRATO = ("Clausula primeira - A sociedade tem por objeto a locacao de automoveis sem condutor e os servicos de apoio administrativo",
            "Clausula segunda - O prazo de duracao da sociedade e indeterminado e as atividades tiveram inicio na data deste contrato",
            "Paragrafo unico - O capital encontra-se subscrito e integralizado pelos socios em moeda corrente do pais, nesta data",
            "Clausula terceira - A administracao cabe a todos os socios, que respondem solidariamente pelos atos que praticarem")
CELULAR = ("HABILITACAO", "Atualizado em 18/11/2026", "Verifique autenticidade com o app", "Historico de emissoes da CNH")


def escrever(linhas, tamanho, letra, passo):
    folha = np.full((*tamanho, 3), 245, np.uint8)
    for i, texto in enumerate(linhas):
        cv2.putText(folha, texto, (50, 70 + passo * i), cv2.FONT_HERSHEY_SIMPLEX, letra, (20, 20, 20), 3 if letra > 1 else 2, cv2.LINE_AA)
    return folha


def documento():
    return escrever(LINHAS, (760, 1100), 1.3, 70)


def na_tela_do_celular(doc):
    """O app mostra a CNH deitada, com os botões em pé em volta."""
    deitada = cv2.rotate(doc, cv2.ROTATE_90_CLOCKWISE)
    tela = np.full((deitada.shape[0] + 420, deitada.shape[1] + 60, 3), 255, np.uint8)
    for i, texto in enumerate(CELULAR):
        cv2.putText(tela, texto, (40, [60, 120, 180, tela.shape[0] - 60][i]), cv2.FONT_HERSHEY_SIMPLEX, 1, (60, 40, 20), 2, cv2.LINE_AA)
    tela[230:230 + deitada.shape[0], 30:30 + deitada.shape[1]] = deitada
    return tela


def main():
    resultados, original = [], documento()

    def caso(descricao, certo, detalhe=""):
        resultados.append(certo)
        print(f"{'✅' if certo else '❌'} {descricao}" + ("" if certo else f"\n      {detalhe}"))

    for como, giro in CHEGOU.items():
        linhas, em_pe = ler_girando(original if giro is None else cv2.rotate(original, giro))
        texto = " ".join(t for t, _ in linhas).replace(" ", "")
        caso(f"documento {como}: fica em pé", np.array_equal(em_pe, original), f"saiu com {em_pe.shape[:2]}, o certo é {original.shape[:2]}")
        caso(f"documento {como}: nome e data lidos", "OTAVIOBRANDAOTESTE" in texto and "05/03/1985" in texto, texto)

    # foto que o celular gravou deitada e só anotou no arquivo (EXIF 6): a IA tem de receber já girada
    pasta = Path(tempfile.mkdtemp())
    for nome, etiqueta in (("com_etiqueta.jpg", 6), ("sem_etiqueta.jpg", None)):
        foto = Image.fromarray(cv2.cvtColor(cv2.rotate(original, cv2.ROTATE_90_COUNTERCLOCKWISE), cv2.COLOR_BGR2RGB))
        exif = Image.Exif()
        if etiqueta:
            exif[274] = etiqueta
        foto.save(pasta / nome, quality=95, exif=exif)
    enviada = lambda nome: cv2.imdecode(np.frombuffer(base64.b64decode(gpt._imagem_para_ia(pasta / nome)[1]), np.uint8),
                                        cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION).shape[:2]
    caso("foto com rotação embutida vai para a IA em pé", enviada("com_etiqueta.jpg") == original.shape[:2], str(enviada("com_etiqueta.jpg")))
    caso("foto sem etiqueta vai exatamente como está", base64.b64decode(gpt._imagem_para_ia(pasta / "sem_etiqueta.jpg")[1])
         == (pasta / "sem_etiqueta.jpg").read_bytes(), "o arquivo foi alterado")

    # o que está em pé fica como veio: o classificador do OCR virava linha comprida e texto espelhado
    for o_que, foto in (("contrato com linhas compridas", escrever(CONTRATO * 3, (900, 2300), .9, 65)), ("selfie espelhada", cv2.flip(original, 1))):
        caso(f"{o_que}: fica como veio", np.array_equal(ler_girando(foto)[1], foto), "a foto foi girada")
    tela = na_tela_do_celular(original)
    linhas, em_pe = ler_girando(tela)
    caso("CNH deitada na tela do celular: a CNH fica em pé", np.array_equal(em_pe, cv2.rotate(tela, cv2.ROTATE_90_COUNTERCLOCKWISE)),
         f"saiu com {em_pe.shape[:2]}")

    # print de iPhone: PNG de 16 bits por cor. O OCR via chuvisco e a IA recebia uma folha branca
    print16 = pasta / "print_iphone.png"
    print16.write_bytes(cv2.imencode(".png", original.astype(np.uint16) * 257)[1].tobytes())
    caso("print de iPhone (16 bits): o OCR lê a mesma imagem", np.array_equal(ler_imagem(print16), original), str(ler_imagem(print16).dtype))
    para_ia = cv2.imdecode(np.frombuffer(base64.b64decode(gpt._imagem_para_ia(print16)[1]), np.uint8), cv2.IMREAD_UNCHANGED)
    caso("print de iPhone (16 bits): a IA recebe a mesma imagem", para_ia.dtype == np.uint8 and np.array_equal(para_ia, original), str(para_ia.dtype))

    shutil.rmtree(pasta, ignore_errors=True)
    print(f"\n{sum(resultados)}/{len(resultados)} certos")
    sys.exit(0 if all(resultados) else 1)


if __name__ == "__main__":
    main()
